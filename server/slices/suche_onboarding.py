"""Onboarding agent and quality after the hire ("an HR colleague").

When a candidate goes to stage `hired`, an `onboardings` entry runs the company's onboarding flow step by step:
documents, record in the company system (Unity demo mock, webhook or MCP tool, first run of each action needs approval),
welcome message (draft in the outbox), equipment, first shift. Missing documents block the flow and get a reminder.
After the hire, check-ins on day 7, 30 and 90 read performance from company data, send a short feedback draft,
flag early-leaver risk and feed the outcome back: source trust, lessons, talent memory, refill on a leave.

Registered with the Chief Agent through suche_hirn (AGENT + run_mission). Messages to people in German, everything else English.
"""

import asyncio
import json
import os
import random
import re
import sqlite3
import time
import uuid
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server import demo_assets
from server.store import Store

NAME = "suche"
AGENT = dict(key="onboarding", name="Onboarding", title="Brings new hires in (documents, records, welcome, first shift) and checks on day 7/30/90 that it works",
             budget=0.2)
ROOT = Path(__file__).resolve().parents[2]
TEMPLATES = ROOT / "data" / "onboarding" / "templates.json"
DEMO_DB = demo_assets.COMPANY_DB  # Flinkbox demo company (demo/make.py)
GOOD: set[str] = set()  # Demo/Full Pipeline: diese Kandidaten laufen gut (kein Zufall), sonst simuliert
DAY = float(os.environ.get("ONBOARDING_DAY_S", "2"))  # Demo: 2 s are one day (day 7 after 14 s); real: 86400
REMIND_S = float(os.environ.get("ONBOARDING_REMIND_S", "20"))
CHECKIN_DAYS = (7, 30, 90)
TOPIC = "onboarding action"
UNITY_ACTIONS = ("create_employee", "assign_shift", "create_app_account")
DOC_LABELS = {"id": "ID", "work_permit": "work permit", "bank_account": "bank account", "social_security": "social security number",
              "driving_licence": "driving licence", "paramedic_certificate": "paramedic certificate", "trade_certificate": "trade certificate"}

_running: set[str] = set()
_reminded: dict[str, int] = {}
_planned: set[tuple] = set()


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


def _kinds() -> set[str]:
    from server.models import KINDS

    return set(KINDS)


def _testing() -> bool:
    return "PYTEST_CURRENT_TEST" in os.environ


async def _say(store: Store, text: str, cost: float = 0) -> None:
    await store.add("activities", dict(agent="suche", text=f"Onboarding: {text}", cost_eur=round(cost, 4)))


def kind_of(role: str) -> str:
    r = role.lower()
    if any(w in r for w in ("sanit", "rettung", "paramedic", "ambulance")):
        return "rettung"
    if any(w in r for w in ("zusteller", "driver", "paket", "parcel", "fahrer")) and "rider" not in r:
        return "zustellung"
    if any(w in r for w in ("rider", "rad", "bike", "kurier", "courier", "food")):
        return "rider"
    return "technik"


# ---------- flow ----------


async def company_of(store: Store, cand: dict) -> str:
    need = store.get("needs", cand.get("need_id") or "") or {"role": cand.get("role", ""), "region": cand.get("region", "")}
    tm = _mod("suche_talentmemory")
    if tm is not None:
        try:
            return await tm.company_name(store, need)
        except Exception:  # noqa: BLE001
            pass
    return next((c["name"] for c in store.all("companies")), "Our company")


async def flow_for(store: Store, company: str, role: str, region: str = "") -> dict:
    """The company's flow: stored one, else derived by Grok from company knowledge, else the template per role."""
    kind = kind_of(role)
    for f in reversed(store.all("onboarding_flows")):
        if f["company"] == company and (not f["role"] or kind_of(f["role"]) == kind):
            return f
    template = json.loads(TEMPLATES.read_text())[kind]
    steps, source = template, "template"
    knowledge = [c for c in store.all("companies") if c["name"] == company]
    brain = _mod("suche_brain")
    if knowledge and brain is not None and not _testing():
        c = knowledge[0]
        info = {k: c.get(k) for k in ("name", "industry", "notes", "culture", "offer", "website", "must_haves")}
        system = ("You set up the onboarding of a new hire for a company. Use the template and adapt it to what the company says about itself "
                  "(documents, systems, training, equipment). Keep 4-7 steps. Step types only: collect_documents, create_record, send_message, schedule, "
                  "equipment, trigger_action. 'action' only from: create_employee, assign_shift, create_app_account or empty. collect_documents.detail is a "
                  "comma-separated list from: id, work_permit, bank_account, social_security, driving_licence, paramedic_certificate, trade_certificate. "
                  'Answer JSON {"steps": [{"type", "label", "detail", "action"}], "why": "one sentence"}. English labels.')
        try:
            data, cost = await brain.grok_json(store, system, json.dumps({"company": info, "role": role, "template": template}, ensure_ascii=False)[:6000],
                                               label="onboarding flow")
            ok = data and isinstance(data.get("steps"), list) and 3 <= len(data["steps"]) <= 8
            if ok:
                types = {"collect_documents", "create_record", "send_message", "schedule", "equipment", "trigger_action"}
                cleaned = [dict(type=s.get("type"), label=str(s.get("label", ""))[:120], detail=str(s.get("detail", ""))[:300],
                                action=str(s.get("detail", "")) if s.get("type") == "collect_documents" else s.get("action") if s.get("action") in UNITY_ACTIONS else "")
                           for s in data["steps"] if s.get("type") in types]
                if len(cleaned) >= 3:
                    steps, source = cleaned, f"grok ({str(data.get('why', ''))[:120]})"
            if cost:
                await brain.book(store, region, cost, f"Onboarding: derived the onboarding flow for {company} from company knowledge")
        except Exception as e:  # noqa: BLE001
            print(f"[suche_onboarding] flow: {e!r}")
    flow = await store.add("onboarding_flows", dict(company=company, role=role, source=source,
                                                    steps=[dict(status="pending", **{k: s.get(k, "") for k in ("type", "label", "detail", "action")}) for s in steps]))
    await _say(store, f"onboarding flow for {company} ({role}) from {source.split(' (')[0]}: " + ", ".join(s["label"] for s in flow["steps"]))
    return flow


# ---------- actions in company systems ----------


def _mock_db(store: Store) -> sqlite3.Connection:
    store.db.execute("create table if not exists unity_mock (id text primary key, at real, action text, body text)")
    return store.db


def unity(store: Store, action: str, payload: dict) -> dict:
    """Demo company system 'Unity': stores the call and returns an id. Nothing else."""
    if action not in UNITY_ACTIONS:
        raise HTTPException(404, f"Unity has no action {action}")
    rid = f"U-{action[:3].upper()}-{uuid.uuid4().hex[:6]}"
    db = _mock_db(store)
    db.execute("insert into unity_mock values (?, ?, ?, ?)", (rid, time.time(), action, json.dumps(payload, ensure_ascii=False)))
    db.commit()
    return {"ok": True, "id": rid, "action": action, "system": "Unity"}


async def ensure_actions(store: Store) -> None:
    have = {a["name"] for a in store.all("system_actions")}
    for name in UNITY_ACTIONS:
        if name not in have:
            await store.add("system_actions", dict(name=name, system="Unity", mode="mock", url=f"/api/suche/onboarding/mock/unity/{name}",
                                                   body_template='{"name": "{name}", "role": "{role}", "region": "{region}", "company": "{company}"}'))


def _fill(template: str, ctx: dict) -> str:
    return re.sub(r"\{(\w+)\}", lambda m: str(ctx.get(m.group(1), m.group(0))).replace('"', "'"), template or "")


LABEL = {"create_employee": "employee record", "create_app_account": "app account", "assign_shift": "first shift"}


def _bundle(store: Store, ob: dict) -> list[dict]:
    """All not yet approved system actions this onboarding will use, in step order."""
    names = list(dict.fromkeys(s["action"] or "create_employee" for s in ob["steps"]
                               if s["type"] in ("create_record", "equipment", "schedule", "trigger_action") and (s["action"] or s["type"] == "create_record")))
    acts = {a["name"]: a for a in store.all("system_actions")}
    return [acts[n] for n in names if n in acts and not acts[n]["approved"]]


def _names_in(d: dict) -> list[str]:
    m = re.search(r"Actions: ([\w, ]+)\.", d.get("reason", ""))
    return [x.strip() for x in m.group(1).split(",")] if m else [a for a in UNITY_ACTIONS if a in d.get("question", "")]


async def _approve(store: Store, names: list[str]) -> None:
    for a in store.all("system_actions"):
        if a["name"] in names and not a["approved"]:
            await store.update("system_actions", a["id"], {"approved": True})


async def approved(store: Store, action: dict, ob: dict) -> bool | None:
    """True if allowed, None while a human decides. One bundled question per onboarding for all its first-time actions
    (topic 'onboarding action', a mandate then covers the bundle)."""
    if action["approved"]:
        return True
    mine = [d for d in store.all("decisions") if d.get("topic") == TOPIC and f"onboarding {ob['id']}" in d.get("reason", "")]
    if any(d["chosen"] is None for d in mine):
        return None
    if any(d["chosen"] == 0 and action["name"] in _names_in(d) for d in mine):
        await _approve(store, [action["name"]])
        return True
    bundle = _bundle(store, ob) or [action]
    names = [a["name"] for a in bundle]
    systems = sorted({a["system"] for a in bundle})
    what = ", ".join(LABEL.get(n, n.replace("_", " ")) for n in names)
    q = f"Set up {ob['name']} in {' and '.join(systems)}: {what}?"
    reason = (f"First onboarding that needs these actions (onboarding {ob['id']}, {ob['role']} in {ob['region']}). After approval they run on their own "
              f"for every later hire. Actions: {', '.join(names)}.")
    options = [dict(label="Set up", cost_eur=0, weeks=0, detail=f"Run {what} now and for later hires"),
               dict(label="Not now", cost_eur=0, weeks=0, detail="Onboarding waits, a human does it by hand")]
    ent = _mod("entscheiden")
    if ent is not None:
        d = await ent.ask(store, ent.Ask(asked_by="onboarding", topic=TOPIC, question=q, reason=reason, options=options, recommended=0,
                                         reversible=not any(a["irreversible"] for a in bundle), candidate_id=ob["candidate_id"]))
    else:
        d = await store.add("decisions", dict(kind="other", question=q, reason=reason, options=options, candidate_id=ob["candidate_id"]))
    if d.get("chosen") == 0:
        await _approve(store, names)
        return True
    await _say(store, f"asked management once to set up {ob['name']} in {' and '.join(systems)} ({what}); the onboarding waits for that")
    return None


async def execute(store: Store, name: str, ob: dict) -> dict:
    """Runs a system action. Returns {status: done|waiting|blocked, detail}."""
    await ensure_actions(store)
    action = next((a for a in store.all("system_actions") if a["name"] == name), None)
    if action is None:
        return dict(status="blocked", detail=f"No system action '{name}' set up")
    ok = await approved(store, action, ob)
    if ok is None:
        return dict(status="waiting", detail=f"Waiting for approval to run '{name}' in {action['system']}")
    ctx = dict(name=ob["name"], role=ob["role"], region=ob["region"], company=ob["company"], candidate_id=ob["candidate_id"], onboarding_id=ob["id"])
    body = _fill(action["body_template"], ctx)
    try:
        payload = json.loads(body) if body.strip().startswith("{") else {"text": body}
    except json.JSONDecodeError:
        payload = {"text": body}
    try:
        if action["mode"] == "mock":
            r = unity(store, name, payload)
        elif action["mode"] == "mcp":
            connect = _mod("suche_connect")
            r = await connect.use_tool(store, action["connection_id"], action["tool"], payload) if connect else {"error": "no suche_connect"}
        else:
            secret = ""
            connect = _mod("suche_connect")
            if connect is not None:
                try:
                    secret = connect._secret(store, action["id"])
                except Exception:  # noqa: BLE001
                    secret = ""
            async with httpx.AsyncClient(timeout=20) as http:
                resp = await http.request(action["method"], action["url"], json=payload, headers={"X-Secret": secret} if secret else {})
                resp.raise_for_status()
                r = resp.json() if "json" in resp.headers.get("content-type", "") else {"ok": True, "status": resp.status_code}
    except Exception as e:  # noqa: BLE001
        return dict(status="blocked", detail=f"{action['system']} {name} failed: {type(e).__name__}")
    rid = r.get("id") or r.get("result") or "ok"
    return dict(status="done", detail=f"{action['system']}: {name} → {str(rid)[:60]}")


# ---------- running an onboarding ----------


def _address(cand: dict) -> str:
    m = re.search(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", f"{cand.get('source_url', '')} {cand.get('message', '')}")
    return m[0] if m else f"{cand['name']} (address from the interview)"


async def _outbox(store: Store, cand: dict, subject: str, body: str, campaign: str) -> str:
    email = _mod("suche_email")
    if email is not None and hasattr(email, "email_outbox_add"):
        try:
            await email.email_outbox_add(store, _address(cand), subject, body, related=f"candidates:{cand['id']}", campaign=campaign,
                                         created_by="onboarding", reason="Onboarding")
            return "draft in the outbox"
        except Exception as e:  # noqa: BLE001
            print(f"[suche_onboarding] outbox: {e!r}")
    return "draft noted (no outbox)"


def _first(name: str) -> str:
    return name.split()[0] if name and not re.fullmatch(r"[A-ZÄÖÜ]\. ?[A-ZÄÖÜ]\.", name) else ""


def welcome(ob: dict, steps: list[dict]) -> str:
    docs = next((s["action"] or s["detail"] for s in steps if s["type"] == "collect_documents"), "")
    need = [DOC_LABELS.get(d.strip(), d.strip()) for d in docs.split(",") if d.strip() and d.strip() not in ob["documents"]]
    hello = f"Hi {_first(ob['name'])}," if _first(ob["name"]) else "Hi,"
    lines = [hello, "", f"welcome to {ob['company']}! Great to have you with us as a {ob['role']} in {ob['region']}.", "", "Your next steps:"]
    lines += [f"- {s['label']}" + (f" ({s['detail']})" if s["detail"] and s["type"] in ("equipment", "schedule") else "") for s in steps if s["type"] != "send_message"]
    if need:
        lines += ["", "Please still send us: " + ", ".join(need) + "."]
    lines += ["", "Questions? Just reply to this message.", "", "Best wishes,", f"your team at {ob['company']}"]
    return "\n".join(lines)


def already_employed(store: Store, ob: dict) -> str:
    """Is this person already in the company system (own staff via suche_outcomes, or another onboarding)?"""
    outcomes = _mod("suche_outcomes")
    if outcomes is not None and "staff" in _kinds():
        cand = store.get("candidates", ob["candidate_id"]) or {}
        email = re.search(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", f"{cand.get('source_url', '')} {cand.get('message', '')}")
        m = outcomes.staff_match(store, dict(name=ob["name"], region=ob["region"], email=email[0] if email else ""))
        if m and m["confidence"] >= 0.8 and m["staff"]["status"] == "active" and m["staff"].get("source") != f"onboarding {ob['id']}":
            return f"already employed ({m['how']}: {m['staff']['name']})"
    for o in store.all("onboardings"):
        if o["id"] != ob["id"] and o["name"] == ob["name"] and o["company"] == ob["company"] and o["status"] in ("running", "done"):
            return f"already onboarded ({o['id']})"
    return ""


async def run(store: Store, ob_id: str) -> dict:
    """Runs the next pending steps in order until one blocks or waits."""
    if ob_id in _running:
        return store.get("onboardings", ob_id) or {}
    _running.add(ob_id)
    try:
        ob = store.get("onboardings", ob_id)
        if ob is None or ob["status"] in ("done", "left"):
            return ob or {}
        cand = store.get("candidates", ob["candidate_id"]) or {"id": ob["candidate_id"], "name": ob["name"], "source_url": "", "message": ""}
        steps = ob["steps"]
        for i, s in enumerate(steps):
            if s["status"] == "done":
                continue
            res = await do_step(store, ob, cand, s, steps)
            steps[i] = {**s, **res, "at": time.time()}
            ob = await store.update("onboardings", ob_id, {"steps": steps, "status": "running" if res["status"] == "done" else "blocked"})
            if res["status"] != "done":
                if s["type"] == "collect_documents":
                    _schedule(store, ob_id, "remind", REMIND_S)
                return ob
        ob = await store.update("onboardings", ob_id, {"status": "done", "done": time.time()})
        await _say(store, f"{ob['name']} is fully onboarded at {ob['company']} ({len(steps)} steps). Check-ins on day 7, 30 and 90 are planned.")
        for day in CHECKIN_DAYS:
            _schedule(store, ob_id, f"checkin:{day}", day * DAY)
        return ob
    finally:
        _running.discard(ob_id)


async def do_step(store: Store, ob: dict, cand: dict, s: dict, steps: list[dict]) -> dict:
    t = s["type"]
    if t == "collect_documents":
        wanted = [d.strip() for d in (s["action"] or s["detail"]).split(",") if d.strip() and not d.startswith(("Missing", "All "))]
        missing = [d for d in wanted if not ob["documents"].get(d)]
        if missing:
            return dict(status="blocked", detail="Missing: " + ", ".join(DOC_LABELS.get(d, d) for d in missing))
        return dict(status="done", detail="All documents received: " + ", ".join(DOC_LABELS.get(d, d) for d in wanted))
    if t == "create_record":
        if why := already_employed(store, ob):
            return dict(status="done", detail=f"Skipped: {why}")
        r = await execute(store, s["action"] or "create_employee", ob)
        if r["status"] == "done" and "staff" in _kinds() and not any(x.get("source") == f"onboarding {ob['id']}" for x in store.all("staff")):
            email = re.search(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", f"{cand.get('source_url', '')} {cand.get('message', '')}")
            await store.add("staff", dict(name=ob["name"], email=email[0] if email else "", region=ob["region"], role=ob["role"], status="active",
                                          company=ob["company"], source=f"onboarding {ob['id']}"))
        return r
    if t == "send_message":
        where = await _outbox(store, cand, f"Willkommen bei {ob['company']}!", welcome(ob, steps), f"onboarding-welcome-{ob['id']}")
        return dict(status="done", detail=f"Welcome message with checklist: {where}")
    if t in ("equipment", "schedule", "trigger_action"):
        orig = s["detail"].split(" | ")[0]  # Vorlagentext bleibt, Status kommt dahinter
        if s["action"]:
            r = await execute(store, s["action"], ob)
            return dict(status=r["status"], detail=f"{orig + ' | ' if orig else ''}{r['detail']}")
        auto = _mod("suche_automations")
        if t == "trigger_action" and auto is not None:  # ohne eigenen Connector: als Event an die Workflows (Zapier, Make, Firmensystem ...)
            await auto.emit(store, "onboarding.trigger", auto.payload("onboarding.trigger", "onboardings", {**ob, "step": s["label"], "detail": orig}))
            return dict(status="done", detail=f"{orig + ' | ' if orig else ''}sent as event onboarding.trigger to workflows and hooks")
        return dict(status="done", detail=orig or "noted")
    return dict(status="done", detail="noted")


async def start(store: Store, cand: dict) -> dict:
    existing = next((o for o in store.all("onboardings") if o["candidate_id"] == cand["id"]), None)
    if existing:
        return existing
    company = await company_of(store, cand)
    need = store.get("needs", cand.get("need_id") or "")
    role = need["role"] if need else cand.get("role", "")  # the job they are hired for, not what they do today ("Student")
    flow = await flow_for(store, company, role, cand.get("region", ""))
    ob = await store.add("onboardings", dict(candidate_id=cand["id"], name=cand["name"], company=company, role=role,
                                             region=cand.get("region", ""), source=cand.get("source", ""), started=time.time(),
                                             steps=[{**s, "status": "pending", "detail": s.get("detail", ""), "at": None} for s in flow["steps"]]))
    await _say(store, f"started for {ob['name']} at {company} ({len(ob['steps'])} steps, flow: {flow['source'].split(' (')[0]})")
    return await run(store, ob["id"])


def _schedule(store: Store, ob_id: str, what: str, delay: float) -> None:
    if _testing() or (ob_id, what) in _planned:
        return
    _planned.add((ob_id, what))

    async def later() -> None:
        await asyncio.sleep(delay)
        _planned.discard((ob_id, what))
        try:
            if what == "remind":
                await remind(store, ob_id)
            elif what.startswith("checkin:"):
                await checkin(store, ob_id, int(what.split(":")[1]))
        except Exception as e:  # noqa: BLE001
            await _say(store, f"{what} failed: {type(e).__name__}")

    task = asyncio.create_task(later())
    store.running.add(task)
    task.add_done_callback(store.running.discard)


async def remind(store: Store, ob_id: str) -> None:
    ob = store.get("onboardings", ob_id)
    step = next((s for s in (ob or {}).get("steps", []) if s["type"] == "collect_documents" and s["status"] == "blocked"), None)
    if ob is None or step is None or _reminded.get(ob_id, 0) >= 2:
        return
    _reminded[ob_id] = _reminded.get(ob_id, 0) + 1
    cand = store.get("candidates", ob["candidate_id"]) or {"id": ob["candidate_id"], "name": ob["name"], "source_url": "", "message": ""}
    missing = step["detail"].removeprefix("Missing: ")
    hello = f"Hi {_first(ob['name'])}," if _first(ob["name"]) else "Hi,"
    body = (f"{hello}\n\nkurze Erinnerung: Für deinen Start bei {ob['company']} fehlen uns noch: {missing}. "
            "Du kannst sie einfach als Foto oder PDF auf diese Nachricht schicken.\n\nDanke dir und liebe Grüße")
    followup = _mod("suche_followup")
    where = await _outbox(store, cand, "Erinnerung: Unterlagen für deinen Start", body, f"onboarding-docs-{ob_id}")
    await _say(store, f"reminded {ob['name']} about missing documents ({missing}); {where}" + (" (follow-up agent sees it in the outbox)" if followup else ""))
    _schedule(store, ob_id, "remind", REMIND_S * 2)


async def add_document(store: Store, ob_id: str, doc: str, value: str = "received") -> dict:
    ob = store.get("onboardings", ob_id)
    if ob is None:
        raise HTTPException(404, "onboarding does not exist")
    doc = doc.strip().lower().replace(" ", "_")
    ob = await store.update("onboardings", ob_id, {"documents": {**ob["documents"], doc: value[:200] or "received"}})
    await _say(store, f"{ob['name']} sent {DOC_LABELS.get(doc, doc)}")
    steps = [{**s, "status": "pending"} if s["type"] == "collect_documents" and s["status"] == "blocked" else s for s in ob["steps"]]
    await store.update("onboardings", ob_id, {"steps": steps})
    return await run(store, ob_id)


# ---------- quality after the hire ----------


def baseline() -> dict:
    """Company benchmark from the connected demo database: average stars, no-shows per shift, share who left in 30 days."""
    out = dict(stars=4.1, no_show_rate=0.05, early_leave=0.2, source="defaults")
    if not DEMO_DB.exists():
        return out
    try:
        db = sqlite3.connect(DEMO_DB)
        out["stars"] = round(db.execute("select avg(stars) from ratings").fetchone()[0] or 4.1, 2)
        total, left = db.execute("select count(*), sum(left_at is not null and julianday(left_at) - julianday(hired_at) <= 30) from riders").fetchone()
        out["early_leave"] = round((left or 0) / max(1, total), 2)
        needed, filled = db.execute("select sum(needed), sum(filled) from shifts").fetchone()
        out["no_show_rate"] = round(max(0.0, 1 - (filled or 0) / max(1, needed or 1)) / 4, 3)
        out["source"] = "company database"
    except Exception:  # noqa: BLE001
        pass
    return out


def performance(ob: dict, day: int, base: dict) -> dict:
    """Numbers for the person, simulated around the company baseline (demo: no shift data for new hires yet)."""
    rnd = random.Random(f"{ob['candidate_id']}:{day}")
    if ob["candidate_id"] in GOOD:  # Demo: bleibt, gute Werte, deterministisch
        return dict(shifts=max(4, round(day * 0.6)), rating=round(min(5.0, base["stars"] + 0.3), 1), no_shows=0)
    trouble = random.Random(ob["candidate_id"]).random() < 0.3  # about 3 in 10 hires struggle
    shifts = max(1, round(day * (0.55 if not trouble else 0.35) * rnd.uniform(0.8, 1.2))) if day <= 30 else round(day * 0.5)
    stars = round(min(5.0, max(2.5, base["stars"] + rnd.uniform(-0.3, 0.4) - (0.7 if trouble else 0))), 1)
    no_shows = sum(rnd.random() < base["no_show_rate"] * (6 if trouble else 1) for _ in range(shifts))
    return dict(shifts=shifts, rating=stars, no_shows=no_shows)


def risk_of(p: dict, base: dict) -> str:
    score = (p["rating"] < base["stars"] - 0.4) + (p["no_shows"] >= 2) + (p["shifts"] < 3)
    return "high" if score >= 2 else "medium" if score == 1 else "low"


async def checkin(store: Store, ob_id: str, day: int) -> dict:
    ob = store.get("onboardings", ob_id)
    if ob is None or ob["status"] == "left" or any(c["day"] == day for c in ob["checkins"]):
        return ob or {}
    base = baseline()
    p = performance(ob, day, base)
    risk = risk_of(p, base)
    note = (f"Day {day}: {p['shifts']} shifts, rating {p['rating']} (company average {base['stars']}), {p['no_shows']} no-shows; early-leaver risk {risk}. "
            f"Numbers estimated from the {base['source']} baseline, no live shift data for new hires yet.")
    cand = store.get("candidates", ob["candidate_id"]) or {"id": ob["candidate_id"], "name": ob["name"], "source_url": "", "message": ""}
    hello = f"Hi {_first(ob['name'])}," if _first(ob["name"]) else "Hi,"
    ask = ("wie läuft es bei dir? Wenn etwas nicht passt (Schichten, Ausrüstung, Team), sag es uns, wir finden eine Lösung." if risk != "low"
           else "danke für deine ersten Wochen, deine Bewertungen sind richtig gut! Gibt es etwas, das wir besser machen können?")
    where = await _outbox(store, cand, f"Kurzes Feedback nach {day} Tagen", f"{hello}\n\n{ask}\n\nLiebe Grüße\ndein Team von {ob['company']}",
                          f"onboarding-checkin-{ob_id}-{day}")
    checkins = [*ob["checkins"], dict(day=day, at=time.time(), rating=p["rating"], no_shows=p["no_shows"], shifts=p["shifts"], risk=risk, note=note)]
    ob = await store.update("onboardings", ob_id, {"checkins": checkins, "risk": risk})
    await _say(store, f"check-in {ob['name']} day {day}: rating {p['rating']}, {p['shifts']} shifts, {p['no_shows']} no-shows, risk {risk}; feedback {where}")
    left = risk == "high" and day >= 30 or risk == "high" and day == 7 and random.Random(ob["candidate_id"]).random() < 0.5
    if left:
        await leave(store, ob, f"left after {day} days (rating {p['rating']}, {p['no_shows']} no-shows)")
    elif day == 30:
        await settle(store, ob, "stayed", f"still active after 30 days, rating {p['rating']}")
    return store.get("onboardings", ob_id) or ob


async def settle(store: Store, ob: dict, outcome: str, why: str) -> None:
    """Outcome back into sourcing: lesson for the source, talent memory with rehire_ok."""
    ob = await store.update("onboardings", ob["id"], {"outcome": outcome, **({"status": "left"} if outcome == "left" else {})})
    brain = _mod("suche_brain")
    src = brain._source_of(store.get("candidates", ob["candidate_id"]) or {"source": ob["source"], "source_url": ""}) if brain else ob["source"]
    stats = retention(store).get(src, {})
    rule = (f"{src}: hires who stay count for this source ({stats.get('stayed', 0)} stayed, {stats.get('left', 0)} left early)" if outcome == "stayed"
            else f"{src}: {ob['name']} {why}; be careful with this source for {ob['role']} ({stats.get('left', 0)} of {stats.get('stayed', 0) + stats.get('left', 0)} left early)")
    await store.add("lessons", dict(profile_key="", source=src, rule=rule[:200], evidence=f"onboarding {ob['id']}: {why}"[:300],
                                    weight=0.2 if outcome == "stayed" else -0.3))
    rehire = outcome == "stayed" or "no-shows" not in why
    if outcome == "left" and "staff" in _kinds():
        for x in store.all("staff"):
            if x.get("source") == f"onboarding {ob['id']}":
                await store.update("staff", x["id"], dict(status="left", left_at=time.strftime("%Y-%m-%d"), left_reason=why[:200], rehire_ok=rehire))
    talent = next((t for t in store.all("talents") if t.get("candidate_id") == ob["candidate_id"]), None)
    body = dict(outcome="hired", rehire_ok=rehire, reject_reason="" if outcome == "stayed" else why[:200], campaign=f"onboarding {ob['company']}")
    if talent:
        await store.update("talents", talent["id"], body)
    else:
        await store.add("talents", dict(name=ob["name"], role=ob["role"], region=ob["region"], candidate_id=ob["candidate_id"], **body))
    await _say(store, f"{ob['name']} {outcome} ({why}). Trust in source {src} adjusted, lesson written, talent memory: rehire {'ok' if rehire else 'not ok'}.")


async def leave(store: Store, ob: dict, why: str) -> None:
    await settle(store, ob, "left", why)
    need = store.get("needs", (store.get("candidates", ob["candidate_id"]) or {}).get("need_id") or "") or \
        next((n for n in store.all("needs") if n["region"].lower() in ob["region"].lower()), None)
    tm = _mod("suche_talentmemory")
    text = f"{ob['name']} left early, one more {ob['role']} needed in {ob['region']}"
    if need is not None and tm is not None:
        try:
            r = await tm.rediscover(store, need, limit=2)
            text += f"; reactivated {len(r.get('reactivated', []))} people from the talent memory"
        except Exception as e:  # noqa: BLE001
            print(f"[suche_onboarding] rediscover: {e!r}")
    await _say(store, f"refill: {text}.")


def retention(store: Store) -> dict[str, dict]:
    """Per source: how many hires stayed past day 30 and how many left early."""
    brain = _mod("suche_brain")
    out: dict[str, dict] = {}
    for o in store.all("onboardings"):
        if o["outcome"] not in ("stayed", "left"):
            continue
        c = store.get("candidates", o["candidate_id"]) or {"source": o["source"], "source_url": ""}
        src = brain._source_of(c) if brain else o["source"]
        x = out.setdefault(src, dict(stayed=0, left=0))
        x[o["outcome"]] += 1
    return out


def qa(store: Store) -> dict:
    obs = store.all("onboardings")
    ret = retention(store)
    return dict(running=sum(o["status"] == "running" for o in obs), blocked=sum(o["status"] == "blocked" for o in obs),
                done=sum(o["status"] == "done" for o in obs), left=sum(o["status"] == "left" for o in obs),
                high_risk=[o["name"] for o in obs if o["risk"] == "high" and o["status"] != "left"],
                blocked_steps=[f"{o['name']}: {s['label']} ({s['detail']})" for o in obs for s in o["steps"] if s["status"] in ("blocked", "waiting")][:6],
                retention_30d={k: dict(v, rate=round(v["stayed"] / max(1, v["stayed"] + v["left"]), 2)) for k, v in ret.items()})


# ---------- Chief Agent plugin ----------


async def run_mission(store: Store, mission: dict) -> str:
    """Resume every onboarding that is not finished, start missing ones for hires."""
    for c in store.all("candidates"):
        if c["stage"] == "hired" and not any(o["candidate_id"] == c["id"] for o in store.all("onboardings")):
            await start(store, c)
    for o in store.all("onboardings"):
        if o["status"] in ("running", "blocked"):
            await run(store, o["id"])
    q = qa(store)
    return f"onboardings: {q['running']} running, {q['blocked']} blocked, {q['done']} done, {q['left']} left; high risk: {', '.join(q['high_risk']) or 'none'}"


def propose(b: dict) -> list[dict]:
    part = b.get("onboarding") or {}
    if not part.get("blocked_steps") or "onboarding" in {m["agent"] for m in b.get("missions", [])[-3:]}:
        return []
    return [dict(agent="onboarding", goal="Unblock onboardings", instructions="Resume blocked onboardings, remind people about missing documents.",
                 why=f"{len(part['blocked_steps'])} onboarding steps are blocked or waiting.")]


def briefing_part(store: Store, region: str, role: str) -> dict | None:
    if not store.all("onboardings"):
        return None
    q = qa(store)
    ret = ", ".join(f"{k} {v['stayed']}/{v['stayed'] + v['left']}" for k, v in q["retention_30d"].items()) or "no 30-day results yet"
    q["text"] = ""
    q["summary"] = f"{q['running']} running, {q['blocked']} blocked, {q['done']} done, {q['left']} left early; still there after 30 days per source: {ret}"
    return q


def briefing_markdown(part: dict) -> str:
    lines = ["\n## Onboarding and quality after the hire", part["summary"]]
    lines += [f"- blocked: {s}" for s in part["blocked_steps"][:4]]
    if part["high_risk"]:
        lines.append(f"- early-leaver risk high: {', '.join(part['high_risk'])}")
    return "\n".join(lines)


# ---------- API ----------


class StartBody(BaseModel):
    candidate_id: str


class DocBody(BaseModel):
    doc: str
    value: str = "received"


class ActionBody(BaseModel):
    name: str
    system: str = "Company system"
    mode: str = "webhook"
    method: str = "POST"
    url: str = ""
    body_template: str = ""
    secret: str = ""
    connection_id: str = ""
    tool: str = ""
    irreversible: bool = False


class FlowBody(BaseModel):
    company: str
    role: str = ""
    steps: list[dict]


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/onboarding", operation_id="onboarding_list", description="All onboardings with steps and check-ins, plus quality numbers (retention after 30 days per source).")
    async def list_() -> dict:
        return dict(onboardings=store.all("onboardings"), qa=qa(store), flows=store.all("onboarding_flows"), actions=store.all("system_actions"))

    @api.post("/onboarding/start", operation_id="onboarding_start", description="Start onboarding for a hired candidate (also starts by itself when stage becomes hired).")
    async def start_(body: StartBody) -> dict:
        c = store.get("candidates", body.candidate_id)
        if c is None:
            raise HTTPException(404, "candidate does not exist")
        return await start(store, c)

    @api.post("/onboarding/{id}/document", operation_id="onboarding_document",
              description="A document or answer from the person (doc: id, work_permit, bank_account, social_security, driving_licence, ...). Unblocks the flow.")
    async def document(id: str, body: DocBody) -> dict:
        return await add_document(store, id, body.doc, body.value)

    @api.post("/onboarding/{id}/checkin", operation_id="onboarding_checkin", description="Run a check-in now (day 7, 30 or 90), for demos.")
    async def checkin_(id: str, day: int = 7) -> dict:
        return await checkin(store, id, day)

    @api.post("/onboarding/flow", operation_id="onboarding_flow_set", description="Set a company's own onboarding flow (steps with type, label, detail, action).")
    async def flow(body: FlowBody) -> dict:
        steps = [dict(type=s.get("type", "trigger_action"), label=str(s.get("label", "")), detail=str(s.get("detail", "")),
                      action=str(s.get("action") or (s.get("detail", "") if s.get("type") == "collect_documents" else "")),
                      status="pending") for s in body.steps]
        return await store.add("onboarding_flows", dict(company=body.company, role=body.role, source="manual", steps=steps))

    @api.post("/onboarding/actions", operation_id="onboarding_action_add",
              description="Register an action in a company system: HTTP webhook (method, url, secret header, body template with {name} {role} {region} {company}) or MCP tool.")
    async def action(body: ActionBody) -> dict:
        a = await store.add("system_actions", dict(name=body.name, system=body.system, mode=body.mode if body.mode in ("mock", "webhook", "mcp") else "webhook",
                                                   method=body.method, url=body.url, body_template=body.body_template, connection_id=body.connection_id,
                                                   tool=body.tool, irreversible=body.irreversible))
        connect = _mod("suche_connect")
        if body.secret and connect is not None:
            connect._put_secret(store, a["id"], body.secret)
        return a

    @api.post("/onboarding/mock/unity/{action}", operation_id="unity_mock", description="Demo company system 'Unity': stores the call and returns an id.")
    async def mock(action: str, payload: dict) -> dict:
        return unity(store, action, payload)

    @api.get("/onboarding/mock/unity", operation_id="unity_mock_list", description="What the Unity demo system received.")
    async def mock_list() -> list[dict]:
        rows = _mock_db(store).execute("select id, at, action, body from unity_mock order by at").fetchall()
        return [dict(id=i, at=at, action=a, body=json.loads(b)) for i, at, a, b in rows]

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        if _testing():
            return
        if kind == "candidates" and item.get("stage") == "hired" and ("hired", item["id"]) not in _planned:
            _planned.add(("hired", item["id"]))
            if not any(o["candidate_id"] == item["id"] for o in store.all("onboardings")):
                await start(store, item)
            return
        if kind == "decisions" and item.get("topic") == TOPIC and item.get("chosen") is not None and ("decided", item["id"]) not in _planned:
            _planned.add(("decided", item["id"]))
            names = _names_in(item)
            name = ", ".join(names) or "the action"
            if item["chosen"] == 0:
                await _approve(store, names)
            for o in store.all("onboardings"):
                if any(s["status"] == "waiting" for s in o["steps"]):
                    if item["chosen"] == 0:
                        steps = [{**s, "status": "pending"} if s["status"] == "waiting" else s for s in o["steps"]]
                        await store.update("onboardings", o["id"], {"steps": steps})
                        await run(store, o["id"])
                    else:
                        steps = [{**s, "status": "blocked", "detail": f"Not allowed by management: a human does '{name}' by hand"} if s["status"] == "waiting" else s
                                 for s in o["steps"]]
                        await store.update("onboardings", o["id"], {"steps": steps, "status": "blocked"})
                        await _say(store, f"{o['name']}: '{name}' not allowed, a human does that step by hand")

    return on_change
