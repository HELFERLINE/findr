"""One way to ask Grok for every agent: the xAI API with XAI_API_KEY, else the Grok Build CLI with the user's grok.com login.

    from server.slices import suche_llm
    text = await suche_llm.chat(system, user)                 # str | None
    data = await suche_llm.chat_json(system, user)            # dict | None
    data = await suche_llm.complete(messages, tools=TOOLS)    # OpenAI-shaped {"choices": [{"message": ...}], "usage": ...} | None

Order: (a) XAI_API_KEY → https://api.x.ai/v1/chat/completions, on error or rate limit fall back to (b); GROK_PREFER_CLI=1 swaps them; (b) Grok Build CLI (`grok` in PATH, ~/.grok/bin/grok or GROK_CLI),
logged in: headless, fresh empty temp folder, no tools, no web search (unless web=True), sandboxed, one turn, JSON output;
tool calling is emulated as a JSON protocol; (c) None → callers use their rule fallbacks.
At most 2 CLI calls at once, answers cached by prompt hash. Keys and tokens are never logged.
"""

import asyncio
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
CACHE = ROOT / "data" / "llm_cache"
XAI_URL = "https://api.x.ai/v1/chat/completions"
CLI_MODEL_DEFAULT = "grok-4.7-medium-fast"  # mit cursor.com-Login gibt es kein build-fast mehr; lehnt die CLI ein Modell ab, einmal "default"
CLI_MAX_STEPS = int(os.environ.get("LLM_CLI_MAX_STEPS", "3"))  # Werkzeug-Schleifen über die CLI kürzer halten

stats: dict = dict(api=0, cli=0, cache=0, errors=0, seconds=0.0, last=None, usd=0.0)
MAX_USD = float(os.environ.get("LLM_MAX_USD", "0") or 0)  # harte Obergrenze pro Serverlauf für die xAI-API (0 = keine)
EUR_PER_USD = 0.95


def usd_of(data: dict | None) -> float:
    """Echte Kosten laut xAI (usage.cost_in_usd_ticks, 1 tick = 1e-10 USD), sonst Schätzung aus Tokens."""
    u = (data or {}).get("usage") or {}
    if u.get("cost_in_usd_ticks"):
        return u["cost_in_usd_ticks"] / 1e10
    return ((u.get("prompt_tokens", 0) or u.get("input_tokens", 0)) * 2e-6 + (u.get("completion_tokens", 0) or u.get("output_tokens", 0)) * 10e-6)


def track(data: dict | None) -> float:
    """Kosten eines direkten xAI-Aufrufs mitzählen (auch außerhalb von complete, z. B. Responses-API). Gibt Euro zurück."""
    usd = usd_of(data)
    stats["usd"] = round(stats["usd"] + usd, 5)
    return round(usd * EUR_PER_USD, 4)


def over_budget() -> bool:
    return bool(MAX_USD) and stats["usd"] >= MAX_USD
_sem: asyncio.Semaphore | None = None
_cli_ok: dict = {}
offline = False
procs: set = set()  # laufende Grok-CLI-Prozesse, beim Shutdown gekillt


def kill_all() -> int:
    """Alle laufenden Grok-CLI-Prozesse beenden (Shutdown, Reload)."""
    n = 0
    for p in list(procs):
        try:
            p.kill()
            n += 1
        except ProcessLookupError:
            pass
    procs.clear()
    return n  # Demo-Fixture-Modus: kein Grok, weder API noch CLI


def _env(key: str) -> str:
    if os.environ.get(key):
        return os.environ[key]
    env = ROOT / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == key:
                return v.strip().strip('"').strip("'")
    return ""


def cli_path() -> str | None:
    for p in (_env("GROK_CLI"), shutil.which("grok"), str(Path.home() / ".grok" / "bin" / "grok")):
        if p and Path(p).exists():
            return p
    return None


def _cli_env() -> dict:
    """Ohne XAI_API_KEY (auch leer), sonst nimmt die CLI den Key statt des grok.com-Logins."""
    return {k: v for k, v in os.environ.items() if k not in ("XAI_API_KEY", "GROK_API_KEY")}


def cli_ready() -> bool:
    """CLI da und eingeloggt. Die Prüfung (`grok models`, bis 20 s) läuft einmal im Hintergrund-Thread, nie im Event-Loop;
    bis sie fertig ist, gilt die CLI als nicht bereit."""
    if "ok" in _cli_ok:
        return _cli_ok["ok"]
    if "checking" not in _cli_ok:
        import threading

        _cli_ok["checking"] = True
        threading.Thread(target=_check_cli, daemon=True).start()
    return False


def _check_cli() -> bool:
    path, ok = cli_path(), False
    if path and os.environ.get("LLM_CLI", "1") != "0":
        try:
            out = subprocess.run([path, "models"], capture_output=True, text=True, timeout=20, env=_cli_env())
            ok = out.returncode == 0 and "logged in" in out.stdout.lower()
        except Exception:  # noqa: BLE001
            ok = False
    _cli_ok["ok"] = ok
    return ok


def _prefer_cli() -> bool:
    return os.environ.get("GROK_PREFER_CLI", "") == "1"


def _routes() -> list[str]:
    """Reihenfolge der Wege: API zuerst (CLI als Fallback bei Fehler/Rate-Limit), mit GROK_PREFER_CLI=1 umgekehrt."""
    if offline or "pytest" in __import__("sys").modules:  # Demo-Fixtures und Tests: kein Modell-Aufruf
        return []
    api = ["api"] if _env("XAI_API_KEY") and os.environ.get("LLM_API", "1") != "0" else []  # LLM_API=0: nur CLI (z. B. Tests ohne API-Kosten)
    cli = ["cli"] if cli_ready() else []
    return cli + api if _prefer_cli() else api + cli


def backend() -> str | None:
    """Erster Weg: 'api', 'cli' oder None."""
    r = _routes()
    return r[0] if r else None


fast = dict(on=False, steps=4, timeout=30.0)  # Demo-Modus: kurze Werkzeug-Schleifen, kurze Timeouts, dann Regel-Fallback


def max_steps(api_steps: int) -> int:
    """Schritte für Werkzeug-Schleifen. Über die CLI ist jeder Schritt ein eigener Prozess (15-60 s): dort keine Schleifen,
    die Aufrufer nehmen ihren Weg ohne Grok-Werkzeuge (Olostep direkt, Fixtures). LLM_CLI_TOOLS=1 erlaubt kurze Schleifen."""
    if backend() == "api":
        return min(api_steps, fast["steps"]) if fast["on"] else api_steps
    return min(api_steps, CLI_MAX_STEPS) if os.environ.get("LLM_CLI_TOOLS") == "1" else 0


def available() -> bool:
    return backend() is not None


def _hash(*parts) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False, default=str).encode()).hexdigest()[:24]


def _cache_get(key: str, max_age: float) -> dict | None:
    p = CACHE / f"{key}.json"
    if p.exists() and time.time() - p.stat().st_mtime < max_age:
        try:
            return json.loads(p.read_text())
        except Exception:  # noqa: BLE001
            return None
    return None


def _cache_put(key: str, value: dict) -> None:
    try:
        CACHE.mkdir(parents=True, exist_ok=True)
        (CACHE / ".gitignore").write_text("*\n")
        (CACHE / f"{key}.json").write_text(json.dumps(value, ensure_ascii=False))
    except Exception:  # noqa: BLE001
        pass


def extract_json(text: str) -> dict | None:
    """Robust: erstes vollständiges JSON-Objekt im Text (auch in ```json-Blöcken)."""
    if not text:
        return None
    t = text.strip()
    if t.startswith("```"):
        t = t.strip("`")
        t = t[t.find("\n") + 1:] if "\n" in t else t
    start = t.find("{")
    while start >= 0:
        depth, in_str, esc = 0, False, False
        for i in range(start, len(t)):
            ch = t[i]
            if in_str:
                esc = (ch == "\\") and not esc
                if ch == '"' and not esc:
                    in_str = False
                if ch != "\\":
                    esc = False
                continue
            if ch == '"':
                in_str = True
            elif ch == "{":
                depth += 1
            elif ch == "}":
                depth -= 1
                if depth == 0:
                    try:
                        return json.loads(t[start: i + 1])
                    except json.JSONDecodeError:
                        break
        start = t.find("{", start + 1)
    return None


async def _note(store, text: str) -> None:
    if store is not None:
        try:
            await store.add("activities", dict(agent="suche", text=text, cost_eur=0))
        except Exception:  # noqa: BLE001
            pass


# ---------- API ----------


async def _api(messages: list[dict], tools: list | None, json_mode: bool, model: str | None, timeout: float) -> dict | None:
    body = {"model": model or _env("XAI_MODEL") or "grok-4.7", "messages": messages, "temperature": 0.2}
    if tools:
        body |= {"tools": tools, "tool_choice": "auto"}
    if json_mode:
        body["response_format"] = {"type": "json_object"}
    if over_budget():
        print(f"[suche_llm] LLM_MAX_USD {MAX_USD} reached, no more API calls")
        return None
    if fast["on"]:
        timeout = min(timeout, fast["timeout"])
    try:
        async with httpx.AsyncClient(timeout=timeout) as http:
            r = await http.post(XAI_URL, headers={"Authorization": f"Bearer {_env('XAI_API_KEY')}"}, json=body)
            r.raise_for_status()
            stats["api"] += 1
            data = r.json()
            track(data)
            return data
    except Exception as e:  # noqa: BLE001
        stats["errors"] += 1
        print(f"[suche_llm] api: {type(e).__name__}")
        return None


# ---------- CLI ----------

PROTOCOL = """You can use these tools. Reply with ONE JSON object and nothing else:
- to call tools: {"tool_calls": [{"name": "<tool>", "args": {...}}, ...]}  (several calls per reply are fine and preferred)
- when you are done: {"final": "<short summary>"}
You have at most %d replies in total, so batch your calls."""


def _render(messages: list[dict], tools: list | None, json_mode: bool) -> tuple[str, str]:
    system = "\n\n".join(m.get("content") or "" for m in messages if m.get("role") == "system")
    lines = []
    if tools:
        specs = [{"name": t["function"]["name"], "description": t["function"].get("description", ""), "parameters": t["function"].get("parameters", {})}
                 for t in tools if t.get("type") == "function"]
        lines.append("Tools:\n" + json.dumps(specs, ensure_ascii=False))
    for m in messages:
        role = m.get("role")
        if role == "system":
            continue
        if role == "user":
            lines.append(f"USER:\n{m.get('content') or ''}")
        elif role == "assistant":
            calls = [{"name": c["function"]["name"], "args": json.loads(c["function"].get("arguments") or "{}")} for c in m.get("tool_calls") or []]
            lines.append("YOU:\n" + json.dumps({"tool_calls": calls} if calls else {"final": m.get("content") or ""}, ensure_ascii=False))
        elif role == "tool":
            lines.append(f"TOOL RESULT ({m.get('tool_call_id', '')}):\n{str(m.get('content') or '')[:4000]}")
    if tools:
        lines.append(PROTOCOL % CLI_MAX_STEPS + "\nYou cannot browse yourself; act only through these tools. Reply with the JSON object now, no prose before or after it.")
        system += "\n\nOutput format: exactly one JSON object per reply, either {\"tool_calls\": [...]} or {\"final\": \"...\"}."
    elif json_mode:
        lines.append("Answer with one JSON object only, exactly in the format the instructions ask for, no prose, no code fences.")
    body = "\n\n".join(lines)
    return system, (f"## Instructions\n{system}\n\n## Input\n{body}" if system else body)


async def _cli(system: str, prompt: str, model: str | None, timeout: float, web: bool) -> str | None:
    global _sem
    path = cli_path()
    if not path:
        return None
    if _sem is None:
        _sem = asyncio.Semaphore(2)
    args = [path, "-p", prompt, "--output-format", "json", "--max-turns", "5" if web else "2", "--permission-mode", "plan",
            "--no-auto-update", "--no-subagents", "--no-memory", "--sandbox", "enabled", "--verbatim",
            "-m", (model := model or _env("GROK_CLI_MODEL") or CLI_MODEL_DEFAULT)]
    args += [] if web else ["--tools", "", "--disable-web-search"]  # web: eingebaute Websuche erlaubt, Dateien bleiben im leeren Temp-Ordner
    rule = ("You may search the web, then answer." if web else
            "You have no tools and no files: never try to read, search or run anything. Answer directly in this reply.")
    args += ["--system-prompt-override", "You are a backend service of a recruiting app. Follow the instructions in the user message exactly. " + rule]
    async with _sem:
        with tempfile.TemporaryDirectory(prefix="grok-") as tmp:
            proc = await asyncio.create_subprocess_exec(*args, cwd=tmp, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                        stdin=asyncio.subprocess.DEVNULL, env=_cli_env())
            procs.add(proc)
            try:
                out, err = await asyncio.wait_for(proc.communicate(), timeout)
            except asyncio.TimeoutError:
                proc.kill()
                stats["errors"] += 1
                print(f"[suche_llm] cli: timeout after {timeout:.0f}s")
                return None
            except asyncio.CancelledError:  # Server fährt herunter oder Reload: Prozess nicht hängen lassen
                proc.kill()
                raise
            finally:
                procs.discard(proc)
    try:
        data = json.loads(out.decode() or "{}")
    except json.JSONDecodeError:
        data = {"text": out.decode().strip()} if proc.returncode == 0 else {}
    text = str(data.get("text") or data.get("result") or "").strip()
    if proc.returncode != 0 and model != "default" and b"Cannot use this model" in out + err:
        print(f"[suche_llm] cli: model {model} not available, trying default")
        return await _cli(system, prompt, "default", timeout, web)
    if proc.returncode != 0 or not text:
        stats["errors"] += 1
        print(f"[suche_llm] cli: exit {proc.returncode}, {data.get('stopReason', '')}")
        return None
    stats["cli"] += 1
    return text


def _as_message(text: str | None, tools: list | None) -> dict:
    if not tools:
        return {"role": "assistant", "content": text or ""}
    data = extract_json(text or "") or {}
    calls = data.get("tool_calls")
    if calls is None and data.get("tool"):
        calls = [{"name": data["tool"], "args": data.get("args") or {}}]
    names = {t["function"]["name"] for t in tools if t.get("type") == "function"}
    out = [{"id": f"call_{_hash(c, time.time())[:10]}", "type": "function",
            "function": {"name": c.get("name"), "arguments": json.dumps(c.get("args") or c.get("arguments") or {}, ensure_ascii=False)}}
           for c in (calls or []) if isinstance(c, dict) and c.get("name") in names]
    msg = {"role": "assistant", "content": str(data.get("final") or ("" if out else (text or "")))}
    if out:
        msg["tool_calls"] = out
    return msg


# ---------- öffentlich ----------


async def complete(messages: list[dict], tools: list | None = None, json_mode: bool = False, model: str | None = None,
                   timeout: float = 60, store=None, label: str = "", web: bool = False, cache_s: float = 6 * 3600) -> dict | None:
    """OpenAI-shaped answer ({"choices": [{"message": ...}], "usage": {...}, "via": "api"|"cli"}) or None."""
    routes = _routes()
    for i, how in enumerate(routes):
        if how == "api":
            data = await _api(messages, tools, json_mode, model, timeout)
            if data is not None:
                data["via"] = "api"
                return data
            if i + 1 < len(routes):
                await _note(store, "xAI API not available right now, asking Grok via the Grok Build CLI instead")  # label ist oft Prompt-Text, nicht für die UI
            continue
        data = await _complete_cli(messages, tools, json_mode, None if model and not model.startswith("grok-4.7") else model,
                                   timeout, store, label, web, cache_s)
        if data is not None:
            return data
    return None


async def _complete_cli(messages, tools, json_mode, model, timeout, store, label, web, cache_s) -> dict | None:
    system, prompt = _render(messages, tools, json_mode)
    key = _hash("cli", system, prompt, model, web)
    if (hit := _cache_get(key, cache_s)) is not None:
        stats["cache"] += 1
        return hit
    t0 = time.time()
    text = await _cli(system, prompt, model, max(timeout, float(os.environ.get("LLM_CLI_TIMEOUT_S", "90"))), web)  # CLI braucht bei großen Prompts 30-80 s
    secs = time.time() - t0
    stats["seconds"] += secs
    if text is None:
        await _note(store, f"Grok Build CLI gave no answer{f' for {label}' if label else ''} ({secs:.0f} s), using the rule fallback")
        return None
    data = {"choices": [{"message": _as_message(text, tools)}], "usage": {}, "via": "cli"}
    stats["last"] = dict(label=label, seconds=round(secs, 1), at=time.time())
    _cache_put(key, data)
    await _note(store, f"Grok answered via Grok Build CLI in {secs:.0f} s{f': {label}' if label else ''} (subscription, €0)")
    return data


async def chat(system: str, user: str, json_mode: bool = False, model: str | None = None, timeout: float = 60,
               store=None, label: str = "", web: bool = False) -> str | None:
    data = await complete([{"role": "system", "content": system}, {"role": "user", "content": user}], json_mode=json_mode,
                          model=model, timeout=timeout, store=store, label=label, web=web)
    if not data:
        return None
    return data["choices"][0]["message"].get("content") or None


async def chat_json(system: str, user: str, model: str | None = None, timeout: float = 60, store=None, label: str = "", web: bool = False) -> dict | None:
    return extract_json(await chat(system, user, json_mode=True, model=model, timeout=timeout, store=store, label=label, web=web) or "")


def cost_of(data: dict | None) -> float:
    """Euro-Schätzung aus usage (API); CLI läuft über die Subscription: 0."""
    if not data or data.get("via") != "api":
        return 0.0
    return round(usd_of(data) * EUR_PER_USD, 4)
