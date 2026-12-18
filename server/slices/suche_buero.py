"""The team page: all agents as colleagues with a status and direct messages.

Reads missions, activities and decisions to show who is doing what (GET /api/suche/buero/state).
A message to a search agent (POST /api/suche/buero/dm) becomes a directive and a mission; the agent confirms with a plan
at once and reports its result later as `messages`.
"""

import asyncio
import re
import time

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.slices.sprache import german
from server.store import Store

NAME = "suche"


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except Exception:  # noqa: BLE001
        return None


# Schlüssel -> Anzeige. team: wem die Figur gehört, dm: ob man ihr eine Anweisung schicken kann.
AGENTS = {
    "management": dict(name="Chief", title="Chief Agent", team="management", dm=False,
                       charter="Talks to you and the board, keeps all directives and the big picture. Lives in the Management tab (Agent 1on1)."),
    "chef": dict(name="Lead", title="Sourcing lead", team="suche", dm=False,
                 charter="Plans the next 1-3 missions for the sourcing team from the briefing and hands them out within the budget."),
    "scout": dict(name="Scout", title="Signals and market", team="suche", dm=True,
                  charter="Reads the market: jobs, population, competitors' ads, company data. Tells the team where people are."),
    "sourcer": dict(name="Sourcer", title="Finds people", team="suche", dm=True,
                    charter="Finds real people who fit the role in the catchment area, with source and a draft message."),
    "pruefer": dict(name="Checker", title="Checks and enriches", team="suche", dm=True,
                    charter="Checks every find like a recruiter: fit, trust, red flags, next step. Enriches what is unclear."),
    "kanal": dict(name="Channels", title="Channels, ads, competitors", team="suche", dm=True,
                  charter="Picks channels and ads with cost and expected applications, watches where competitors post."),
    "auswertung": dict(name="Forecast", title="Forecast and budget", team="auswertung", dm=False,
                       charter="Turns plans into forecasts and open seats, and prices every way to fill them."),
    "gespraech": dict(name="Interviewer", title="Video interviews", team="gespraech", dm=False,
                      charter="Runs the video interviews, scores answers and proposes hires."),
}
WORKERS = ("scout", "sourcer", "pruefer", "kanal")

# activity-Text -> Suche-Agent, falls der Text ihn nicht vorne nennt
KEYWORDS = [
    ("pruefer", r"geprüft|bewert|angereichert|nachsuche|prüf|assess|checked|enrich|red flag"),
    ("kanal", r"kanal|kanäle|anzeige|inserat|konkurren|channel|\bads?\b|competitor"),
    ("scout", r"signal|markt|jobmarkt|firmendaten|bevölkerung|osm|einzugsgebiet|market|catchment"),
    ("sourcer", r"kandidat|sourcing|olostep|gefunden|anschreiben|leute|candidate|found|people"),
    ("chef", r"^chef|^lead|runde|round|autopilot|plan"),
]


def who(activity: dict) -> str:
    """Welche Figur hat diese activity gemacht."""
    agent, text = activity.get("agent", ""), (activity.get("text") or "").strip().lower()
    if agent != "suche":
        return agent if agent in AGENTS else "management"
    first = text.split(" ", 1)[0].rstrip(":")
    if first in ("chef", "scout", "sourcer", "pruefer", "kanal"):
        return first
    if first.startswith("mission"):
        m = re.search(r"mission (\w+)", text)
        if m and m.group(1) in AGENTS:
            return m.group(1)
    for key, pattern in KEYWORDS:
        if re.search(pattern, text):
            return key
    return "chef"


def waiter(decision: dict) -> str:
    """Wer an der Tür zum Chef-Büro auf diese Entscheidung wartet."""
    q = f"{decision.get('question', '')} {decision.get('reason', '')}".lower()
    if decision.get("kind") == "hire":
        return "gespraech"
    asker = {"Forecast": "auswertung", "mailroom": "chef", "followup": "chef"}.get(decision.get("asked_by", ""), decision.get("asked_by", ""))
    if asker in AGENTS:
        return asker
    if re.search(r"anzeige|inserat|kanal|channel", q):
        return "kanal"
    if re.search(r"autopilot|weitersuch|dauerbudget|mandat", q):
        return "chef"
    return "auswertung"


def _midnight() -> float:
    t = time.localtime()
    return time.mktime((t.tm_year, t.tm_mon, t.tm_mday, 0, 0, 0, 0, 0, -1))


def _name(region: str | None) -> str:
    """Die Suche speichert Wien auch auf Deutsch, das ist dasselbe Büro wie Vienna."""
    region = (region or "").strip()
    return "Vienna" if region.lower() == "wien" else region


def _regions(store: Store) -> list[str]:
    seen: list[str] = []
    for kind in ("needs", "budgets", "missions"):
        for x in store.all(kind):
            r = _name(x.get("region"))
            if r and r.lower() not in [s.lower() for s in seen]:
                seen.append(r)
    return seen or ["Singapore"]


def _places(store: Store, regions: list[str]):
    """In welcher Region eine activity passiert ist: die im Text genannte, sonst die, an der zuletzt gearbeitet wurde (activities haben keine Region)."""
    work = sorted((x["at"], _name(x["region"])) for kind in ("needs", "missions") for x in store.all(kind) if x.get("region"))

    def place(activity: dict) -> str:
        latest = next((region for at, region in reversed(work) if at <= activity["at"]), regions[0]).lower()
        named = [x.lower() for x in regions if x.lower() in activity["text"].lower()]
        return latest if latest in named or not named else named[0]

    return place


def _asked_in(store: Store, decision: dict, regions: list[str]) -> str:
    """Region, um die es in einer Frage geht."""
    person = store.get("candidates", decision.get("candidate_id") or "") or {}
    need = store.get("needs", decision.get("need_id") or person.get("need_id") or "") or {}
    return _name(need.get("region") or regions[0]).lower()


def _charter(key: str) -> str:
    hirn = _mod("suche_hirn")
    if hirn and key in getattr(hirn, "AGENTS", {}):
        try:
            text = hirn.charter(key).split("\n\n")
            return "\n\n".join(text[:4])
        except Exception:  # noqa: BLE001
            pass
    return AGENTS[key]["charter"]


def state(store: Store, region: str = "") -> dict:
    """Wer sitzt wo und tut gerade was: alles, was das Büro zum Zeichnen braucht."""
    regions = _regions(store)
    region = _name(region) or regions[0]
    r = region.lower()
    missions = [m for m in store.all("missions") if _name(m.get("region")).lower() == r]
    place = _places(store, regions)
    acts = [a for a in store.all("activities") if place(a) == r]
    msgs = [m for m in store.all("messages") if _name(m.get("region") or regions[0]).lower() == r]
    since = _midnight()
    open_dec = [d for d in store.all("decisions") if d.get("chosen") is None and _asked_in(store, d, regions) == r]
    out = []
    for key, meta in AGENTS.items():
        mine_acts = [a for a in acts if who(a) == key]
        mine_mis = [m for m in missions if m["agent"] == key]
        mine_msgs = [m for m in msgs if m["agent"] == key and m["author"] == "agent"]
        current = next((m for m in reversed(mine_mis) if m["status"] in ("running", "queued")), None)
        last_act = mine_acts[-1] if mine_acts else None
        last_msg = mine_msgs[-1] if mine_msgs else None
        last = max([x for x in (last_act, last_msg) if x], key=lambda x: x["at"], default=None)
        out.append(dict(
            key=key, **{k: v for k, v in meta.items() if k != "charter"}, charter=_charter(key),
            current=current,
            results=[dict(text=m["result"] or m["goal"], status=m["status"], at=m["at"], cost_eur=m.get("cost_eur", 0)) for m in mine_mis if m["status"] in ("done", "failed")][-4:][::-1]
            or [dict(text=a["text"], status="done", at=a["at"], cost_eur=a.get("cost_eur", 0)) for a in mine_acts[-4:][::-1]],
            last=dict(text=last.get("text", ""), at=last["at"]) if last else None,
            cost_today=round(sum(a.get("cost_eur", 0) or 0 for a in mine_acts if a["at"] >= since), 3),
            actions_today=sum(1 for a in mine_acts if a["at"] >= since),
            waiting=[dict(id=d["id"], question=d["question"], kind=d["kind"], options=[o["label"] for o in d["options"]]) for d in open_dec if waiter(d) == key],
        ))
    handover = next((dict(agent=m["agent"], goal=m["goal"], at=m["at"], id=m["id"]) for m in reversed(missions) if m["agent"] in WORKERS), None)
    return dict(region=region, regions=regions, now=time.time(), agents=out, handover=handover, recent=acts[-80:])


# ---------- Direktnachrichten ----------


def _plan_rule(agent: str, text: str, region: str) -> tuple[str, str]:
    goal = {
        "scout": f"Fresh signals for {region}",
        "sourcer": f"Find more people in {region}",
        "pruefer": f"Check and enrich new finds in {region}",
        "kanal": f"Plan channels and ads for {region}",
    }[agent]
    if german(text):
        reply = {
            "scout": f"Alles klar. Ich hole neue Markt- und Job-Signale für {region} und behalte deinen Hinweis im Kopf: \"{text}\".",
            "sourcer": f"Mach ich. Ich suche in {region} nochmal mit deinem Hinweis: \"{text}\". Ich melde mich mit neuen Leuten.",
            "pruefer": f"Mach ich. Ich gehe die offenen Funde in {region} damit durch und sage dir, wer passt.",
            "kanal": f"Okay. Ich überarbeite den Kanalplan für {region} mit deinem Hinweis und rechne die Kosten durch.",
        }[agent]
        return goal, reply
    reply = {
        "scout": f"Got it. I'll pull new market and job signals for {region} and keep your note in mind: \"{text}\".",
        "sourcer": f"On it. I'll search {region} again with your note: \"{text}\". I'll report back with new people.",
        "pruefer": f"Will do. I'll go through the open finds in {region} with that in mind and tell you who fits.",
        "kanal": f"Okay. I'll rework the channel plan for {region} with your note and price it out.",
    }[agent]
    return goal, reply


async def _plan(store: Store, agent: str, text: str, region: str, role: str) -> tuple[str, str, float]:
    """Kurze Bestätigung mit Plan (Grok, sonst Regel) und Missionsziel."""
    goal, reply = _plan_rule(agent, text, region)
    brain = _mod("suche_brain")
    if brain is None:
        return goal, reply, 0.0
    meta = AGENTS[agent]
    system = (f"You are {meta['name']}, the {meta['title']} agent in an HR recruiting team. {_charter(agent)[:1200]}\n"
              "Your human colleague sent you a direct message. Reply in the same language as their message (German gets German, English gets English), casual, max 2 short sentences: confirm and say concretely what you'll do now. "
              'Return JSON {"reply": str, "goal": str (mission goal, max 10 words)}.')
    data, cost = await brain.grok_json(store, system, f"Region: {region}. Role: {role}. Message: {text}")
    if data and data.get("reply"):
        return (data.get("goal") or goal)[:120], data["reply"][:400], cost
    return goal, reply, cost


async def _directive(store: Store, text: str, region: str, role: str) -> bool:
    management = _mod("management")
    if management is None:
        return False
    try:
        management.Own(store).save("directives", management.Directive(text=text, region=region, role=role).model_dump())
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[suche_buero] directive: {e!r}")
        return False


async def dm(store: Store, agent: str, text: str, region: str = "") -> dict:
    """Anweisung an einen Suche-Agent: Nachricht, directive, Bestätigung, Mission im Hintergrund."""
    if agent not in WORKERS:
        raise ValueError(f"{agent} takes no direct messages")
    region = region or _regions(store)[0]
    hirn = _mod("suche_hirn")
    role = hirn.default_role(store, region) if hirn else ""
    await store.add("messages", dict(agent=agent, author="human", text=text, region=region))
    await _directive(store, text, region, role)
    goal, reply, cost = await _plan(store, agent, text, region, role)
    mission = None
    if hirn is not None:
        mission = await store.add("missions", dict(agent=agent, region=region, role=role, goal=goal, instructions=text, status="queued",
                                                   budget_eur=getattr(hirn, "MISSION_BUDGET", {}).get(agent, 0.3), why="Direct message from you"))
    note = "" if mission else " (No mission engine here, I logged it as a directive for the next round.)"
    msg = await store.add("messages", dict(agent=agent, author="agent", text=reply + note, region=region, mission_id=mission["id"] if mission else None))
    await store.add("activities", dict(agent="suche", text=f"{agent} got a direct message: {text[:140]}", cost_eur=round(cost, 4)))
    if mission is not None:
        task = asyncio.create_task(_run(store, mission))
        store.running.add(task)
        task.add_done_callback(store.running.discard)
    return msg


async def _run(store: Store, mission: dict) -> None:
    await asyncio.sleep(1.5)  # erst die Übergabe zeigen
    hirn = _mod("suche_hirn")
    try:
        await hirn.execute(store, mission)
    except Exception as e:  # noqa: BLE001
        await store.update("missions", mission["id"], dict(status="failed", result=f"{type(e).__name__}: {str(e)[:160]}"))


async def _report(store: Store, mission: dict) -> None:
    """Fertige Mission als DM vom Agent."""
    if mission["agent"] not in WORKERS or mission["status"] not in ("done", "failed"):
        return
    if any(m.get("mission_id") == mission["id"] and m.get("kind") == "result" for m in store.all("messages")):
        return
    cost = mission.get("cost_eur") or 0
    asked = next((m["text"] for m in reversed(store.all("messages")) if m.get("agent") == mission["agent"] and m.get("author") == "human"), "")
    de = german(asked)
    if de:
        text = (f"Erledigt: {mission['goal']}. {mission['result']}" if mission["status"] == "done" else f"Ich hänge bei \"{mission['goal']}\": {mission['result']}")
    else:
        text = (f"Done: {mission['goal']}. {mission['result']}" if mission["status"] == "done" else f"I got stuck on \"{mission['goal']}\": {mission['result']}")
    if cost:
        text += f" Kosten: {cost:.2f} EUR." if de else f" Cost: {cost:.2f} EUR."
    await store.add("messages", dict(agent=mission["agent"], author="agent", text=text, region=mission["region"], mission_id=mission["id"], kind="result"))


# ---------- Router ----------


class DmBody(BaseModel):
    agent: str
    text: str
    region: str = ""


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/buero/state", operation_id="suche_buero_state",
             description="The HR office: every agent with desk status, current mission, last results, cost today and decisions they wait on.")
    async def get_state(region: str = "") -> dict:
        return state(store, region)

    @api.post("/buero/dm", operation_id="suche_buero_dm",
              description="Direct message to a sourcing agent (scout, sourcer, pruefer, kanal). Logs a directive, starts a mission, the agent confirms with a plan.")
    async def post_dm(body: DmBody) -> dict:
        if not body.text.strip():
            raise HTTPException(400, "empty message")
        try:
            return await dm(store, body.agent, body.text.strip(), body.region)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        if kind == "missions":
            await _report(store, item)

    return on_change
