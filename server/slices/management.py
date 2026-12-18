"""Management: operators steer, the board watches the kiosk and talks to the Chief Agent.

Own data (only here): instructions to the agents (`directives`) and budget limits per region (`limits`).
Reads all shared objects and sums them up by country, region and platform (`/overview`).
The Chief Agent (`/chat`) answers with Grok (xAI), without a key with a summary of the data.
"""

import asyncio
import json
import random
import os
import time
import uuid
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from server import numbers
from server.models import KINDS
from server.store import Store
from server.slices import chief_history
from server.slices.sprache import RULE, german
from server.slices.management_health import health
from server.slices.management_orders import snapshot as orders_snapshot

NAME = "management"

# Ort -> (Land, Bundesland). Was hier fehlt, zählt als eigene Region im Land "Andere".
PLACES: dict[str, tuple[str, str]] = {
    **{p: ("Singapore", "Singapore") for p in ["singapore", "singapur"]},
    **{p: ("Austria", "Styria") for p in ["gleisdorf", "weiz", "leibnitz", "leoben", "kapfenberg", "hartberg", "feldbach", "steiermark"]},
    **{p: ("Austria", "Vienna") for p in ["wien", "vienna"]},
    **{p: ("Austria", "Lower Austria") for p in ["st. pölten", "sankt pölten", "wiener neustadt", "baden", "krems", "niederösterreich"]},
    **{p: ("Austria", "Upper Austria") for p in ["linz", "wels", "steyr", "oberösterreich"]},
    **{p: ("Austria", "Salzburg") for p in ["salzburg", "hallein"]},
    **{p: ("Austria", "Tyrol") for p in ["innsbruck", "kufstein", "tirol"]},
    **{p: ("Austria", "Vorarlberg") for p in ["bregenz", "dornbirn", "feldkirch", "vorarlberg"]},
    **{p: ("Austria", "Carinthia") for p in ["klagenfurt", "villach", "kärnten"]},
    **{p: ("Austria", "Burgenland") for p in ["eisenstadt", "oberwart", "burgenland"]},
    **{p: ("Germany", "Bavaria") for p in ["münchen", "munich", "nürnberg", "augsburg", "regensburg", "bayern"]},
    **{p: ("Germany", "Berlin") for p in ["berlin"]},
    **{p: ("Germany", "Baden-Württemberg") for p in ["stuttgart", "karlsruhe", "freiburg", "baden-württemberg"]},
    **{p: ("Switzerland", "Zürich") for p in ["zürich", "zurich", "winterthur"]},
    **{p: ("Switzerland", "Bern") for p in ["bern"]},
    "amsterdam": ("Netherlands", "Amsterdam"), "milan": ("Italy", "Milan"), "paris": ("France", "Paris"), "london": ("United Kingdom", "London"), "new york": ("United States", "New York"),
}


def place(region: str) -> tuple[str, str]:
    key = region.strip().lower()
    return PLACES.get(key) or next((v for k, v in PLACES.items() if k in key), ("Other", region.strip() or "No region"))


class Directive(BaseModel):
    """An instruction from the operators that all agents follow."""

    text: str
    region: str = ""
    role: str = ""
    active: bool = True


class Limit(BaseModel):
    """Standing budget: what an agent may spend in a region per month without approval.

    Stored as the shared object `budgets`.
    """

    region: str
    monthly_eur: int
    month: str = Field(default_factory=lambda: time.strftime("%Y-%m"))
    note: str = ""


class Message(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class Chat(BaseModel):
    """`audience`: operator (steers, may add instructions and plans) or board (briefing only)."""

    audience: Literal["operator", "board"] = "board"
    messages: list[Message]


def env(key: str) -> str:
    if key in os.environ:
        return os.environ[key]
    for line in (Path(__file__).resolve().parents[2] / ".env").read_text().splitlines() if (Path(__file__).resolve().parents[2] / ".env").exists() else []:
        k, _, v = line.partition("=")
        if k.strip() == key:
            return v.strip().strip('"').strip("'")
    return ""


class Own:
    """Management's own tables, in the same database."""

    def __init__(self, store: Store):
        self.store = store
        store.db.execute("create table if not exists management (kind text, id text primary key, at real, body text)")

    def all(self, kind: str) -> list[dict]:
        rows = self.store.db.execute("select id, at, body from management where kind = ? order by at", (kind,))
        return [{"id": i, "at": at, **json.loads(b)} for i, at, b in rows]

    def save(self, kind: str, body: dict, id: str | None = None) -> dict:
        old = next((x for x in self.all(kind) if x["id"] == id), None) if id else None
        item = {"id": id or uuid.uuid4().hex[:8], "at": old["at"] if old else time.time(), **(old or {}), **body}
        data = {k: v for k, v in item.items() if k not in ("id", "at")}
        self.store.db.execute("insert or replace into management values (?, ?, ?, ?)", (kind, item["id"], item["at"], json.dumps(data)))
        self.store.db.commit()
        for queue in self.store.streams:
            queue.put_nowait("management")
        return item

    def drop(self, kind: str, id: str) -> None:
        self.store.db.execute("delete from management where kind = ? and id = ?", (kind, id))
        self.store.db.commit()
        for queue in self.store.streams:
            queue.put_nowait("management")


def budgets(store: Store, own: Own) -> list[dict]:
    return store.all("budgets") if "budgets" in KINDS else own.all("limits")


def overview(store: Store, own: Own) -> dict:
    """Alles, was die Agents tun, nach Land, Region und Plattform."""
    needs, decisions, people = store.all("needs"), store.all("decisions"), store.all("candidates")
    interviews, acts, comps, plans = store.all("interviews"), store.all("activities"), store.all("competitors"), store.all("plans")
    limits = {place(x["region"])[1]: x["monthly_eur"] for x in budgets(store, own)}
    counted = numbers.by_place(store, lambda r: place(r)[1])

    regions: dict[str, dict] = {}

    def reg(raw: str) -> dict:
        country, name = place(raw)
        return regions.setdefault(name, dict(
            region=name, country=country, places=[], roles=[], **counted.get(name, dict.fromkeys(numbers.KEYS, 0)),
            limit_eur=limits.get(name), competitors=0, plans=0, start="",
        ))

    for n in needs:
        r = reg(n["region"])
        r["roles"] = sorted({*r["roles"], n["role"]})
        r["start"] = min(filter(None, [r["start"], n["start"]]), default="")
        if n["region"] not in r["places"]:
            r["places"].append(n["region"])
    by_id = {n["id"]: n for n in needs}
    for p in people:
        reg(numbers.region_of(p, by_id))
    for c in comps:
        reg(c["region"])["competitors"] += 1
    for p in plans:
        if p["region"]:
            reg(p["region"])["plans"] += 1
    for name, cap in limits.items():
        if name not in regions:
            reg(name)["limit_eur"] = cap

    for r in regions.values():
        missing = r["missing"]
        # Fortschritt: eingestellt zählt voll, gesprochen halb, eingeladen ein Viertel.
        # Wer eingestellt ist, steckt schon in available, deshalb gehört er zurück in die Lücke vom Anfang.
        r["progress"] = round(min(1, (r["hired"] + 0.5 * r["interviewed"] + 0.25 * r["invited"]) / (missing + r["hired"])), 2) if missing else (1 if r["required"] else 0)

    platforms: dict[str, dict] = {}
    for p in people:
        x = platforms.setdefault(p["source"].removesuffix(" (invented)") or "Unknown", dict(platform=p["source"].removesuffix(" (invented)") or "Unknown", found=0, hired=0, interviewed=0))
        x["found"] += 1
        x["hired"] += p["stage"] == "hired"
        x["interviewed"] += p["stage"] in ("interviewed", "hired")

    countries: dict[str, dict] = {}
    for r in regions.values():
        c = countries.setdefault(r["country"], dict(country=r["country"], regions=0, required=0, missing=0, hired=0, approved_eur=0))
        c["regions"] += 1
        for k in ("required", "missing", "hired", "approved_eur"):
            c[k] += r[k]

    places, total = funnel(store, own)
    total_of = numbers.total(counted)
    by_agent: dict[str, float] = {}
    for a in acts:
        by_agent[a["agent"]] = round(by_agent.get(a["agent"], 0) + a["cost_eur"], 2)
    scores = [i["score"] for i in interviews if i["score"] is not None]
    return dict(
        regions=sorted(regions.values(), key=lambda r: (r["country"], -r["required"])),
        countries=sorted(countries.values(), key=lambda c: -c["required"]),
        platforms=sorted(platforms.values(), key=lambda x: -x["found"]),
        spent_eur=numbers.spent(store),
        waiting=numbers.waiting(store),
        spent_by_agent=by_agent,
        approved_eur=total_of["approved_eur"],
        limit_eur=sum(own_limit for own_limit in limits.values()),
        open_decisions=[dict(id=d["id"], kind=d["kind"], question=d["question"], reason=d["reason"], options=d["options"]) for d in sorted(decisions, key=lambda d: d["asked_by"].endswith("(demo)")) if d["chosen"] is None],
        people=dict(
            required=total_of["required"], missing=total_of["missing"], needed=total_of["needed"],
            found=total_of["candidates"], invited=total_of["invited"], interviewed=total_of["interviewed"], hired=total_of["hired"], rejected=total_of["rejected"],
        ),
        avg_score=round(sum(scores) / len(scores), 1) if scores else None,
        plans=[dict(text=p["text"], region=p["region"], start=p["start"]) for p in plans],
        directives=[d for d in own.all("directives") if d.get("active", True)],
        latest=[dict(agent=a["agent"], text=a["text"], cost_eur=a["cost_eur"], at=a["at"]) for a in acts[-8:]][::-1],
        places=places,
        funnel=total,
        experiments=sorted(own.all("experiments"), key=lambda e: -e["at"])[:12],
        learned=list({x["rule"]: dict(id=x["id"], rule=x["rule"], evidence=x["evidence"]) for x in reversed(store.all("lessons"))}.values())[:5],
        chief=health(store),
    )


SYSTEM = """You are the Chief Agent of Findr. Under you work agents that analyse and forecast jobs (forecast), find people for the field force (sourcing, with automatic A/B tests of outreach texts) and run video interviews (interview). A human decides on money and hiring.
Reply in the same language as the user's last message (German gets German, English gets English), in short, plain sentences without jargon, without bullet-point walls and without emojis. Name concrete numbers, places and amounts from the data. Never invent anything; if something is missing, say so.
{audience}
Current state (JSON):
{data}"""

BOARD = """You are talking to the board, like in a board meeting. Answer in at most 5 sentences, most important first: where we stand, what it costs, where we are stuck, what needs a decision. Your answer is also read aloud."""
OPERATOR = """You are talking to an operator who steers the agents. They can give you directives ("only search within 30 km", "no temp agencies") and log new plans. Use the tools add_directive and add_plan for that, then say briefly what you logged. Keep it short."""

TOOLS = [
    {"type": "function", "function": {"name": "add_directive", "description": "Log a directive that all agents must follow.", "parameters": {"type": "object", "properties": {"text": {"type": "string"}, "region": {"type": "string"}, "role": {"type": "string"}}, "required": ["text"]}}},
    {"type": "function", "function": {"name": "add_plan", "description": "Log a future plan (new market, new project). The forecast agent turns it into staffing needs.", "parameters": {"type": "object", "properties": {"text": {"type": "string"}, "region": {"type": "string"}, "start": {"type": "string", "description": "Date YYYY-MM-DD"}}, "required": ["text"]}}},
]

NAMES = {"auswertung": "Forecast", "suche": "Sourcing", "gespraech": "Interview", "management": "Chief Agent"}


def euro(n: float) -> str:
    return f"€{n:,.0f}" if n >= 100 or float(n).is_integer() else f"€{n:,.2f}"


def fallback(data: dict, question: str) -> str:
    """A briefing without a language model, so the demo speaks even without a key or network. German question, German answer."""
    if german(question):
        return fallback_de(data, question)
    p, q = data["people"], question.lower()
    top = max(data["regions"], key=lambda r: r["missing"], default=None)
    open_d = data["open_decisions"]
    lab = [e for e in data.get("experiments", []) if e.get("winner") is not None]
    if any(w in q for w in ("money", "cost", "budget", "spend", "euro", "€")):
        agents = ", ".join(f"{NAMES.get(k, k)} {euro(v)}" for k, v in data["spent_by_agent"].items() if v) or "nothing yet"
        return f"We have approved {euro(data['approved_eur'])}, and the agents have spent {euro(data['spent_eur'])} so far: {agents}."
    if any(w in q for w in ("decide", "decision", "approve", "waiting", "open")):
        if not open_d:
            return "Nothing is waiting for your decision right now."
        d = open_d[0]
        opts = " or ".join(f"{o['label']} for {euro(o['cost_eur'])} in {o['weeks']} weeks" for o in d["options"])
        return f"{len(open_d)} decision is waiting for you. The most important one: {d['question']} {d['reason']} The options are {opts}."
    if any(w in q for w in ("text", "test", "message", "outreach", "a/b", "variant")):
        if not data.get("experiments"):
            return "No outreach tests are running yet."
        e = max(data["experiments"], key=lambda x: sum(v["sent"] for v in x["variants"]))
        rates = ", ".join(f"{v['label']} {v['replies']} of {v['sent']}" for v in e["variants"])
        won = f" The winner so far is {e['variants'][e['winner']]['label']}." if e.get("winner") is not None else " No winner yet, the test is still running."
        return f"In {e['place']} we are testing outreach texts: {rates}.{won} {len(lab)} tests have been decided by the agents themselves."
    if any(w in q for w in ("risk", "problem", "stuck", "worry")):
        if not top:
            return "I see no risks right now, but there is no demand yet either."
        return f"The biggest gap is in {top['region']}: {top['missing']} people missing for {', '.join(top['roles'])}, starting {top['start'] or 'open'}. {top['competitors']} other companies are hiring the same people there."
    f = data.get("funnel", {})
    lines = [f"We need {p['required']} people in total, {p['missing']} are still missing."]
    if f.get("found"):
        lines.append(f"The agents have found {f['found']} potential profiles. {f['contacted']} were contacted and {f['replied']} replied; {f['drafts']} message drafts wait for a person to send them." + (f" {f['simulated']} more replies are simulated." if f["simulated"] else ""))
    else:
        lines.append(f"The agents have found {p['found']} people, held {p['interviewed']} interviews and hired {p['hired']}.")
    if top:
        lines.append(f"The most urgent region is {top['region']} with {top['missing']} open positions.")
    lines.append(f"We have spent {euro(data['spent_eur'])} of {euro(data['approved_eur'])} approved.")
    if open_d:
        lines.append(f"{len(open_d)} decision is waiting for you: {open_d[0]['question']}")
    return " ".join(lines)


def fallback_de(data: dict, question: str) -> str:
    p, q = data["people"], question.lower()
    top = max(data["regions"], key=lambda r: r["missing"], default=None)
    open_d = data["open_decisions"]
    if any(w in q for w in ("geld", "kost", "budget", "ausgeb", "euro", "€")):
        agents = ", ".join(f"{NAMES.get(k, k)} {euro(v)}" for k, v in data["spent_by_agent"].items() if v) or "noch nichts"
        return f"Freigegeben sind {euro(data['approved_eur'])}, ausgegeben haben die Agents bisher {euro(data['spent_eur'])}: {agents}."
    if any(w in q for w in ("entscheid", "freigeb", "warte", "offen")):
        if not open_d:
            return "Gerade wartet keine Entscheidung auf dich."
        d = open_d[0]
        opts = " oder ".join(f"{o['label']} für {euro(o['cost_eur'])} in {o['weeks']} Wochen" for o in d["options"])
        return f"{len(open_d)} Entscheidung(en) warten auf dich. Die wichtigste: {d['question']} {d['reason']} Zur Wahl: {opts}."
    if any(w in q for w in ("risiko", "problem", "hängt", "hakt", "sorge")):
        if not top:
            return "Ich sehe gerade keine Risiken, aber auch noch keinen Bedarf."
        return f"Die größte Lücke ist {top['region']}: {top['missing']} Leute fehlen für {', '.join(top['roles'])}, Start {top['start'] or 'offen'}. {top['competitors']} andere Firmen suchen dort dieselben Leute."
    f = data.get("funnel", {})
    lines = [f"Wir brauchen insgesamt {p['required']} Leute, {p['missing']} fehlen noch."]
    if f.get("found"):
        lines.append(f"Die Agents haben {f['found']} mögliche Profile gefunden, {f['contacted']} angeschrieben, {f['replied']} haben geantwortet.")
    else:
        lines.append(f"Die Agents haben {p['found']} Leute gefunden, {p['interviewed']} Gespräche geführt und {p['hired']} eingestellt.")
    if top:
        lines.append(f"Am dringendsten ist {top['region']} mit {top['missing']} offenen Stellen.")
    lines.append(f"Ausgegeben sind {euro(data['spent_eur'])} von {euro(data['approved_eur'])} freigegeben.")
    if open_d:
        lines.append(f"{len(open_d)} Entscheidung(en) warten auf dich: {open_d[0]['question']}")
    return " ".join(lines)


async def ask_grok(store: Store, own: Own, chat: Chat, data: dict) -> tuple[str, list[str]]:
    key = env("XAI_API_KEY")
    question = chat.messages[-1].content if chat.messages else ""
    if not key:
        return fallback(data, question), []
    system = SYSTEM.format(audience=BOARD if chat.audience == "board" else OPERATOR, data=json.dumps(data, ensure_ascii=False))
    messages: list[dict] = [{"role": "system", "content": system}, *[m.model_dump() for m in chat.messages[-12:]]]
    done: list[str] = []
    try:
        async with httpx.AsyncClient(timeout=30) as http:
            for _ in range(3):
                body = {"model": env("XAI_MODEL") or "grok-4.7", "messages": messages}
                if chat.audience == "operator":
                    body["tools"] = TOOLS
                r = await http.post("https://api.x.ai/v1/chat/completions", headers={"authorization": f"Bearer {key}"}, json=body)
                r.raise_for_status()
                msg = r.json()["choices"][0]["message"]
                calls = msg.get("tool_calls") or []
                if not calls:
                    return msg.get("content") or "", done
                messages.append(msg)
                for call in calls:
                    args = json.loads(call["function"]["arguments"] or "{}")
                    if call["function"]["name"] == "add_directive":
                        own.save("directives", Directive(**args).model_dump())
                        done.append(f"Directive: {args.get('text')}")
                    elif call["function"]["name"] == "add_plan":
                        await store.add("plans", dict(text=args.get("text", ""), region=args.get("region", ""), start=args.get("start", "")))
                        done.append(f"Plan: {args.get('text')}")
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": "logged"})
    except Exception as e:  # Netz, Schlüssel, Modell: die Demo spricht trotzdem
        return fallback(data, question) + (f" (Grok ist gerade nicht erreichbar: {type(e).__name__})" if german(question) else f" (Grok is unreachable right now: {type(e).__name__})"), done
    return fallback(data, question), done


# ── Team chat ──
# Management and operators talk to the agents in channels: one general channel, one per region, and topic
# conversations anyone can open. In a region the Search Lead answers, in general the Chief Agent; @name
# addresses one agent directly. Local agents speak with the charters of the Suche team (suche_hirn).

CREW = {
    "chief": ("Chief Agent", "Leads all agents, knows money, progress and decisions."),
    "chef": ("Search Lead", "Runs the local search team of the region and plans its missions."),
    "scout": ("Scout", "Watches market signals, demand and competition."),
    "sourcer": ("Sourcer", "Finds people and writes to them."),
    "pruefer": ("Checker", "Scores and checks candidates."),
    "kanal": ("Channel planner", "Picks channels and job ads, watches what competitors pay."),
    "auswertung": ("Forecast", "Forecasts jobs and how many people are missing."),
    "gespraech": ("Interviewer", "Runs the video interviews."),
}
ALIASES = {"chief": "chief", "lead": "chef", "searchlead": "chef", "chef": "chef", "scout": "scout", "sourcer": "sourcer",
           "checker": "pruefer", "pruefer": "pruefer", "channels": "kanal", "channel": "kanal", "kanal": "kanal",
           "forecast": "auswertung", "interviewer": "gespraech", "interview": "gespraech"}
COMMAND = ("only ", "don't", "do not", "never", "stop ", "focus", "prioriti", "please ", "make sure", "always ", "pause", "start ", "skip ")


class Channel(BaseModel):
    """A team chat conversation: general, one per region, or a topic someone opened."""

    name: str = ""
    region: str = ""
    topic: str = ""
    created_by: str = ""


class Post(BaseModel):
    """A chat message. `who` is human or agent; humans say whether they post as management or operator."""

    channel_id: str
    text: str
    author: str = "Someone"
    who: Literal["human", "agent"] = "human"
    role: Literal["management", "operator", "agent"] = "operator"
    agent: str = ""


def channels(own: Own, store: Store) -> list[dict]:
    have = own.all("channels")
    names = {c["name"] for c in have}
    wanted = [("general", "")] + [(r["region"].lower().replace(" ", "-"), r["region"]) for r in overview_regions(store, own)]
    for name, region in wanted:
        if name not in names:
            have.append(own.save("channels", Channel(name=name, region=region, created_by="system").model_dump()))
            names.add(name)
    return have


def overview_regions(store: Store, own: Own) -> list[dict]:
    try:
        return overview(store, own)["regions"]
    except Exception:  # noqa: BLE001
        return []


def addressed(text: str, channel: dict) -> list[str]:
    tags = [ALIASES[t.lower()] for t in __import__("re").findall(r"@([A-Za-zäöü]+)", text) if t.lower() in ALIASES]
    return list(dict.fromkeys(tags)) or (["chef"] if channel.get("region") else ["chief"])


def persona(store: Store, agent: str, region: str) -> str:
    name, job = CREW.get(agent, (agent, ""))
    base = f"You are {name} in the Findr team chat. {job}"
    if agent in ("chef", "scout", "sourcer", "pruefer", "kanal"):
        try:
            from server.slices import suche_hirn
            base += "\n\nYour charter and current state (may be in German; reply in the language of the person who wrote):\n" + suche_hirn.system_prompt(agent, store, region or "Singapore")
        except Exception as e:  # noqa: BLE001
            print(f"[management] persona {agent}: {e!r}")
    return base


def local_fallback(data: dict, agent: str, region: str, text: str) -> str:
    name = CREW.get(agent, (agent, ""))[0]
    if agent == "chief":
        return fallback(data, text)
    if german(text):
        near = [p for p in data["places"] if not region or place(p["place"])[1] == region] or data["places"]
        f = {k: sum(p[k] for p in near) for k in ("found", "contacted", "replied")}
        return (f"{name} hier. In {region or 'allen Regionen'} haben wir {f['found']} Profile, {f['contacted']} angeschrieben und {f['replied']} Antworten bisher."
                if near else f"{name} hier. Für {region or 'diesen Kanal'} gibt es noch nichts zu melden.")
    near = [p for p in data["places"] if not region or place(p["place"])[1] == region] or data["places"]
    tests = [e for e in data["experiments"] if not region or place(e["place"])[1] == region]
    bits = []
    if near:
        f = {k: sum(p[k] for p in near) for k in ("found", "contacted", "replied")}
        top = max(near, key=lambda p: p["found"])
        bits.append(f"In {region or 'all regions'} we have {f['found']} profiles, {f['contacted']} contacted and {f['replied']} replies so far; {top['place']} is the busiest place.")
    if tests and agent in ("chef", "sourcer"):
        t = tests[0]
        lead = max(t["variants"], key=lambda v: v["replies"] / max(1, v["sent"]))
        bits.append(f"The outreach text leading in {t['place']} is \"{lead['label']}\".")
    if agent == "kanal":
        bits.append("I am comparing job boards against direct outreach; paid ads still need an approval from you.")
    if agent == "scout":
        bits.append("Demand signals are steady; I will flag it here if a competitor starts hiring nearby.")
    return " ".join(bits) or f"{name} here. Nothing to report for {region or 'this channel'} yet."


async def reply(store: Store, own: Own, channel: dict, post: dict) -> None:
    region = channel.get("region", "")
    data = overview(store, own)
    history = [m for m in own.all("messages") if m["channel_id"] == channel["id"]][-12:]
    for agent in addressed(post["text"], channel)[:3]:
        name = CREW.get(agent, (agent, ""))[0]
        logged = ""
        if post["role"] == "operator" or post["role"] == "management":
            low = post["text"].lower()
            if any(w in low for w in COMMAND):
                import re
                parts = [x.strip(" ,") for x in re.split(r"(?<=[.!?])\s+|,\s+(?=@)|\s*,\s*@", re.sub(r"@[A-Za-zäöü]+\s*", "@", post["text"]))]
                orders = [x.replace("@", "").strip() for x in parts if any(w in x.lower() for w in COMMAND) and not x.rstrip().endswith("?")]
                clean = (" ".join(orders) or re.sub(r"@[A-Za-zäöü]+\s*", "", post["text"])).strip().rstrip(",")
                own.save("directives", Directive(text=clean, region=region).model_dump())
                logged = (f"Als Vorgabe{' für ' + region if region else ''} eingetragen: \"{clean}\". " if german(post["text"])
                          else f"Logged as a directive{' for ' + region if region else ''}: \"{clean}\". ")
        text = ""
        key = env("XAI_API_KEY")
        if key:
            system = persona(store, agent, region) + "\n\n" + SYSTEM.format(audience=(
                f"You are in the team chat channel #{channel['name']}{' for the region ' + region if region else ''}. "
                f"{post['author']} ({post['role']}) wrote to you. Answer in 1-3 short sentences, as {name}. " + RULE + " "
                "If they gave you an instruction, confirm what you will do differently."), data=json.dumps(data, ensure_ascii=False)[:12000])
            msgs = [{"role": "system", "content": system}] + [
                {"role": "assistant" if m["who"] == "agent" else "user", "content": f"{m['author']}: {m['text']}"} for m in history]
            try:
                async with httpx.AsyncClient(timeout=25) as http:
                    r = await http.post("https://api.x.ai/v1/chat/completions", headers={"authorization": f"Bearer {key}"},
                                        json={"model": env("XAI_MODEL") or "grok-4.7", "messages": msgs})
                    r.raise_for_status()
                    text = r.json()["choices"][0]["message"]["content"] or ""
            except Exception as e:  # noqa: BLE001
                print(f"[management] chat reply: {e!r}")
        if not text:
            await asyncio.sleep(random.uniform(0.6, 1.4))
            text = local_fallback(data, agent, region, post["text"])
        own.save("messages", Post(channel_id=channel["id"], text=logged + text, author=name, who="agent", role="agent", agent=agent).model_dump())


def router(store: Store) -> APIRouter:
    """Eigene Endpunkte, unter /api/management."""
    api, own = APIRouter(), Own(store)

    @api.get("/overview", operation_id="management_overview", description="Progress, money and decisions by country, region and platform.")
    async def get_overview() -> dict:
        data = overview(store, own)  # the agents read `overview` itself, so they never take an example for real work
        return {**data, "experiments": data["experiments"] + own.all("example_tests"), "learned": data["learned"] + own.all("example_lessons")}

    @api.get("/chief/health", operation_id="chief_agent_health", description="How stressed the Chief Agent is: decisions waiting for the human, which are urgent before a plan starts, and how much feedback is missing until agents may decide alone.")
    async def chief_health() -> dict:
        return health(store)

    @api.get("/orders", operation_id="customer_orders_demo", description="Demo: live customer orders of a food-delivery platform per region (waits, satisfaction), the recruiting response and the expected rise in orders.")
    async def customer_orders() -> dict:
        return orders_snapshot(store)

    @api.get("/directives", operation_id="list_directives", description=Directive.__doc__)
    async def directives() -> list[dict]:
        return own.all("directives")

    @api.post("/directives", operation_id="add_directive", description=Directive.__doc__)
    async def add_directive(body: Directive) -> dict:
        return own.save("directives", body.model_dump())

    @api.patch("/directives/{id}", operation_id="update_directive", description="Change or pause an instruction (active=false).")
    async def update_directive(id: str, changes: dict) -> dict:
        if not any(d["id"] == id for d in own.all("directives")):
            raise HTTPException(404, f"directives/{id} gibt es nicht")
        return own.save("directives", changes, id)

    @api.delete("/directives/{id}", operation_id="delete_directive")
    async def delete_directive(id: str) -> dict:
        own.drop("directives", id)
        return {"id": id}

    @api.get("/limits", operation_id="list_limits", description=Limit.__doc__)
    async def limits() -> list[dict]:
        return budgets(store, own)

    @api.put("/limits", operation_id="set_monthly_budget", description=Limit.__doc__)
    async def set_limit(body: Limit) -> dict:
        old = next((x for x in budgets(store, own) if x["region"].lower() == body.region.lower()), None)
        if "budgets" in KINDS:
            return await (store.update("budgets", old["id"], body.model_dump()) if old else store.add("budgets", body.model_dump()))
        return own.save("limits", body.model_dump(), old["id"] if old else None)

    @api.post("/chat", operation_id="ask_chief_agent", description="Talk to the Chief Agent. " + (Chat.__doc__ or ""))
    async def chat(body: Chat) -> dict:
        data = overview(store, own)
        if body.messages and body.messages[-1].role == "user":  # keep the turn across page loads
            await chief_history.record(store, body.audience, "user", body.messages[-1].content)
        reply, done = await ask_grok(store, own, body, data)
        await chief_history.record(store, body.audience, "assistant", reply, done)
        await store.add("activities", dict(agent="management", text=f"Briefed: {body.messages[-1].content[:60] if body.messages else 'status'}", cost_eur=0.01 if env("XAI_API_KEY") else 0))
        return {"reply": reply, "done": done}

    @api.post("/demo", operation_id="play_demo", description="Plays 40 seconds of invented agent activity around Singapore to show how much happens at once. Demo only.")
    async def demo() -> dict:
        task = asyncio.create_task(play(store, own))
        store.running.add(task)
        task.add_done_callback(store.running.discard)
        return {"started": True, "seconds": 40}

    @api.post("/pipeline", operation_id="report_pipeline", description=Pipeline.__doc__)
    async def report(body: Pipeline) -> dict:
        return own.save("pipeline", body.model_dump())

    @api.get("/experiments", operation_id="list_outreach_tests", description="Running and decided A/B tests of outreach texts, per place.")
    async def experiments() -> list[dict]:
        return own.all("experiments")

    @api.post("/experiments/{id}/sent", operation_id="report_outreach", description="Report sent messages and replies for one variant of an A/B test. The agent picks winners itself.")
    async def sent(id: str, variant: int, sent: int = 1, replies: int = 0) -> dict:
        e = next((x for x in own.all("experiments") if x["id"] == id), None)
        if not e:
            raise HTTPException(404, f"experiments/{id} does not exist")
        e["variants"][variant]["sent"] += sent
        e["variants"][variant]["replies"] += replies
        await send_batch(store, own, e, 0, demo=False)
        return next(x for x in own.all("experiments") if x["id"] == id)

    @api.get("/channels", operation_id="list_chat_channels", description=Channel.__doc__)
    async def list_channels() -> list[dict]:
        msgs = own.all("messages")
        out = []
        for c in channels(own, store):
            mine = [m for m in msgs if m["channel_id"] == c["id"]]
            out.append({**c, "count": len(mine), "last": mine[-1] if mine else None})
        return out

    @api.post("/channels", operation_id="open_chat_channel", description="Open a conversation, for a region or a topic.")
    async def open_channel(body: Channel) -> dict:
        slug = (body.name or body.topic or body.region).strip().lower().replace(" ", "-")[:40] or "topic"
        c = own.save("channels", {**body.model_dump(), "name": slug})
        agent = "chef" if body.region else "chief"
        own.save("messages", Post(channel_id=c["id"], who="agent", role="agent", agent=agent, author=CREW[agent][0],
                                  text=f"Opened by {body.created_by or 'someone'}{' for ' + body.region if body.region else ''}{': ' + body.topic if body.topic else ''}. I am listening; @mention any agent to pull them in.").model_dump())
        return c

    @api.get("/messages", operation_id="list_chat_messages", description="Messages of one channel, oldest first.")
    async def messages(channel: str) -> list[dict]:
        return [m for m in own.all("messages") if m["channel_id"] == channel]

    @api.post("/messages", operation_id="post_chat_message", description=Post.__doc__ + " Agents answer by themselves; agents can also post here.")
    async def post_message(body: Post) -> dict:
        c = next((x for x in own.all("channels") if x["id"] == body.channel_id), None)
        if not c:
            raise HTTPException(404, f"channels/{body.channel_id} does not exist")
        m = own.save("messages", body.model_dump())
        if body.who == "human":
            task = asyncio.create_task(reply(store, own, c, m))
            store.running.add(task)
            task.add_done_callback(store.running.discard)
        return m

    return api


# ── Funnel and outreach lab ──
# Every place has a funnel: profiles found (and what that cost), people contacted, people who replied, hired.
# Sourcing reports into it via POST /api/management/pipeline. Outreach texts are always A/B tested;
# the agent stops a test once one text clearly wins, keeps the winner and pits a new idea of its own against it.

TOWNS = ["Singapore", "Sydney", "London", "Dubai", "Vienna", "Amsterdam", "Berlin", "Munich", "Zurich", "Milan", "Paris"]

IDEAS = [
    ("Formal", "Dear {name}, we are hiring {role}s in {place}. Could you pass this on to people who might be interested?"),
    ("Personal", "Hi {name}, who do you know that would enjoy being out and about in {place}? We are looking for {role}s."),
    ("Money first", "Extra income in {place}: we are hiring {role}s. Reply yes and we send you pay and hours."),
    ("Flexible", "Pick your own evenings and weekends as a {role} in {place}. A 10-minute video chat shows if it fits."),
    ("Local hero", "Join a {role} team in {place}: short trips, home every evening. Want the details?"),
    ("Question", "Quick question, {name}: who in your group is looking for flexible work in {place}? We are hiring {role}s."),
]
# How well each idea really works, only for the demo (agents in production report real replies).
TRUE_RATE = {"Formal": 0.06, "Personal": 0.17, "Money first": 0.13, "Flexible": 0.21, "Local hero": 0.11, "Question": 0.15}


class Pipeline(BaseModel):
    """What sourcing did in a place. Numbers are added to the funnel, not replaced."""

    place: str
    found: int = 0
    contacted: int = 0
    replied: int = 0
    simulated: int = 0
    cost_eur: float = 0


def town(text: str) -> str | None:
    low = text.lower()
    return next((t for t in sorted(TOWNS + [k.title() for k in PLACES], key=len, reverse=True) if t.lower() in low), None)


def funnel(store: Store, own: Own) -> tuple[list[dict], dict]:
    places: dict[str, dict] = {}

    def at(name: str) -> dict:
        return places.setdefault(name, dict(place=name, found=0, contacted=0, replied=0, drafts=0, simulated=0, hired=0, cost_eur=0.0, test=None))

    mailed = {m["related"].removeprefix("candidates:") for m in store.all("outbox") if m["status"] == "sent"}

    needs = {n["id"]: n for n in store.all("needs")}
    for p in store.all("candidates"):
        region = numbers.region_of(p, needs)
        t = town(region) or region
        x = at(t)
        x["found"] += 1
        talked = p["stage"] in ("interviewed", "hired")
        contacted = talked or p["id"] in mailed  # „invited“ allein heißt: der Entwurf liegt bereit
        x["contacted"] += contacted
        x["replied"] += talked
        x["drafts"] += bool(p.get("message")) and not contacted and p["stage"] != "rejected"
        x["simulated"] += p["source"].startswith("Simulated reply")
        x["hired"] += p["stage"] == "hired"
    for p in store.all("pools"):
        if p["status"] == "found" and p["message"]:
            at(town(p["place"]) or town(p["region"]) or p["region"])["drafts"] += 1
    for a in store.all("activities"):
        t = town(a["text"])
        if t and a["agent"] == "suche":
            at(t)["cost_eur"] += a["cost_eur"]
    for r in own.all("pipeline"):
        x = at(r["place"])
        for k in ("contacted", "replied", "simulated"):  # a candidate is a person in the store, never a reported count
            x[k] += r.get(k, 0)
        x["cost_eur"] += r.get("cost_eur", 0)
    tests = own.all("experiments")
    for e in tests:
        x = at(e["place"])
        if x["test"] is None or e["at"] > x["test"]["at"]:
            x["test"] = e
    rows = sorted(places.values(), key=lambda x: -x["found"])
    for x in rows:
        x["cost_eur"] = round(x["cost_eur"], 2)
        x["cost_per_profile"] = round(x["cost_eur"] / x["found"], 2) if x["found"] else None
    total = {k: sum(x[k] for x in rows) for k in ("found", "contacted", "replied", "drafts", "simulated", "hired")}
    total["cost_eur"] = round(sum(x["cost_eur"] for x in rows), 2)
    return rows, total


def judge(e: dict) -> int | None:
    """Winner once one text clearly beats the others (one-sided z-test), or after enough messages."""
    vs = e["variants"]
    if any(v["sent"] < 15 for v in vs):
        return None
    rates = [v["replies"] / v["sent"] for v in vs]
    best = max(range(len(vs)), key=lambda i: rates[i])
    for i, v in enumerate(vs):
        if i == best:
            continue
        n1, n2, p1, p2 = vs[best]["sent"], v["sent"], rates[best], rates[i]
        pool = (vs[best]["replies"] + v["replies"]) / (n1 + n2)
        se = (pool * (1 - pool) * (1 / n1 + 1 / n2)) ** 0.5 or 1
        if (p1 - p2) / se < 1.64 and n1 + n2 < 160:
            return None
    return best


async def new_test(store: Store, own: Own, place: str, keep: dict | None = None) -> dict:
    role = (store.all("needs") or [{"role": "installer"}])[0]["role"]
    used = {keep["label"]} if keep else set()
    fresh = [i for i in IDEAS if i[0] not in used]
    picks = random.sample(fresh, 1 if keep else 2)
    variants = ([dict(label=keep["label"], text=keep["text"], sent=0, replies=0)] if keep else []) + [
        dict(label=label, text=text.format(name="{name}", place=place, role=role), sent=0, replies=0) for label, text in picks
    ]
    e = own.save("experiments", dict(place=place, variants=variants, winner=None, round=(keep or {}).get("round", 0) + 1))
    names = " vs ".join(v["label"] for v in variants)
    await store.add("activities", dict(agent="suche", text=f"Started A/B test in {place}: {names}", cost_eur=0))
    return e


async def send_batch(store: Store, own: Own, e: dict, n: int, demo: bool) -> None:
    """Send n messages split across the variants; in the demo, replies come in at each idea's true rate."""
    for _ in range(n):
        v = random.choice(e["variants"])
        v["sent"] += 1
        if demo and random.random() < TRUE_RATE.get(v["label"], 0.1):
            v["replies"] += 1
    win = judge(e)
    own.save("experiments", dict(variants=e["variants"], winner=win), e["id"])
    if win is not None:
        w = e["variants"][win]
        loser = max((v for i, v in enumerate(e["variants"]) if i != win), key=lambda v: v["replies"] / max(1, v["sent"]))
        await store.add("activities", dict(agent="management", text=("Test round: " if demo else "") + (
            f"Picked \"{w['label']}\" in {e['place']}: {w['replies'] / w['sent']:.0%} replies vs {loser['replies'] / max(1, loser['sent']):.0%}. Testing a new idea against it."), cost_eur=0))
        await new_test(store, own, e["place"], dict(label=w["label"], text=w["text"], round=e.get("round", 1)))


async def play(store: Store, own: Own) -> None:
    """40 seconds of invented but plausible work around Singapore: sourcing, outreach tests, replies, interviews."""
    places = TOWNS[:8]
    for p in places[:4]:
        if not any(e["place"] == p and e.get("winner") is None for e in own.all("experiments")):
            await new_test(store, own, p)
    end = time.time() + 40
    while time.time() < end:
        p, roll = random.choice(places), random.random()
        if roll < 0.35:
            n, cost = random.randint(3, 14), round(random.uniform(0.04, 0.3), 2)
            await store.add("activities", dict(agent="suche", text=f"Test search of {n} profiles in {p}", cost_eur=cost))
        elif roll < 0.8:
            p = random.choice(places[:4])
            running = [e for e in own.all("experiments") if e["place"] == p and e.get("winner") is None] or [await new_test(store, own, p)]
            e = running[-1]
            n = random.randint(10, 24)
            before = sum(v["replies"] for v in e["variants"])
            await send_batch(store, own, e, n, demo=True)
            got = sum(v["replies"] for v in (own.all("experiments") and [x for x in own.all("experiments") if x["id"] == e["id"]][0]["variants"])) - before
            own.save("pipeline", Pipeline(place=p, contacted=n, replied=max(0, got)).model_dump())
            await store.add("activities", dict(agent="suche", text=f"Test round of {n} messages in {p}" + (f", {got} {'reply' if got == 1 else 'replies'}" if got > 0 else ""), cost_eur=round(n * 0.01, 2)))
        else:
            await store.add("activities", dict(agent="gespraech", text=random.choice([
                f"Video interview running with a candidate from {p}", f"Scored an interview in {p}: {random.randint(5, 9)} of 10", f"Booked a second interview in {p}"]), cost_eur=round(random.uniform(0.1, 0.6), 2)))
        await asyncio.sleep(random.uniform(0.6, 1.6))


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        """Läuft nach jeder Änderung an irgendeinem Objekt. Das Management reagiert nur auf Menschen, nicht auf Agents."""

    return on_change
