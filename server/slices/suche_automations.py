"""Automations, like Zapier or Make: events out, data in, workflows.

- Event catalog derived from store changes (one listener): need.created, pool.contacted, candidate.<stage>, interview.done,
  decision.needed|answered, onboarding.started|step_done|done, checkin.done, employee.left, budget.low, email.received.
  One payload shape: {event, at, data, links}.
- Outgoing: `hooks` (Zapier/Make/n8n/Slack/Teams/any URL) with filter, optional payload template, HMAC-SHA256 signature,
  timeout, 3 retries with backoff and a delivery log (`hook_deliveries`). REST hooks compatible with Zapier.
- Incoming: `inbound_hooks` map any JSON (Typeform, an ATS, the company system) onto candidates, applications, signals, staff, needs, emails.
- Workflows: when event (+ filter) then actions (webhook, system_action, email_draft, mission, slack_message, rediscover).
  The first run of a workflow with an external effect asks a human (topic "workflow"); a mandate can cover it.

Works for any field-service platform: nothing here is specific to one company system. The built-in echo receiver
(`/api/suche/hooks/echo`) and the Unity mock are only demo targets.
"""

import asyncio
import hashlib
import hmac
import json
import os
import re
import sqlite3
import time
import uuid

import httpx
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from server.store import Store

NAME = "suche"
AGENT = dict(key="automations", name="Automations", title="Sends events to Zapier, Make, n8n, Slack and company systems, takes data in, runs workflows",
             budget=0.05)
EVENTS = ["need.created", "pool.contacted", "candidate.found", "candidate.invited", "candidate.interviewed", "candidate.hired", "candidate.rejected",
          "candidate.on_hold", "interview.done", "decision.needed", "decision.answered", "onboarding.started", "onboarding.step_done",
          "onboarding.done", "onboarding.trigger", "checkin.done", "employee.left", "budget.low", "email.received"]
ECHO = "/api/suche/hooks/echo"
TIMEOUT = float(os.environ.get("HOOK_TIMEOUT_S", "10"))
BACKOFF = float(os.environ.get("HOOK_BACKOFF_S", "1"))
TOPIC = "workflow"
EXTERNAL = {"webhook", "system_action", "slack_message"}
WATCHED = {"needs", "pools", "candidates", "interviews", "decisions", "onboardings", "budgets", "emails", "staff"}

_seen: dict[tuple, object] = {}
_pending: dict[str, list[dict]] = {}  # workflow id -> events waiting for approval

PRESETS = {
    "zapier": dict(name="Zapier", how="In Zapier: Trigger 'Webhooks by Zapier' → 'Catch Hook', copy the URL into a hook here (or let Zapier subscribe via "
                   "REST hooks: POST /api/suche/hooks/subscribe {target_url, event}). Use GET /api/suche/hooks/sample/{event} for field mapping.",
                   template=""),
    "make": dict(name="Make", how="In Make: module 'Webhooks' → 'Custom webhook', add, copy the address into a hook here. Click 'Redetermine data structure' "
                 "and send a sample with POST /api/suche/hooks/{id}/test.", template=""),
    "n8n": dict(name="n8n", how="In n8n: node 'Webhook', method POST, copy the production URL into a hook here. Optional: header auth with the secret.",
                template=""),
    "slack": dict(name="Slack Incoming Webhook", how="Slack: Apps → 'Incoming Webhooks' → Add to channel, copy the hooks.slack.com URL. Payload is "
                  "{\"text\": ...} from the template.", template='{"text": "{event}: {data.name} {data.role} {data.region} {data.stage}"}'),
    "teams": dict(name="Microsoft Teams", how="Teams channel → Workflows → 'Post to a channel when a webhook request is received', copy the URL.",
                  template='{"text": "{event}: {data.name} {data.role} {data.region}"}'),
    "generic": dict(name="Any URL", how="Any HTTPS endpoint. Body is {event, at, data, links}; header X-HackerTom-Event; with a secret also "
                    "X-HackerTom-Signature: sha256=<HMAC-SHA256 of the raw body>.", template=""),
}


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


def _testing() -> bool:
    return "PYTEST_CURRENT_TEST" in os.environ


async def _say(store: Store, text: str) -> None:
    await store.add("activities", dict(agent="suche", text=f"Automations: {text}", cost_eur=0))


def _secret(store: Store, key: str) -> str:
    connect = _mod("suche_connect")
    try:
        return connect._secret(store, key) if connect else ""
    except Exception:  # noqa: BLE001
        return ""


def _put_secret(store: Store, key: str, secret: str) -> None:
    connect = _mod("suche_connect")
    if connect and secret:
        connect._put_secret(store, key, secret)


# ---------- events ----------


def payload(event: str, kind: str, item: dict, store: Store | None = None) -> dict:
    data = {k: v for k, v in item.items() if k not in ("documents",)}  # no personal documents in events
    if store is not None and data.get("candidate_id") and (c := store.get("candidates", data["candidate_id"])):
        for k in ("name", "role", "region", "source", "need_id"):
            data.setdefault(k, c.get(k))
    return dict(event=event, at=time.time(), data=data, links=dict(self=f"/api/{kind}/{item.get('id', '')}", app=f"/#suche"))


def derive(store: Store, kind: str, item: dict) -> list[str]:
    """Which catalog events a store change means. Remembers the last state per object, so each transition fires once."""
    iid = item.get("id", "")
    out = []
    if kind == "needs" and (kind, iid) not in _seen:
        out.append("need.created")
    elif kind == "pools" and item.get("status") == "contacted" and _seen.get((kind, iid)) != "contacted":
        out.append("pool.contacted")
    elif kind == "candidates" and _seen.get((kind, iid)) != item.get("stage"):
        out.append(f"candidate.{item.get('stage')}")
    elif kind == "interviews" and item.get("status") == "done" and _seen.get((kind, iid)) != "done":
        out.append("interview.done")
    elif kind == "decisions":
        prev = _seen.get((kind, iid), "new")
        if prev == "new" and item.get("chosen") is None:
            out.append("decision.needed")
        elif item.get("chosen") is not None and prev != "answered":
            out.append("decision.answered")
    elif kind == "onboardings":
        prev = _seen.get((kind, iid)) or {}
        done = sum(s["status"] == "done" for s in item.get("steps", []))
        if not prev:
            out.append("onboarding.started")
        elif done > prev.get("done", 0):
            out.append("onboarding.step_done")
        if item.get("status") == "done" and prev.get("status") != "done":
            out.append("onboarding.done")
        if len(item.get("checkins", [])) > prev.get("checkins", 0):
            out.append("checkin.done")
        if item.get("status") == "left" and prev.get("status") != "left":
            out.append("employee.left")
        _seen[(kind, iid)] = dict(done=done, status=item.get("status"), checkins=len(item.get("checkins", [])))
        return out
    elif kind == "staff" and item.get("status") == "left" and _seen.get((kind, iid)) not in (None, "left") and not str(item.get("source", "")).startswith("onboarding"):
        out.append("employee.left")
    elif kind == "budgets" and item.get("monthly_eur") and item["monthly_eur"] - item.get("spent_eur", 0) < 0.1 * item["monthly_eur"] \
            and _seen.get((kind, iid)) != f"low:{item.get('month')}":
        out.append("budget.low")
        _seen[(kind, iid)] = f"low:{item.get('month')}"
        return out
    elif kind == "emails" and (kind, iid) not in _seen:
        out.append("email.received")
    _seen[(kind, iid)] = {"pools": item.get("status"), "candidates": item.get("stage"), "interviews": item.get("status"), "staff": item.get("status"),
                          "decisions": "answered" if item.get("chosen") is not None else "open"}.get(kind, True)
    return [e for e in out if e in EVENTS]


def _get(data: dict, path: str):
    cur = data
    for part in re.findall(r"[^.\[\]]+", path):
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def matches(flt: dict, p: dict) -> bool:
    """Filter like {"region": "Singapore", "role": "rider", "score": ">=7"}: substring match, or a comparison for numbers."""
    for k, want in (flt or {}).items():
        have = _get(p["data"], k)
        w = str(want).strip()
        if m := re.fullmatch(r"(>=|<=|>|<|==)\s*(-?\d+(\.\d+)?)", w):
            try:
                x, y = float(have), float(m.group(2))
            except (TypeError, ValueError):
                return False
            if not {">=": x >= y, "<=": x <= y, ">": x > y, "<": x < y, "==": x == y}[m.group(1)]:
                return False
        elif w.lower() not in str(have or "").lower():
            return False
    return True


def render(template: str, p: dict) -> str:
    return re.sub(r"\{([\w.\[\]]+)\}", lambda m: json.dumps(v, ensure_ascii=False)[1:-1] if isinstance(v := (p.get(m.group(1)) if "." not in m.group(1)
                  else _get(p, m.group(1))), str) else ("" if v is None else str(v)), template)


# ---------- outgoing ----------


def _echo_db(store: Store) -> sqlite3.Connection:
    store.db.execute("create table if not exists hook_echo (id text primary key, at real, event text, signature text, body text)")
    return store.db


def echo_store(store: Store, body: str, event: str, signature: str) -> dict:
    eid = uuid.uuid4().hex[:8]
    db = _echo_db(store)
    db.execute("insert into hook_echo values (?, ?, ?, ?, ?)", (eid, time.time(), event, signature, body[:20000]))
    db.commit()
    return {"ok": True, "id": eid}


async def deliver(store: Store, hook: dict, p: dict) -> dict:
    """POST one event to one hook: HMAC signature, timeout, 3 retries with backoff, log entry."""
    body = render(hook["payload_template"] or PRESETS.get(hook["preset"], {}).get("template", ""), p) if (hook["payload_template"] or PRESETS.get(hook["preset"], {}).get("template")) \
        else json.dumps(p, ensure_ascii=False, default=str)
    secret = _secret(store, f"hook:{hook['id']}")
    sig = "sha256=" + hmac.new(secret.encode(), body.encode(), hashlib.sha256).hexdigest() if secret else ""
    headers = {"Content-Type": "application/json", "X-HackerTom-Event": p["event"], **({"X-HackerTom-Signature": sig} if sig else {})}
    t0, code, err, attempts = time.time(), None, "", 0
    for attempts in range(1, 4):
        try:
            if hook["url"].startswith(ECHO):  # built-in demo receiver, no network
                echo_store(store, body, p["event"], sig)
                code = 200
            else:
                async with httpx.AsyncClient(timeout=TIMEOUT) as http:
                    r = await http.post(hook["url"], content=body.encode(), headers=headers)
                code = r.status_code
                if code >= 400:
                    raise RuntimeError(f"HTTP {code}")
            err = ""
            break
        except Exception as e:  # noqa: BLE001
            err = f"{type(e).__name__}: {str(e)[:120]}"
            if attempts < 3:
                await asyncio.sleep(BACKOFF * 2 ** (attempts - 1))
    return await store.add("hook_deliveries", dict(hook_id=hook["id"], event=p["event"], status="failed" if err else "ok", http_code=code,
                                                   ms=int((time.time() - t0) * 1000), attempts=attempts, error=err))


def _bg(store: Store, coro) -> None:
    task = asyncio.create_task(coro)
    store.running.add(task)
    task.add_done_callback(store.running.discard)


async def emit(store: Store, event: str, p: dict) -> None:
    """Fan an event out to matching hooks and workflows."""
    for h in store.all("hooks"):
        if h["active"] and (event in h["events"] or "*" in h["events"]) and matches(h["filter"], p):
            _bg(store, deliver(store, h, p))
    for w in store.all("workflows"):
        if w["active"] and w["when_event"] == event and matches(w["filter"], p):
            _bg(store, run_workflow(store, w["id"], p))


# ---------- workflows ----------


async def system_action(store: Store, name: str, data: dict) -> str:
    """Run a connector action (system_actions from onboarding/connect): mock (demo target), webhook or MCP tool."""
    action = next((a for a in store.all("system_actions") if a["name"] == name), None)
    onboarding = _mod("suche_onboarding")
    if action is None and onboarding is not None:
        await onboarding.ensure_actions(store)
        action = next((a for a in store.all("system_actions") if a["name"] == name), None)
    if action is None:
        raise ValueError(f"no system action {name}")
    ctx = {k: data.get(k, "") for k in ("name", "role", "region", "company", "id")}
    body = re.sub(r"\{(\w+)\}", lambda m: str(ctx.get(m.group(1), m.group(0))).replace('"', "'"), action["body_template"] or "{}")
    try:
        args = json.loads(body)
    except json.JSONDecodeError:
        args = {"text": body}
    if action["mode"] == "mock" and onboarding is not None:
        return f"{action['system']}: {name} → {onboarding.unity(store, name, args)['id']}"
    if action["mode"] == "mcp":
        connect = _mod("suche_connect")
        r = await connect.use_tool(store, action["connection_id"], action["tool"], args)
        return f"{action['system']}: {action['tool']} → {str(r)[:80]}"
    secret = _secret(store, action["id"])
    async with httpx.AsyncClient(timeout=TIMEOUT) as http:
        r = await http.request(action["method"], action["url"], json=args, headers={"X-Secret": secret} if secret else {})
        r.raise_for_status()
    return f"{action['system']}: {name} → HTTP {r.status_code}"


async def do_action(store: Store, a: dict, p: dict) -> str:
    t, data = a.get("type"), p["data"]
    if t == "webhook" or t == "slack_message":
        hook = store.get("hooks", a.get("hook_id", "")) or dict(id=f"wf-{uuid.uuid4().hex[:6]}", url=a.get("url", ECHO), preset="slack" if t == "slack_message" else "generic",
                                                               payload_template=a.get("template", ""), filter={}, events=[p["event"]], active=True)
        if t == "slack_message" and a.get("text"):
            hook = {**hook, "payload_template": json.dumps({"text": a["text"]}, ensure_ascii=False)}
        d = await deliver(store, hook, p)
        return f"{t} {d['status']} ({d['http_code']}, {d['ms']} ms)"
    if t == "system_action":
        return await system_action(store, a.get("name", ""), data)
    if t == "email_draft":
        email = _mod("suche_email")
        to = a.get("to") or data.get("email") or data.get("name", "")
        if email is None:
            return "no outbox"
        await email.email_outbox_add(store, to, render(a.get("subject", "Findr: {event}"), p), render(a.get("body", "{event}: {data.name}"), p),
                                     related=f"{p['links']['self']}", campaign=f"workflow-{a.get('workflow', '')}", created_by="automations")
        return f"e-mail draft to {to}"
    if t == "mission":
        hirn = _mod("suche_hirn")
        need = store.get("needs", data.get("need_id") or "") or next((n for n in store.all("needs") if n["region"].lower() in str(data.get("region", "")).lower()), None) \
            or (store.all("needs") or [None])[0]
        region = (need or {}).get("region") or data.get("region") or "Singapore"
        m = await hirn.add_mission(store, a.get("agent", "sourcer"), region, (need or {}).get("role", ""), render(a.get("goal", "Follow up {event}"), p),
                                   render(a.get("instructions", ""), p), source="workflow", need_id=(need or {}).get("id"), run=not _testing())
        return f"mission for {a.get('agent', 'sourcer')}: {m.get('goal', '')[:60]}"
    if t == "rediscover":
        tm = _mod("suche_talentmemory")
        cand = store.get("candidates", data.get("candidate_id") or "") or {}
        need = store.get("needs", cand.get("need_id") or data.get("need_id") or "") or \
            next((n for n in store.all("needs") if n["region"].lower() in str(data.get("region", "")).lower()), None)
        if tm is None or need is None:
            return "no talent memory or need"
        _bg(store, tm.rediscover(store, need, limit=int(a.get("limit", 2))))  # Scoring kann dauern (Grok), der Workflow wartet nicht
        return f"talent memory refill started for {need['role']} {need['region']} (up to {int(a.get('limit', 2))} people)"
    return f"unknown action {t}"


async def run_workflow(store: Store, wid: str, p: dict) -> None:
    w = store.get("workflows", wid)
    if w is None or not w["active"]:
        return
    if not w["approved"] and any(a.get("type") in EXTERNAL for a in w["actions"]):
        _pending.setdefault(wid, []).append(p)
        if len(_pending[wid]) > 1:
            return
        ent = _mod("entscheiden")
        external = ", ".join(sorted({a["type"] for a in w["actions"] if a.get("type") in EXTERNAL}))
        q = f"Turn on workflow '{w['name']}'?"
        reason = (f"When {w['when_event']}{' (' + ', '.join(f'{k} {v}' for k, v in w['filter'].items()) + ')' if w['filter'] else ''} it runs: "
                  + ", ".join(a.get("type", "") for a in w["actions"]) + f". External effect: {external}. Asked once, then it runs on its own. Workflow {wid}.")
        options = [dict(label="Turn on", cost_eur=0, weeks=0, detail="Run now and on every later event"), dict(label="Not now", cost_eur=0, weeks=0, detail="Workflow stays off")]
        if ent is not None:
            d = await ent.ask(store, ent.Ask(asked_by="automations", topic=TOPIC, question=q, reason=reason, options=options, recommended=0, reversible=True))
        else:
            d = await store.add("decisions", dict(kind="other", question=q, reason=reason, options=options))
        if d.get("chosen") == 0:
            await approve(store, wid, True)
        else:
            await _say(store, f"asked management to turn on workflow '{w['name']}' ({external}); events wait")
        return
    results = []
    for a in w["actions"]:
        try:
            results.append(await do_action(store, {**a, "workflow": wid}, p))
        except Exception as e:  # noqa: BLE001
            results.append(f"{a.get('type')} failed: {type(e).__name__}: {str(e)[:80]}")
    await store.update("workflows", wid, {"runs": w["runs"] + 1, "last_run": time.time(), "last_result": "; ".join(results)[:500]})
    await _say(store, f"workflow '{w['name']}' on {p['event']} ({p['data'].get('name', '')}): " + "; ".join(results))


async def approve(store: Store, wid: str, yes: bool) -> None:
    w = await store.update("workflows", wid, {"approved": yes, "active": yes})
    waiting = _pending.pop(wid, [])
    await _say(store, f"workflow '{w['name']}' {'turned on' if yes else 'stays off'}" + (f", running {len(waiting)} waiting events" if yes and waiting else ""))
    if yes:
        for p in waiting:
            await run_workflow(store, wid, p)


# ---------- incoming ----------


def map_fields(field_map: dict, body: dict) -> dict:
    """field_map: {target_field: "path.to.value" | "=constant" | "a.b + ' ' + c"}."""
    out = {}
    for target, src in field_map.items():
        src = str(src)
        if src.startswith("="):
            out[target] = src[1:]
        elif "+" in src:
            out[target] = "".join(str(_get(body, part.strip()) or "") if not part.strip().startswith("'") else part.strip().strip("'") for part in src.split("+"))
        else:
            out[target] = _get(body, src)
    return {k: v for k, v in out.items() if v not in (None, "")}


async def receive(store: Store, name: str, body: dict) -> dict:
    ih = next((h for h in store.all("inbound_hooks") if h["name"] == name and h["active"]), None)
    if ih is None:
        raise HTTPException(404, f"no inbound hook {name}")
    data = map_fields(ih["field_map"], body)
    t = ih["target"]
    try:
        if t == "applications":
            sourcing = _mod("suche_sourcing")
            r = await sourcing.apply(store, sourcing.Application(**{k: str(v) for k, v in data.items() if k in sourcing.Application.model_fields}))
        elif t == "emails" and (email := _mod("suche_email")) is not None:
            r = await email.ingest(store, email.normalize(data), f"inbound:{name}")
        elif t == "staff" and (outcomes := _mod("suche_outcomes")) is not None:
            r = await outcomes.import_staff(store, [data], f"inbound:{name}")
        else:
            r = await store.add(t, data)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(422, f"mapping for {name} did not give a valid {t}: {str(e)[:200]}") from None
    await _say(store, f"inbound '{name}' → {t}: " + ", ".join(f"{k}={str(v)[:30]}" for k, v in list(data.items())[:4]))
    return dict(ok=True, target=t, mapped=data, result=r if isinstance(r, dict) else str(r))


# ---------- demo ----------


async def demo(store: Store) -> dict:
    """Echo hooks, two inbound mappings and three workflows, all without external services."""
    out = dict(hooks=[], inbound=[], workflows=[])
    if not any(h["url"].startswith(ECHO) for h in store.all("hooks")):
        h = await store.add("hooks", dict(name="All events → echo (stands in for Zapier)", events=["*"], url=ECHO, preset="zapier"))
        _put_secret(store, f"hook:{h['id']}", "demo-secret")
        s = await store.add("hooks", dict(name="Hires → Slack #hiring (echo)", events=["candidate.hired", "employee.left"], url=ECHO, preset="slack"))
        out["hooks"] = [h["id"], s["id"]]
    have = {h["name"] for h in store.all("inbound_hooks")}
    if "typeform_application" not in have:
        await store.add("inbound_hooks", dict(name="typeform_application", target="applications", field_map={
            "name": "form_response.answers[0].text", "contact": "form_response.answers[1].email", "role": "=Food-Rider",
            "region": "form_response.answers[2].text", "text": "form_response.answers[3].text", "source": "=Typeform"}))
    if "unity_staff" not in have:
        await store.add("inbound_hooks", dict(name="unity_staff", target="staff", field_map={
            "name": "employee.first_name + ' ' + employee.last_name", "email": "employee.email", "region": "employee.location",
            "role": "employee.position", "status": "employee.state", "company": "=Unity"}))
    out["inbound"] = ["typeform_application", "unity_staff"]
    have = {w["name"] for w in store.all("workflows")}
    flows = [
        dict(name="Hire → Unity employee + Slack", when_event="candidate.hired", actions=[
            dict(type="system_action", name="create_employee"),
            dict(type="slack_message", url=ECHO, text="New hire: {data.name} ({data.role}, {data.region}) from {data.source}")]),
        dict(name="Strong interview → find similar profiles", when_event="interview.done", filter={"score": ">=7"}, actions=[
            dict(type="mission", agent="sourcer", goal="Find similar profiles to a strong interview",
                 instructions="Interview score {data.score}: look for people like this one in the same pools and districts.")]),
        dict(name="Leaver → talent memory refill", when_event="employee.left", actions=[dict(type="rediscover", limit=2)]),
    ]
    for f in flows:
        if f["name"] not in have:
            out["workflows"].append((await store.add("workflows", f))["id"])
    await _say(store, "demo set up: echo hooks (Zapier, Slack), inbound mappings typeform_application and unity_staff, 3 workflows")
    return out


SAMPLES = {
    "candidate.hired": dict(id="c1", name="Lena Huber", role="Food-Rider", region="Singapore-Tanjong Pagar", source="University job newsletter", stage="hired", need_id="n1"),
    "interview.done": dict(id="i1", candidate_id="c1", status="done", score=8, summary="Knows the inner districts, evening shifts fine."),
    "need.created": dict(id="n1", region="Singapore", role="Food-Rider", required=12, available=4, start="2027-01-15"),
    "employee.left": dict(id="o1", candidate_id="c1", name="Paul Bauer", role="Food-Rider", region="Singapore", status="left", outcome="left"),
}


# ---------- Chief Agent plugin ----------


async def run_mission(store: Store, mission: dict) -> str:
    failed = [d for d in store.all("hook_deliveries") if d["status"] == "failed"][-10:]
    return (f"{len(store.all('hooks'))} hooks, {len(store.all('workflows'))} workflows, {len(store.all('hook_deliveries'))} deliveries "
            f"({len(failed)} failed recently)")


def briefing_part(store: Store, region: str, role: str) -> dict | None:
    if not store.all("hooks") and not store.all("workflows"):
        return None
    ds = store.all("hook_deliveries")[-50:]
    return dict(hooks=len(store.all("hooks")), workflows=[f"{w['name']} ({w['runs']} runs{'' if w['approved'] else ', waiting for approval'})" for w in store.all("workflows")],
                ok=sum(d["status"] == "ok" for d in ds), failed=sum(d["status"] == "failed" for d in ds), text="")


def briefing_markdown(part: dict) -> str:
    return (f"\n## Automations\n{part['hooks']} webhooks, last deliveries {part['ok']} ok / {part['failed']} failed.\n"
            + "\n".join(f"- {w}" for w in part["workflows"][:5]))


# ---------- API ----------


class HookBody(BaseModel):
    url: str
    events: list[str] = ["*"]
    name: str = ""
    filter: dict = {}
    payload_template: str = ""
    preset: str = "generic"
    secret: str = ""


class SubscribeBody(BaseModel):
    target_url: str
    event: str


class InboundBody(BaseModel):
    name: str
    target: str
    field_map: dict
    secret: str = ""


class WorkflowBody(BaseModel):
    name: str
    when_event: str
    filter: dict = {}
    actions: list[dict]


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/hooks/events", operation_id="hooks_events", description="The event catalog.")
    async def events() -> list[str]:
        return EVENTS

    @api.get("/hooks/presets", operation_id="hooks_presets", description="How to connect Zapier, Make, n8n, Slack, Teams or any URL.")
    async def presets() -> dict:
        return PRESETS

    @api.get("/hooks", operation_id="hooks_list", description="Webhooks, inbound mappings, workflows and the last deliveries.")
    async def list_() -> dict:
        return dict(hooks=store.all("hooks"), inbound=store.all("inbound_hooks"), workflows=store.all("workflows"),
                    deliveries=store.all("hook_deliveries")[-30:])

    @api.post("/hooks", operation_id="hooks_add", description="Add an outgoing webhook (events, url, filter, payload template, preset, secret for HMAC).")
    async def add(body: HookBody) -> dict:
        h = await store.add("hooks", dict(name=body.name or body.url[:60], events=body.events, url=body.url, filter=body.filter,
                                          payload_template=body.payload_template, preset=body.preset if body.preset in PRESETS else "generic"))
        _put_secret(store, f"hook:{h['id']}", body.secret)
        return h

    @api.post("/hooks/subscribe", operation_id="hooks_subscribe", description="REST hooks (Zapier): subscribe target_url to one event. Returns {id}.")
    async def subscribe(body: SubscribeBody) -> dict:
        if body.event not in EVENTS and body.event != "*":
            raise HTTPException(422, f"unknown event, use one of {EVENTS}")
        return await store.add("hooks", dict(name=f"REST hook {body.event}", events=[body.event], url=body.target_url, preset="zapier"))

    @api.delete("/hooks/{id}", operation_id="hooks_unsubscribe", description="REST hooks: unsubscribe (deactivates the hook).")
    async def unsubscribe(id: str) -> dict:
        if store.get("hooks", id) is None:
            raise HTTPException(404, "hook does not exist")
        return await store.update("hooks", id, {"active": False})

    @api.get("/hooks/sample/{event}", operation_id="hooks_sample", description="Example payload for an event (Zapier field mapping, polling fallback).")
    async def sample(event: str) -> list[dict]:
        if event not in EVENTS:
            raise HTTPException(404, "unknown event")
        return [dict(event=event, at=time.time(), data=SAMPLES.get(event, {"id": "x1", "name": "Example"}), links={"self": "/api/...", "app": "/#suche"})]

    @api.post("/hooks/{id}/test", operation_id="hooks_test", description="Send a sample event to one hook now.")
    async def test(id: str) -> dict:
        h = store.get("hooks", id)
        if h is None:
            raise HTTPException(404, "hook does not exist")
        ev = (h["events"] + ["candidate.hired"])[0]
        ev = ev if ev in EVENTS else "candidate.hired"
        return await deliver(store, h, dict(event=ev, at=time.time(), data=SAMPLES.get(ev, {"name": "Example"}), links={}))

    @api.post("/hooks/echo", operation_id="hooks_echo", description="Built-in demo receiver: stores what it gets (stands in for Zapier, Slack ...).")
    async def echo(request: Request) -> dict:
        return echo_store(store, (await request.body()).decode(errors="replace"), request.headers.get("x-hackertom-event", ""),
                          request.headers.get("x-hackertom-signature", ""))

    @api.get("/hooks/echo", operation_id="hooks_echo_list", description="What the demo receiver got.")
    async def echo_list() -> list[dict]:
        rows = _echo_db(store).execute("select id, at, event, signature, body from hook_echo order by at desc limit 50").fetchall()
        return [dict(id=i, at=at, event=e, signature=s, body=b) for i, at, e, s, b in rows]

    @api.post("/hooks/inbound", operation_id="hooks_inbound_add", description="Add an incoming mapping: target and field_map {field: 'path.to.value' | '=constant'}.")
    async def inbound_add(body: InboundBody) -> dict:
        h = await store.add("inbound_hooks", dict(name=body.name, target=body.target, field_map=body.field_map))
        _put_secret(store, f"inbound:{body.name}", body.secret)
        return h

    @api.post("/hooks/in/{name}", operation_id="hooks_in", description="Incoming webhook: maps the JSON body with the stored mapping and creates the object.")
    async def inbound(name: str, request: Request) -> dict:
        raw = await request.body()
        secret = _secret(store, f"inbound:{name}")
        if secret:
            sig = request.headers.get("x-hackertom-signature", "")
            if sig != "sha256=" + hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest():
                raise HTTPException(401, "bad signature")
        try:
            body = json.loads(raw or b"{}")
        except json.JSONDecodeError:
            raise HTTPException(400, "body is not JSON") from None
        return await receive(store, name, body)

    @api.post("/workflows", operation_id="workflow_add", description="Add a workflow: when_event, filter, actions [{type: webhook|system_action|email_draft|mission|slack_message|rediscover, ...}].")
    async def wf_add(body: WorkflowBody) -> dict:
        return await store.add("workflows", body.model_dump())

    @api.post("/hooks/demo", operation_id="hooks_demo", description="Set up echo hooks, inbound mappings (typeform_application, unity_staff) and 3 demo workflows.")
    async def demo_() -> dict:
        return await demo(store)

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        if kind == "decisions" and item.get("topic") == TOPIC and item.get("chosen") is not None and (kind, "wf", item["id"]) not in _seen:
            _seen[(kind, "wf", item["id"])] = True
            if m := re.search(r"Workflow (\w+)\.", item.get("reason", "")):
                await approve(store, m.group(1), item["chosen"] == 0)
        if kind not in WATCHED or _testing():
            return
        for event in derive(store, kind, item):
            await emit(store, event, payload(event, kind, item, store))

    return on_change
