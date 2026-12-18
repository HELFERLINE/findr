"""The demo of the search: plays everything in about 90 s, without keys (example data, rules) or with keys (live).

1. Cold start from one sentence (optionally with a website)
2. A round of the Search Lead: missions scout → sourcer → kanal → pruefer
3. A question to the human (job ad); if nobody answers, the demo takes the recommendation after AUTO_ANSWER_S
4. Carries on after the answer
5. A rejection → trust in that source drops → the second round shows what was learned

POST /api/suche/demo/start, POST /api/suche/demo/reset (only data of the search), GET /api/suche/demo.
"""

import asyncio
import os
import time

from fastapi import APIRouter
from pydantic import BaseModel

from server.store import Store

NAME = "suche"
TEXT = "Food delivery service in Singapore needs 20 riders for evenings and weekends from January"
REGION = "Singapore"
PAUSE = 0.0 if "PYTEST_CURRENT_TEST" in os.environ else float(os.environ.get("DEMO_PAUSE_S", "2.5"))
AUTO_ANSWER_S = float(os.environ.get("DEMO_AUTO_ANSWER_S", "30"))
AD_QUESTION = "Also post the rider ad on JobStreet?"
OWN_KINDS = ("candidates", "competitors", "signals", "assessments", "lessons", "missions", "kaltstarts", "feasibility", "channels", "pools")
SUCHE_AGENTS = {"suche", "chef", "scout", "sourcer", "pruefer", "kanal"}
STEPS = [("kaltstart", "Cold start from one sentence"), ("runde1", "Search Lead round: scout → sourcer → channels → checker"),
         ("frage", "Question to a human: paid job ad"), ("weiter", "Continue after the answer"), ("lernen", "A rejection changes source trust"),
         ("runde2", "Second round uses what was learned")]

state: dict = dict(mode="", running=False, started_at=None, step=None, steps=[], error="", task=None)


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


async def say(store: Store, text: str) -> None:
    await store.add("activities", dict(agent="suche", text=f"Demo: {text}", cost_eur=0))


async def _step(store: Store, key: str, status: str, detail: str = "") -> None:
    for s in state["steps"]:
        if s["key"] == key:
            s.update(status=status, detail=detail)
    state["step"] = key
    if detail and status in ("done", "failed"):
        await say(store, detail)
    for q in store.streams:  # Web-App lädt nach
        q.put_nowait("activities")


async def _pause(n: float = 1) -> None:
    await asyncio.sleep(PAUSE * n)


# ---------- Schritte ----------


async def cold_start(store: Store, url: str, text: str = TEXT) -> dict | None:
    ks_mod = _mod("suche_kaltstart")
    if ks_mod is None:
        return None
    ks = await ks_mod.kickoff(store, text, url)
    for _ in range(4 * (60 if state.get("mode") != "live" else 150)):  # höchstens 60 s, live 4 min (Auswertung und Grok brauchen länger)
        cur = store.get("kaltstarts", ks["id"])
        if cur and cur["status"] != "laeuft":
            return cur
        await asyncio.sleep(0.25)
    return store.get("kaltstarts", ks["id"])


DEMO_POOLS = [  # öffentliche Orte in Singapur, wo Rider zu finden sind (Fixture-Modus)
    ("NUS Centre for Future-ready Graduates", "https://nus.edu.sg/cfg/", "uni", "Singapore-Queenstown"),
    ("SMU career centre", "https://www.smu.edu.sg/", "uni", "Singapore-Bugis"),
    ("FastJobs", "https://www.fastjobs.sg/", "jobboerse", "Singapore"),
    ("Part-time job groups on Telegram", "https://telegram.org/", "gruppe", "Singapore"),
    ("Love Cycling SG", "https://www.facebook.com/groups/lovecyclingsg/", "community", "Singapore"),
]


async def seed_fixtures(store: Store, need: dict) -> str:
    """Ohne Keys findet das Web-Sourcing für Rider nichts: die Demo legt Pools und Leute aus den Fixtures an, mit derselben Logik wie die Suche."""
    sourcing = _mod("suche_sourcing")
    job = sourcing.Run(store, need)
    from server.models import KINDS

    if "pools" in KINDS and hasattr(job, "add_pool"):
        for name, url, kind, place in DEMO_POOLS:
            if name.lower() in job.pool_names:
                continue
            await asyncio.sleep(PAUSE * 0.15)
            await job.add_pool(name, url, kind, place, f"Riders around {place} meet or look for work here")
    await job.fixtures("stored data", sourcing.DEMO_EUR)
    return f"{getattr(job, 'pools', 0)} new talent pools, {job.candidates} new people, {job.competitors} new competitors."


async def round_one(store: Store, role: str, need_id: str | None) -> list[dict]:
    """Search Lead plant (Grok, sonst Regel); für die Demo laufen die vier Agents immer in fester Reihenfolge."""
    hirn = _mod("suche_hirn")
    planned, how, _ = await hirn.plan(store, REGION, role)
    by_agent = {m["agent"]: m for m in planned}
    b = hirn.briefing(store, REGION, role)
    places = ", ".join(b["catchment"][:4])
    defaults = {
        "scout": dict(goal=f"Refresh market and job signals for {role} in {REGION}",
                      instructions=f"Evening and weekend demand, open rider jobs and pay in {places}.", why="Fresh numbers for forecast and channel choice."),
        "sourcer": dict(goal=f"Find more {role} in {places}", instructions="Students, bike couriers, people with delivery experience; public professional info only.",
                        why=f"{b['gap']} people missing, only {b['funnel']['total']} leads so far."),
        "kanal": dict(goal=f"Check competitors and channels for {role} in {REGION}", instructions="Who advertises riders right now, where, at what pay? Which channels fit the budget?",
                      why=f"{len(b['competitors'])} competitors known."),
        "pruefer": dict(goal="Review and enrich new leads", instructions="Score against profile and company; search again where must-haves are unknown.",
                        why="Management should see the best first."),
    }
    names = {k: v[0] for k, v in hirn.AGENTS.items()}
    await say(store, "Search Lead plans 4 missions: " + " → ".join(names[a] for a in defaults))
    out = []
    for agent, d in defaults.items():
        m = {**d, **{k: v for k, v in by_agent.get(agent, {}).items() if k in ("goal", "instructions", "why") and v}}
        mission = await store.add("missions", dict(agent=agent, region=REGION, role=role, status="queued", source="chef", need_id=need_id,
                                                   budget_eur=hirn.MISSION_BUDGET[agent], **m))
        await _pause(0.6)
        done = await hirn.execute(store, mission)
        nothing = done["result"].startswith("0 new talent pools, 0 new people") if state.get("mode") == "fixtures" else state.get("mode") == "stored" and not any(p["region"].lower() == REGION.lower() for p in store.all("pools"))
        if agent == "sourcer" and need_id and nothing:
            result = await seed_fixtures(store, store.get("needs", need_id))
            done = await store.update("missions", done["id"], dict(result=result))
            await say(store, f"Sourcer: {result}")
        out.append(done)
        await _pause(0.6)
    return out


async def ad_question(store: Store, need_id: str | None) -> dict:
    """Frage über entscheiden (Mandat möglich)."""
    need = store.get("needs", need_id or "") or dict(required=0, available=0)
    found, gap = sum(c.get("need_id") == need_id and c["stage"] != "rejected" for c in store.all("candidates")), need["required"] - need["available"]
    d = dict(kind="other", question=AD_QUESTION, asked_by="kanal", topic="Stellenanzeige", recommended=0, reversible=False, need_id=need_id,
             reason=f"The search has found {found} {'person' if found == 1 else 'people'} so far for {gap} open places. Competitors advertise on JobStreet too.",
             options=[dict(label="Post it", cost_eur=450, weeks=0, detail="30 days on JobStreet, the Channels agent writes the text"),
                      dict(label="Don't post it", cost_eur=0, weeks=0, detail="The approved channels keep running")])
    sourcing = _mod("suche_sourcing")
    existing = sourcing.open_ad_question(store, REGION) if sourcing and hasattr(sourcing, "open_ad_question") else None
    autopilot = _mod("suche_autopilot")
    decision = existing or (await autopilot.ask(store, d) if autopilot and hasattr(autopilot, "ask") else await store.add("decisions", d))
    await say(store, f"Channels asks a human: {decision['question']}")
    return decision


async def ask_human(store: Store, need_id: str | None) -> dict:
    """Wartet auf den Menschen, sonst nimmt die Demo die Empfehlung."""
    decision = await ad_question(store, need_id)
    end = time.time() + AUTO_ANSWER_S
    while time.time() < end:
        cur = store.get("decisions", decision["id"])
        if cur and cur["chosen"] is not None:
            return cur
        await asyncio.sleep(0.5)
    await say(store, "No answer, so the demo takes the agent's pick")
    return await store.update("decisions", decision["id"], dict(chosen=decision["recommended"]))


async def learn(store: Store) -> str:
    """Eine Absage aus der stärksten Quelle; Trust genau dieser Quelle vorher → nachher.

    Der Trust kommt direkt aus den Stages (source_table), deshalb sofort nach der Absage messen: wartet man,
    zählen inzwischen Einladungen anderer Agents (Gespräch, Follow-up) mit und der Wert kann sogar steigen.
    Nur Kandidaten, die noch nicht verworfen sind: sonst zählt die Absage nicht neu (verworfen → abgelehnt bleibt 'schlecht')."""
    brain = _mod("suche_brain")
    if brain is None:
        return "No candidates to learn from yet"
    dropped = {a["target_id"] for a in store.all("assessments") if a.get("next_action") == "verwerfen"}
    cands = [c for c in store.all("candidates") if c["stage"] == "found" and c["id"] not in dropped]
    if not cands:
        return "No candidates to learn from yet"
    table = brain.source_table(store)
    sources = {brain._source_of(c) for c in cands}
    web = {x for x in sources if "talent memory" not in x} or sources  # lieber eine Web-Quelle als das eigene Gedächtnis zeigen
    src = max(web, key=lambda x: table.get(x, {}).get("found", 0))
    victim = next(c for c in cands if brain._source_of(c) == src)
    before = brain.source_prior(store, src, table)[0]
    await store.update("candidates", victim["id"], dict(stage="rejected"))
    after = brain.source_prior(store, src)[0]
    await say(store, f"{victim['name']} turns out not to fit ({src})")
    return f"Trust in {src} {before * 100:.0f} → {after * 100:.0f} after rejecting {victim['name']}, the next round looks elsewhere first"


KEYS = ("XAI_API_KEY", "OLOSTEP_API_KEY")


def live_possible() -> bool:
    inbound, llm = _mod("suche_inbound"), _mod("suche_llm")
    grok = bool(inbound and inbound._env("XAI_API_KEY")) or bool(llm and llm.available())  # Key oder Grok-Build-CLI
    return bool(inbound and inbound._env("OLOSTEP_API_KEY") and grok)


async def without_search_key(store: Store, text: str, url: str) -> dict | None:
    """Without a search key the web finds nobody. A sentence about the home city then gets the stored places and people, and one question.

    Unlike the guided run it never answers for the human, rejects or deletes. Gives back its cold start, or None: then the normal way is right.
    """
    inbound, rules = _mod("suche_inbound"), _mod("suche_kaltstart")
    if state["running"] or (inbound and inbound._env("OLOSTEP_API_KEY")) or rules.parse_rules(text)["region"] not in ("", REGION):
        return None
    state.update(running=True, started_at=time.time(), error="", mode="stored", steps=[], step=None)
    ks = await rules.kickoff(store, text, url)

    async def work() -> None:
        try:
            while store.get("kaltstarts", ks["id"])["status"] == "laeuft" and time.time() - state["started_at"] < 60:
                await asyncio.sleep(0.25)
            need = store.get("needs", store.get("kaltstarts", ks["id"])["need_id"] or "")
            if need:
                await round_one(store, need["role"], need["id"])
                await ad_question(store, need["id"])
        except Exception as e:  # noqa: BLE001
            state["error"] = str(e)[:200]
            print(f"[suche_demo] without_search_key: {e!r}")
        finally:
            state["running"] = False

    task = asyncio.create_task(work())
    state["task"] = task
    store.running.add(task)
    task.add_done_callback(store.running.discard)
    return ks


def _offline(on: bool) -> None:
    """Fixture-Modus: die Suche-Module sehen während der Demo keine Keys (schnell und reproduzierbar)."""
    llm = _mod("suche_llm")
    if llm is not None:
        llm.offline = on
    for name in ("suche_inbound", "suche_sourcing", "suche_brain", "suche_kaltstart", "suche_channels"):
        mod = _mod(name)
        if mod is None or not hasattr(mod, "_env"):
            continue
        if on and not hasattr(mod, "_demo_env"):
            mod._demo_env = mod._env
            mod._env = lambda k, _orig=mod._demo_env: "" if k in KEYS else _orig(k)
        elif not on and hasattr(mod, "_demo_env"):
            mod._env = mod._demo_env
            del mod._demo_env


async def run(store: Store, url: str = "", mode: str = "auto") -> None:
    live = mode == "live" or (mode == "auto" and live_possible())
    state.update(running=True, started_at=time.time(), error="", mode="live" if live else "fixtures",
                 steps=[dict(key=k, label=label, status="waiting", detail="") for k, label in STEPS])
    current = "kaltstart"
    if not live:
        _offline(True)
    llm = _mod("suche_llm")
    if llm is not None and hasattr(llm, "fast"):
        llm.fast["on"] = live  # live: höchstens 4 Werkzeug-Schritte, 30 s Timeout, Live-Trends einmal pro Tag
    try:
        await say(store, f"Start: “{TEXT}”")
        await _step(store, current, "running")
        ks = await cold_start(store, url)
        need_id = ks.get("need_id") if ks else None
        need = store.get("needs", need_id) if need_id else None
        role = need["role"] if need else (_mod("suche_hirn").default_role(store, REGION) or "Food-Rider")
        await _step(store, current, "done", f"Set up: {need['required'] - need['available']} × {role} in {REGION}" if need else "Set up without a need")
        await _pause()

        current = "runde1"
        await _step(store, current, "running")
        missions, hirn = await round_one(store, role, need_id), _mod("suche_hirn")
        await _step(store, current, "done", "First round finished: " + ", ".join(hirn.AGENTS[m["agent"]][0] for m in missions))
        await _pause()

        current = "frage"
        await _step(store, current, "running")
        d = await ask_human(store, need_id)
        label = d["options"][d["chosen"]]["label"]
        await _step(store, current, "done", f"Answer: {label}" + (" (mandate)" if d.get("decided_by") == "mandat" else ""))
        await _pause()

        current = "weiter"
        await _step(store, current, "running")
        channels = _mod("suche_channels")
        if d["options"][d["chosen"]]["cost_eur"] > 0:
            msg = "Ad draft is ready for JobStreet; nothing goes live automatically. Search continues with outreach in parallel"
            if channels and need:
                try:
                    if not channels._latest(store, need["id"]):
                        await channels.plan_channels(store, need)
                except Exception as e:  # noqa: BLE001
                    print(f"[suche_demo] channels: {e!r}")
        else:
            msg = "No extra ad, the approved channels keep running"
        await _step(store, current, "done", msg)
        await _pause()

        current = "lernen"
        await _step(store, current, "running")
        await _step(store, current, "done", await learn(store))
        await _pause()

        current = "runde2"
        await _step(store, current, "running")
        r = await _mod("suche_hirn").runde(store, REGION, role)
        weak = [s["source"] for s in _mod("suche_hirn").briefing(store, REGION, role)["sources"]["weak"]]
        await _step(store, current, "done", "Second round: " + ("; ".join(m["goal"] for m in r.get("missions", [])) or r.get("why", "").rstrip("."))
                    + (f". Less trusted now: {', '.join(weak)}" if weak else ""))
        await say(store, f"Finished in {time.time() - state['started_at']:.0f} s")
    except Exception as e:  # noqa: BLE001
        state["error"] = f"{type(e).__name__}: {e}"[:200]
        await _step(store, current, "failed", f"Error in {current}: {state['error']}")
    finally:
        _offline(False)
        if llm is not None and hasattr(llm, "fast"):
            llm.fast["on"] = False
        state["running"] = False


# ---------- Zurücksetzen ----------


async def reset(store: Store) -> dict:
    """Löscht nur, was die Suche angelegt hat. needs, plans, interviews, Management bleiben."""
    counts = {}
    for kind in OWN_KINDS:
        counts[kind] = store.db.execute("delete from items where kind = ?", (kind,)).rowcount
    own_questions = [d["id"] for d in store.all("decisions") if d.get("asked_by") in SUCHE_AGENTS or any(
        w in d["question"] for w in ("Dauerbudget", "Standing budget", "Bezahlte Stellenanzeige", AD_QUESTION))]
    for i in own_questions:
        store.db.execute("delete from items where kind = 'decisions' and id = ?", (i,))
    counts["decisions"] = len(own_questions)
    acts = [a["id"] for a in store.all("activities") if a["agent"] == "suche"]
    for i in acts:
        store.db.execute("delete from items where kind = 'activities' and id = ?", (i,))
    counts["activities"] = len(acts)
    store.db.commit()
    for b in store.all("budgets"):
        await store.update("budgets", b["id"], {"spent_eur": 0})
    for name, attrs in (("suche_sourcing", ("running", "handled")), ("suche_autopilot", ("handled",))):
        mod = _mod(name)
        for a in attrs:
            if mod is not None and isinstance(getattr(mod, a, None), set):
                getattr(mod, a).clear()
    ap = _mod("suche_autopilot")
    if ap is not None:
        for region in list(ap.state):
            ap.switch(store, region, False)
    for q in store.streams:
        for kind in (*OWN_KINDS, "decisions", "activities", "budgets"):
            q.put_nowait(kind)
    return counts


# ---------- Router ----------


class StartBody(BaseModel):
    url: str = ""
    fresh: bool = False  # erst alles zurück auf Anfang, damit die Demo zweimal hintereinander gleich läuft
    mode: str = "auto"  # auto (live, wenn XAI- und Olostep-Key da sind), live, fixtures


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/llm/stats", operation_id="suche_llm_stats", description="Grok-Aufrufe dieses Serverlaufs: API, CLI, Cache, Fehler, echte Kosten in USD.")
    async def llm_stats() -> dict:
        llm = _mod("suche_llm")
        return {} if llm is None else {**llm.stats, "backend": llm.backend(), "max_usd": llm.MAX_USD}

    @api.get("/demo", operation_id="suche_demo_status", description="State of the demo: steps with status and result.")
    async def status() -> dict:
        return {k: v for k, v in state.items() if k != "task"} | {"elapsed_s": round(time.time() - state["started_at"]) if state["started_at"] else None}

    @api.post("/demo/start", operation_id="suche_demo_start", description="Start the demo of the search (about 90 s): cold start, round, question to the human, learning, second round.")
    async def start(body: StartBody | None = None) -> dict:
        if state["running"]:
            return {"started": False, "why": "Demo is already running"}
        if body and body.fresh:
            await store.start_over()
        task = asyncio.create_task(run(store, body.url if body else "", body.mode if body else "auto"))
        state["task"] = task
        store.running.add(task)
        task.add_done_callback(store.running.discard)
        return {"started": True}

    @api.post("/demo/pipeline", operation_id="suche_demo_pipeline", description="The whole pipeline across all parts (under 4 min): cold start, round, pools, replies, checker, invitation, interview, hire, onboarding, automations, check-in, learning.")
    async def start_pipeline(body: StartBody | None = None) -> dict:
        if state["running"]:
            return {"started": False, "why": "Demo is already running"}
        if body and body.fresh:
            await store.start_over()
        task = asyncio.create_task(pipeline(store))
        state["task"] = task
        store.running.add(task)
        task.add_done_callback(store.running.discard)
        return {"started": True}

    @api.post("/demo/reset", operation_id="suche_demo_reset", description="Reset the data of the search (candidates, signals, assessments, missions ...) and nothing else.")
    async def do_reset() -> dict:
        if state["running"] and state["task"] is not None:
            state["task"].cancel()
            state["running"] = False
        state.update(steps=[], step=None, started_at=None, error="")
        return {"deleted": await reset(store)}

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change


# ---------- Ganze Pipeline auf Knopfdruck (alle Teile) ----------

PIPE_ANSWER_S = float(os.environ.get("PIPELINE_ANSWER_S", "15"))
PIPE_STEPS = [("daten", "Data feed: company data, weather, events, job market, drivers"), ("insights", "Analyst reads the Flinkbox data and picks the goal"),
              ("kaltstart", "Cold start from the top suggested goal"),
              ("kapazitaet", "Capacity plan: base load vs peaks"), ("runde1", "Search Lead round"), ("pools", "Messages to the top places drafted, not sent"),
              ("antworten", "Test replies come in"), ("pruefer", "Checker scores the leads"), ("einladen", "Best person invited"),
              ("interview", "Interview done"), ("hire", "Hire decision (recommendation taken after 15 s)"), ("onboarding", "Onboarding with bundled approval"),
              ("automation", "Unity employee + Slack echo via automations"), ("checkin", "Check-in day 7"), ("lernen", "Learning: trust and lesson")]


async def _until(fn, timeout: float, every: float = 0.5):
    end = time.time() + timeout
    while time.time() < end:
        r = fn()
        if r:
            return r
        await asyncio.sleep(every)
    return None


async def _answer(store: Store, pred, timeout: float, after: float = 0.0) -> dict | None:
    """Wartet auf eine offene Frage, lässt dem Menschen `after` Sekunden, dann nimmt die Pipeline die Empfehlung."""
    d = await _until(lambda: next((x for x in reversed(store.all("decisions")) if pred(x)), None), timeout)
    if d is None:
        return None
    if d["chosen"] is None and after:
        await say(store, f"Waiting {after:.0f} s for a human on „{d['question']}“, then taking the recommendation")
        done = await _until(lambda: (store.get("decisions", d["id"]) or {}).get("chosen") is not None, after)
        if done:
            return store.get("decisions", d["id"])
    cur = store.get("decisions", d["id"])
    if cur and cur["chosen"] is None:
        cur = await store.update("decisions", d["id"], dict(chosen=cur.get("recommended") or 0))
        await say(store, f"Recommendation taken: {cur['options'][cur['chosen']]['label']} on „{cur['question']}“")
    return cur


GOAL_ORDER = ("coverage_gap", "trend", "peak_hours", "seasonality")


def top_goal_sentence(insights: list[dict]) -> tuple[str, str]:
    """Cold-start sentence from the analyst's top hiring goal for REGION: (sentence, goal text), or (TEXT, "") without one."""
    goals = [i for i in insights if i.get("suggested_goal") and i["suggested_goal"].get("count", 0) > 0 and i["kind"] in GOAL_ORDER
             and (i["suggested_goal"].get("region") or i["region"]).lower() == REGION.lower()]
    if not goals:
        return TEXT, ""
    top = min(goals, key=lambda i: (GOAL_ORDER.index(i["kind"]), -i["confidence"], -i["suggested_goal"]["count"]))
    g = top["suggested_goal"]
    where = f" in {top['place']}" if top["place"] else ""
    return f"Flinkbox food delivery in {REGION} needs {g['count']} riders for evenings{where} from January ({top['title']})", g["text"]


async def pipeline(store: Store) -> None:
    state.update(running=True, started_at=time.time(), error="", mode="pipeline",
                 steps=[dict(key=k, label=label, status="waiting", detail="") for k, label in PIPE_STEPS])
    llm = _mod("suche_llm")
    if llm is not None and hasattr(llm, "fast"):
        llm.fast["on"] = True
    ob_mod = _mod("suche_onboarding")
    old_day = getattr(ob_mod, "DAY", None)
    if ob_mod is not None:
        ob_mod.DAY = 1.0  # ein Tag = 1 s, nur in diesem Lauf
    ctx: dict = {}

    async def step(key: str, coro, timeout: float) -> None:
        await _step(store, key, "running")
        try:
            detail = await asyncio.wait_for(coro, timeout)
            await _step(store, key, "done", detail or "done")
        except Exception as e:  # noqa: BLE001  Timeout oder Fehler: melden und weiter
            await _step(store, key, "failed", f"{key}: {type(e).__name__} {str(e)[:120]}, continuing")

    async def s_daten():
        import csv as _csv

        inbound, feeds, research = _mod("suche_inbound"), _mod("suche_feeds"), _mod("suche_research")
        out = []
        if inbound:
            from server.demo_assets import SHEET_CSV as path  # Flinkbox shift sheet (demo/sheet.csv)
            await inbound.import_rows(store, list(_csv.DictReader(path.open())), f"company data ({path.name})")
            out.append("company data imported")
        if feeds and hasattr(feeds, "refresh_all"):
            try:
                await asyncio.wait_for(feeds.refresh_all(store, REGION, "Food-Rider"), 60)
                out.append("weather, events, job market")
            except Exception as e:  # noqa: BLE001
                out.append(f"feeds failed ({type(e).__name__})")
        if research and hasattr(research, "refresh"):
            try:
                r = await asyncio.wait_for(research.refresh(store, REGION, "Food-Rider"), 45)
                out.append(f"drivers: {str(r.get('text', ''))[:80]}" if isinstance(r, dict) else "drivers")
            except Exception as e:  # noqa: BLE001
                out.append(f"drivers failed ({type(e).__name__})")
        cov = feeds.coverage(store, REGION, "Food-Rider") if feeds and hasattr(feeds, "coverage") else {}
        q = next((cov[k] for k in ("quality", "score", "coverage") if isinstance(cov, dict) and k in cov), None)
        return ", ".join(out) + (f"; coverage {q}" if q is not None else "")

    async def s_kapazitaet():
        cap = _mod("suche_capacity")
        need = store.get("needs", ctx["need_id"]) if ctx.get("need_id") else None
        if cap is None or need is None:
            return "no capacity module or need"
        r = await cap.plan(store, need)
        return str(r.get("summary") or r)[:200]

    async def s_insights():
        ins = _mod("suche_insights")
        if ins is None:
            return "no insights module, using the default sentence"
        found = await ins.run(store)
        ctx["text"], goal = top_goal_sentence(found)
        return f"{len(found)} insights; top goal: {goal}" if goal else f"{len(found)} insights, no goal for {REGION}, using the default sentence"

    async def s_kaltstart():
        auto = _mod("suche_automations")
        if auto is not None:
            await auto.demo(store)  # Workflows Hire → Unity + Slack
        ks = await cold_start(store, "", ctx.get("text") or TEXT)
        ctx["need_id"] = (ks or {}).get("need_id") or next((n["id"] for n in reversed(store.all("needs")) if n["region"] == REGION), None)
        need = store.get("needs", ctx["need_id"]) if ctx["need_id"] else None
        ctx["role"] = need["role"] if need else "Food-Rider"
        return f"{need['required'] - need['available']} × {ctx['role']} in {REGION}" if need else "cold start without a need"

    async def s_runde():
        ms = await round_one(store, ctx["role"], ctx.get("need_id"))
        return "; ".join(f"{m['agent']}: {m['result'][:80]}" for m in ms)

    async def s_pools():
        hirn = _mod("suche_hirn")
        need = store.get("needs", ctx["need_id"]) if ctx.get("need_id") else None
        return await hirn.contact_pools(store, REGION, need)

    async def s_antworten():
        await asyncio.sleep(5)
        fu = _mod("suche_followup")
        # Pools kommen oft erst im Hintergrund der Runde an: kurz warten, Entwürfe zuerst, sonst die größten gefundenen
        open_ = lambda: sorted((p for p in store.all("pools") if p["status"] in ("contacted", "found")),  # noqa: E731
                               key=lambda p: (p["status"] != "contacted", not p.get("draft_ready"), -p.get("reach_estimate", 0)))
        pools = (await _until(open_, 12) or [])[:2]
        out = []
        for p, text in zip(pools, ("Gerne, wir teilen das im nächsten Newsletter an unsere Studierenden.", "Passt, hängen wir ans schwarze Brett.")):
            if p["status"] == "found":  # Demo: der Mensch schickt den Entwurf ab („Mark as contacted“), zählt als contacted
                p = await store.update("pools", p["id"], {"status": "contacted"})
            if p["status"] == "contacted" and fu is not None and hasattr(fu, "reply"):
                await fu.reply(store, pool_id=p["id"], text=f"{text} (test reply)")
            out.append(p["name"])
        return f"{len(out)} test {'reply' if len(out) == 1 else 'replies'}: {', '.join(out)}" if out else "no places to test a reply from"

    async def s_pruefer():
        brain = _mod("suche_brain")
        r = await brain.next_action(store, REGION)
        return f"{r.get('assessed', 0)} scored, {r.get('enriched', 0)} enriched"

    async def s_einladen():
        acts = {a["target_id"]: a for a in store.all("assessments") if a["target_kind"] == "candidates"}
        cands = [c for c in store.all("candidates") if c["stage"] == "found" and (not ctx.get("need_id") or c.get("need_id") == ctx["need_id"])] \
            or [c for c in store.all("candidates") if c["stage"] == "found"]
        if not cands:
            raise ValueError("no candidate to invite")
        order = {"einladen": 0, "behalten": 1, "pruefen": 2, "anreichern": 3, "verwerfen": 9}
        best = min(cands, key=lambda c: (order.get(acts.get(c["id"], {}).get("next_action"), 5), -acts.get(c["id"], {}).get("fit", 0)))
        ctx["cand"] = best["id"]
        if ob_mod is not None and hasattr(ob_mod, "GOOD"):
            ob_mod.GOOD.add(best["id"])  # Demo: die eingestellte Person bleibt, der Lernschritt hebt den Trust der Quelle
        await store.update("candidates", best["id"], dict(stage="invited"))
        iv = await _until(lambda: next((i for i in store.all("interviews") if i["candidate_id"] == best["id"]), None), 10)
        return f"{best['name']} ({best['source']}) invited" + (", interview scheduled" if iv else "")

    async def s_interview():
        cid = ctx["cand"]
        c = store.get("candidates", cid)
        iv = next((i for i in store.all("interviews") if i["candidate_id"] == cid), None)
        body = dict(status="done", score=8, summary=f"{c['name']} knows the inner districts, has an e-bike and a phone, can ride evenings and weekends.",
                    answers=[dict(question="Do you have your own bike or e-bike and a smartphone?", evidence="Own e-bike and a smartphone, showed both on camera.", ok=True),
                             dict(question="Which days and hours could you work?", evidence="Thursday to Sunday, 17:00 to 22:00.", ok=True),
                             dict(question="The customer does not open the door. What do you do?", evidence="Call twice, wait, then contact support.", ok=True)])
        if iv:
            await store.update("interviews", iv["id"], body)
        else:
            await store.add("interviews", dict(candidate_id=cid, **body))
        return f"Interview with {c['name']}: score 8 of 10 (fallback interview, no live call)"

    async def s_hire():
        cid = ctx["cand"]
        d = await _answer(store, lambda x: x.get("kind") == "hire" and x.get("candidate_id") == cid, 20, PIPE_ANSWER_S)
        if d is None:
            raise TimeoutError("no hire decision appeared")
        ok = await _until(lambda: (store.get("candidates", cid) or {}).get("stage") == "hired", 10)
        if not ok and d["chosen"] == 0:
            await store.update("candidates", cid, dict(stage="hired"))
        return f"{d['options'][d['chosen']]['label']}: {store.get('candidates', cid)['name']} is {store.get('candidates', cid)['stage']}"

    async def s_onboarding():
        cid = ctx["cand"]
        ob = await _until(lambda: next((o for o in store.all("onboardings") if o["candidate_id"] == cid), None), 15) if "onboardings" in _kinds() else None
        if ob is None and ob_mod is not None:
            ob = await ob_mod.start(store, store.get("candidates", cid))
        await _answer(store, lambda x: x.get("topic") == "onboarding action" and x.get("candidate_id") == cid and x["chosen"] is None, 10)
        if ob:
            await _until(lambda: any(s["status"] == "blocked" for s in (store.get("onboardings", ob["id"]) or {"steps": []})["steps"]), 6)
            cur = store.get("onboardings", ob["id"]) or ob
            for st in cur["steps"]:  # Demo: die Person schickt die Unterlagen sofort
                if st["type"] == "collect_documents" and st["status"] == "blocked":
                    docs = [d.strip() for d in (st.get("action") or st.get("detail") or "").split(",") if d.strip()]
                    for d in docs[:6]:
                        await ob_mod.add_document(store, ob["id"], d)
            await _answer(store, lambda x: x.get("topic") == "onboarding action" and x.get("candidate_id") == cid and x["chosen"] is None, 4)
            await _until(lambda: all(s["status"] not in ("pending", "blocked") for s in (store.get("onboardings", ob["id"]) or {"steps": []})["steps"]), 12)
        ob = store.get("onboardings", ob["id"]) if ob else None
        ctx["ob"] = ob
        if not ob:
            return "no onboarding module"
        done = sum(s["status"] == "done" for s in ob["steps"])
        return f"{ob['name']} at {ob['company']}: {done} of {len(ob['steps'])} steps done, bundled approval taken"

    async def s_automation():
        auto = _mod("suche_automations")
        if auto is None:
            return "automations not available"
        since = state["started_at"]
        got = await _until(lambda: store.db.execute("select event from hook_echo where at >= ?", (since,)).fetchall() if _has_table(store, "hook_echo") else None, 8)
        unity = store.db.execute("select action from unity_mock where at >= ?", (since,)).fetchall() if _has_table(store, "unity_mock") else []
        events = sorted({r[0] for r in got or []})
        return f"Unity: {', '.join(sorted({r[0] for r in unity})) or 'no action'}; echo (Slack/Zapier) got {len(got or [])} events ({', '.join(events[:5])})"

    async def s_checkin():
        ob = ctx.get("ob")
        if not ob or ob_mod is None:
            return "no onboarding to check in"
        r = await ob_mod.checkin(store, ob["id"], 7)
        return f"Day 7 check-in for {ob['name']}: {str(r.get('status') or r.get('risk') or r)[:140]}"

    async def s_lernen():
        brain = _mod("suche_brain")
        c = store.get("candidates", ctx["cand"]) if ctx.get("cand") else None
        lessons = len(store.all("lessons"))
        src = brain._source_of(c) if brain and c else "?"
        start, _ = (brain.domain_type(src) if brain else ("", 0.0))[1], None
        now = brain.source_prior(store, src)[0] if brain else 0
        last = (store.all("lessons") or [{"rule": ""}])[-1]["rule"]
        return f"Trust in {src} {start * 100:.0f} → {now * 100:.0f} after the hire; {lessons} lessons, latest: {last[:140]}"

    try:
        await say(store, f"Full pipeline start: „{TEXT}“")
        for key, coro, t in (("daten", s_daten(), 120), ("insights", s_insights(), 60), ("kaltstart", s_kaltstart(), 150), ("kapazitaet", s_kapazitaet(), 20), ("runde1", s_runde(), 90), ("pools", s_pools(), 15), ("antworten", s_antworten(), 30),
                             ("pruefer", s_pruefer(), 40), ("einladen", s_einladen(), 15), ("interview", s_interview(), 10),
                             ("hire", s_hire(), PIPE_ANSWER_S + 30), ("onboarding", s_onboarding(), 30), ("automation", s_automation(), 12),
                             ("checkin", s_checkin(), 15), ("lernen", s_lernen(), 10)):
            if key in ("interview", "hire", "onboarding", "checkin", "lernen") and not ctx.get("cand") and key != "lernen":
                coro.close()
                await _step(store, key, "failed", "skipped: nobody invited")
                continue
            await step(key, coro, t)
        await say(store, f"Full pipeline finished in {time.time() - state['started_at']:.0f} s")
    finally:
        if llm is not None and hasattr(llm, "fast"):
            llm.fast["on"] = False
        if ob_mod is not None and old_day is not None:
            ob_mod.DAY = old_day
        state["running"] = False


def _kinds() -> set:
    from server.models import KINDS

    return set(KINDS)


def _has_table(store: Store, name: str) -> bool:
    return bool(store.db.execute("select 1 from sqlite_master where type='table' and name=?", (name,)).fetchone())


