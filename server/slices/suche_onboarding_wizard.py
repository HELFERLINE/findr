"""Onboarding wizard: the first-run setup a manager clicks through (#/welcome).

Sessions live in their own table `onboarding_sessions` (resumable, one row per run), so the shared models stay untouched.
Everything else reuses what exists: website reading from the cold start, data sources from suche_connect,
budgets and mandates from the shared objects, the launch is a cold start with the chosen goal.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from pathlib import Path
from urllib.parse import urlparse

from fastapi import APIRouter, HTTPException

from server.store import Store

NAME = "onboarding_wizard"
STEPS = ["welcome", "company", "connect", "questions", "keys", "rules", "goal", "launch"]
KEYS = {"xai": ("XAI_API_KEY", "Grok (xAI)", "Thinks, writes and talks"), "olostep": ("OLOSTEP_API_KEY", "Olostep", "Reads websites"),
        "mazed": ("MAZED_API_KEY", "Mazed", "Finds people"), "livekit": ("LIVEKIT_API_KEY", "LiveKit", "Video interviews")}
DEMO = {"name": "Flinkbox Delivery", "website_url": "", "industry": "Food delivery", "locations": ["Singapore", "Vienna", "Linz"]}


def _db(store: Store):
    store.db.execute("create table if not exists onboarding_sessions (id text primary key, at real, body text)")
    return store.db


def _load(store: Store, sid: str) -> dict | None:
    row = _db(store).execute("select at, body from onboarding_sessions where id = ?", (sid,)).fetchone()
    return {"id": sid, "at": row[0], **json.loads(row[1])} if row else None


def _save(store: Store, s: dict) -> dict:
    body = json.dumps({k: v for k, v in s.items() if k not in ("id", "at")})
    _db(store).execute("insert or replace into onboarding_sessions values (?, ?, ?)", (s["id"], s.get("at", time.time()), body))
    store.db.commit()
    return s


def latest(store: Store) -> dict | None:
    row = _db(store).execute("select id from onboarding_sessions order by at desc limit 1").fetchone()
    return _load(store, row[0]) if row else None


def _env(key: str) -> str:
    from server.slices import suche_inbound

    return suche_inbound._env(key)


async def _say(store: Store, text: str, cost: float = 0) -> None:
    await store.add("activities", dict(agent="suche", text=f"Setup: {text}", cost_eur=round(cost, 4)))


def _company(store: Store, name: str = "") -> dict | None:
    cs = store.all("companies")
    if name:
        hit = next((c for c in cs if c["name"].lower() == name.lower()), None)
        if hit:
            return hit
    return None


async def _upsert_company(store: Store, fields: dict) -> dict:
    allowed = ("name", "industry", "locations", "wage_range", "must_haves", "culture", "notes", "website", "offer", "tone", "benefits", "employment_model")
    body = {k: v for k, v in fields.items() if k in allowed and v not in (None,)}
    if body.get("employment_model") not in ("", "employees", "freelance", "order_based", "mixed"):
        body.pop("employment_model", None)
    for k in ("locations", "benefits", "must_haves"):
        if isinstance(body.get(k), str):
            body[k] = [x.strip() for x in body[k].split(",") if x.strip()]
    hit = _company(store, str(body.get("name", "")))
    if hit:
        return await store.update("companies", hit["id"], body)
    return await store.add("companies", {"industry": "", **body, "name": body.get("name") or "My company"})


QUESTIONS_SYSTEM = (
    "You help the manager of a field-service company set up an AI recruiting team. Write 4 to 6 short questions TO THE MANAGER "
    "about their company and the people they want to hire (say 'your riders', 'you'), simple enough for a 12-year-old, "
    "each with 3 or 4 short answer suggestions that fit this company. Use the findings (e.g. unfilled shifts, people leaving) where useful. "
    "Ask only what changes how we hire (shifts to fill, must-haves, pay, how fast, who approves, which areas). Never ask the candidate. Answer only JSON: "
    '{"questions":[{"key":"snake_case","text":"question?","chips":["answer", "answer"]}]}')

FALLBACK_QUESTIONS = [
    {"key": "shifts", "text": "When do your people mostly work?", "chips": ["Evenings and weekends", "Weekdays 9 to 5", "Early mornings", "Mixed"]},
    {"key": "must_have", "text": "What must every new person have?", "chips": ["Driving licence", "Own bike", "German B1", "Nothing special"]},
    {"key": "speed", "text": "How fast do you need new people?", "chips": ["This week", "Within a month", "Before the season"]},
    {"key": "pay", "text": "What do you pay per hour, roughly?", "chips": ["€12–14", "€15–17", "€18+"]},
    {"key": "decider", "text": "Who says yes to a hire?", "chips": ["Me", "Area manager", "HR team"]},
]


SITE_DIR = Path(__file__).resolve().parents[2] / "data" / "demo_business" / "site"


def _is_local(url: str) -> bool:
    host = urlparse(url).hostname or ""
    return host in ("localhost", "127.0.0.1", "0.0.0.0") or host.endswith(".local") or "/demo-company" in url


async def _read_local_site(store: Store, url: str) -> tuple[dict | None, str]:
    """Olostep cannot reach localhost: read the demo site's pages from disk (or over HTTP) and let Grok pull out the fields."""
    from server.slices import suche_brain, suche_kaltstart

    text = ""
    if "/demo-company" in url and SITE_DIR.exists():
        pages = sorted(SITE_DIR.glob("*.html"), key=lambda f: f.name != "index.html")
        text = "\n\n".join(f"# {f.stem}\n{_plain(f.read_text(errors='ignore'))}" for f in pages)
    if not text:
        import httpx

        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as http:
            r = await http.get(url)
            r.raise_for_status()
            text = _plain(r.text)
    if not text.strip():
        return None, "the website was empty"
    data, cost = await suche_brain.grok_json(store, suche_kaltstart.SITE_SYSTEM, text[:15000], label="Setup: read website")
    if cost:
        await _say(store, f"understood the website {url}", cost)
    if not data or not data.get("name"):
        return None, "Grok could not read the website"
    out = {k: data[k] for k in ("name", "industry", "locations", "offer", "tone", "benefits", "wage_range", "must_haves", "culture") if data.get(k)}
    return {**out, "website": url}, "read the website"


def _plain(html: str) -> str:
    html = re.sub(r"(?is)<(script|style|head)[^>]*>.*?</\1>", " ", html)
    return re.sub(r"[ \t]+", " ", re.sub(r"(?s)<[^>]+>", " ", html)).strip()


def _day(iso: str) -> str:
    try:
        return time.strftime("%-d %B %Y", time.strptime(iso[:10], "%Y-%m-%d"))
    except ValueError:
        return iso[:10]


def _fallback_insights(store: Store) -> list[dict]:
    """Until the insights agent exists: turn needs and the strongest signals into the same shape."""
    out = []
    for n in store.all("needs")[-4:]:
        gap = max(0, n["required"] - n["available"])
        if not gap:
            continue
        out.append(dict(id=f"need-{n['id']}", kind="gap", title=f"{gap} {n['role']} missing in {n['region']}",
                        detail=n.get("reason", "")[:200], numbers={"required": n["required"], "available": n["available"]},
                        region=n["region"], place="", confidence=0.7,
                        suggested_goal=dict(text=f"Find {gap} {n['role']} in {n['region']} from {_day(n['start'])}", role=n["role"],
                                            region=n["region"], count=gap, start=n["start"][:10])))
    seen: set[tuple] = set()
    sigs = sorted(store.all("signals")[-40:], key=lambda s: (s.get("kind") != "company", -s["at"]))
    for s in sigs:
        if len(out) >= 6:
            break
        metric, value, region = s.get("metric", ""), s.get("value"), s.get("region", "")
        if not metric or value is None or metric == "total_shifts" or (region, metric) in seen:
            continue
        seen.add((region, metric))
        words = PLAIN.get(metric)
        title = words.format(v=f"{value:,.0f}") if words else f"{metric.replace('_', ' ')}: {value:,.4g}"
        out.append(dict(id=f"sig-{s['id']}", kind="signal", title=f"{region}: {title}" if region else title, detail=str(s.get("note", ""))[:160],
                        numbers={metric: value}, region=region, place="", confidence=0.5, suggested_goal=None))
    return out


PLAIN = {"current_unfilled": "{v} shifts had nobody last week", "total_shifts": "{v} shifts last week", "churned": "{v} riders left",
         "avg_days_tenure": "people stay {v} days on average"}


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/onboarding-wizard/session", operation_id="onboarding_wizard_session", description="The current setup session (resumable). Creates one if there is none.")
    async def session(fresh: bool = False) -> dict:
        s = None if fresh else latest(store)
        if s is None:
            s = _save(store, {"id": uuid.uuid4().hex[:8], "at": time.time(), "step": 0, "data": {}, "done": False})
        return s

    @api.get("/onboarding-wizard/should-start", operation_id="onboarding_wizard_should_start", description="True when nobody has gone through setup yet.")
    async def should_start() -> dict:
        return {"start": latest(store) is None}

    @api.patch("/onboarding-wizard/session/{sid}", operation_id="onboarding_wizard_save", description="Save step and answers of the setup session.")
    async def save(sid: str, body: dict) -> dict:
        s = _load(store, sid)
        if s is None:
            raise HTTPException(404, "setup session not found")
        if "step" in body:
            s["step"] = int(body["step"])
        if isinstance(body.get("data"), dict):
            s["data"] = {**s.get("data", {}), **body["data"]}
        if "done" in body:
            s["done"] = bool(body["done"])
        return _save(store, s)

    @api.get("/onboarding-wizard/demo", operation_id="onboarding_wizard_demo", description="The demo business, from the demo endpoint if it exists.")
    async def demo() -> dict:
        try:
            from server.slices import suche_demo_business  # type: ignore

            return await suche_demo_business.info(store)  # type: ignore[attr-defined]
        except Exception:  # noqa: BLE001
            return DEMO

    @api.post("/onboarding-wizard/read-site", operation_id="onboarding_wizard_read_site", description="Read the company website and say what we understood. Falls back to what we already know.")
    async def read_site(body: dict) -> dict:
        name = str(body.get("name", "")).strip()
        url = str(body.get("url", "")).strip()
        if url and not url.startswith("http"):
            url = "https://" + url
        found, how = None, "no website given"
        if url:
            from server.slices import suche_kaltstart

            try:
                if _is_local(url):
                    found, how = await _read_local_site(store, url)
                else:
                    found, how = await suche_kaltstart.company_from_site(store, url, body.get("region") or "Singapore")
            except Exception as e:  # noqa: BLE001
                found, how = None, f"website could not be read ({type(e).__name__})"
        known = _company(store, name) or (_company(store, found["name"]) if found and found.get("name") else None)
        base = {k: v for k, v in (known or {}).items() if k not in ("id", "at")}
        merged = {**base, **(found or {})}
        if name and not found:
            merged["name"] = name
        merged.setdefault("name", name or "My company")
        if url:
            merged["website"] = url
        industry = str(merged.get("industry", "")).lower()
        merged["roles"] = sorted({p["role"] for p in store.all("profiles") if industry and p["industry"].lower() == industry})[:4]
        await _say(store, f"read {url or name}: {how}")
        return {"company": merged, "how": how, "from_site": bool(found)}

    @api.post("/onboarding-wizard/company", operation_id="onboarding_wizard_company", description="Save what we understood about the company.")
    async def company(body: dict) -> dict:
        c = await _upsert_company(store, body)
        await _say(store, f"company profile saved for {c['name']}")
        return c

    @api.get("/onboarding-wizard/insights", operation_id="onboarding_wizard_insights", description="Findings for the setup: from the insights agent if present, else from needs and signals.")
    async def insights() -> list[dict]:
        try:
            items = store.all("insights")  # type: ignore[arg-type]
            if items:
                return items
        except Exception:  # noqa: BLE001
            pass
        return _fallback_insights(store)

    @api.post("/onboarding-wizard/questions", operation_id="onboarding_wizard_questions", description="Grok writes 4 to 6 follow-up questions with answer suggestions from website, data and findings.")
    async def questions(body: dict) -> dict:
        from server.slices import suche_brain

        name = str(body.get("company", ""))
        c = {**(_company(store, name) or {}), **{k: v for k, v in (body.get("fields") or {}).items() if v}}
        facts = json.dumps({"company": {k: c.get(k) for k in ("name", "industry", "locations", "roles", "offer", "benefits", "employment_model", "wage_range")},
                            "findings": [i.get("title") for i in (body.get("insights") or [])][:6]}, ensure_ascii=False)
        try:
            data, cost = await suche_brain.grok_json(store, QUESTIONS_SYSTEM, facts, label="Setup questions")
        except Exception:  # noqa: BLE001
            data, cost = None, 0.0
        qs = [q for q in ((data or {}).get("questions") or []) if isinstance(q, dict) and q.get("text")][:6]
        if len(qs) >= 3:
            await _say(store, f"Grok asked {len(qs)} questions", cost)
            return {"questions": [{"key": q.get("key") or f"q{i}", "text": q["text"], "chips": [str(x) for x in (q.get("chips") or [])][:4]} for i, q in enumerate(qs)], "by": "grok"}
        return {"questions": FALLBACK_QUESTIONS, "by": "default"}

    @api.post("/onboarding-wizard/answers", operation_id="onboarding_wizard_answers", description="Store the answers in the company profile.")
    async def answers(body: dict) -> dict:
        c = _company(store, str(body.get("company", "")))
        lines = [f"{a.get('text')}: {a.get('answer')}" for a in (body.get("answers") or []) if a.get("answer")]
        if not c or not lines:
            return {"saved": 0}
        notes = (c.get("notes", "") + "\nSetup answers:\n" + "\n".join(lines)).strip()
        await store.update("companies", c["id"], {"notes": notes[-4000:]})
        await _say(store, f"saved {len(lines)} answers for {c['name']}")
        return {"saved": len(lines)}

    @api.get("/onboarding-wizard/keys", operation_id="onboarding_wizard_keys", description="Which keys are set. Values are never returned.")
    async def keys() -> dict:
        return {"keys": [{"id": k, "label": label, "what": what, "set": bool(_env(env))} for k, (env, label, what) in KEYS.items()]}

    @api.post("/onboarding-wizard/keys", operation_id="onboarding_wizard_set_key", include_in_schema=False)
    async def set_key(body: dict) -> dict:
        k, value = str(body.get("id", "")), str(body.get("value", "")).strip()
        if k not in KEYS or not value:
            raise HTTPException(400, "unknown key or empty value")
        os.environ[KEYS[k][0]] = value  # this server process only, never written back or returned
        await _say(store, f"{KEYS[k][1]} key set")
        return {"id": k, "set": True}

    @api.post("/onboarding-wizard/rules", operation_id="onboarding_wizard_rules", description="Standing budget per region, approval threshold, mandates on or off.")
    async def rules(body: dict) -> dict:
        month = time.strftime("%Y-%m")
        done = []
        for region, eur in (body.get("budgets") or {}).items():
            eur = int(float(eur or 0))
            hit = next((b for b in store.all("budgets") if b["region"] == region), None)
            if hit:
                await store.update("budgets", hit["id"], {"monthly_eur": eur})
            else:
                await store.add("budgets", dict(region=region, monthly_eur=eur, month=month, note="set in setup"))
            done.append(f"{region} €{eur}")
        if "mandates" in body:
            on = bool(body["mandates"])
            limit = int(float(body.get("threshold") or 0))
            for m in store.all("mandates"):
                irreversible = any(w in m["topic"].lower() for w in ("hire", "contract", "einstell", "vertrag"))
                changes: dict = {"active": on and not irreversible}
                if limit:
                    changes["max_eur"] = min(m["max_eur"], limit) if m["max_eur"] else limit
                await store.update("mandates", m["id"], changes)
        await _say(store, f"rules saved: {', '.join(done) or 'no budget change'}; mandates {'on' if body.get('mandates') else 'off'}; hires and contracts always need you")
        return {"budgets": done}

    @api.post("/onboarding-wizard/launch", operation_id="onboarding_wizard_launch", description="Start Findr with the first goal (cold start).")
    async def launch(body: dict) -> dict:
        from server.slices import suche_kaltstart

        text = str(body.get("goal", "")).strip()
        if len(text) < 5:
            raise HTTPException(400, "Please write the first goal as a sentence, e.g. 'Find 10 riders in Singapore from January'")
        url = str(body.get("url", "")).strip()
        if url and not url.startswith("http"):
            url = "https://" + url
        ks = await suche_kaltstart.kickoff(store, text, url)
        sid = str(body.get("session_id", ""))
        s = _load(store, sid) if sid else None
        if s:
            s.update(done=True, step=len(STEPS) - 1, data={**s.get("data", {}), "kaltstart_id": ks["id"]})
            _save(store, s)
        return {"kaltstart": ks}

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change
