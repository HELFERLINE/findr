"""Follow-up agent ("stay on it"): nobody falls through the cracks between first contact and the first day.

Rules per stage (times scale with FOLLOWUP_DAY_S, demo default 20 s = one "day"):
- pool contacted, no reply after 2 days → nudge; after 2 nudges without a reply → pool "cold"
- candidate invited without a date after 1 day → reminder with 2 time slots
- interview with a date → reminder the day before
- no-show (interview not started 15 min after the slot) → new slot; second no-show → ask a human (topic "No-show"), recommended reject
- hire → congratulations and next steps, onboarding handover as activity

Every step is a `followups` entry with a German draft and goes to the outbox (suche_email.email_outbox_add if there, else an activity).
Nothing is sent without approval. Replies: POST /api/suche/followup/reply → the Reviewer scores again.
"""

import asyncio
import inspect
import os
import re
import time
from contextvars import Context

from fastapi import APIRouter, HTTPException

from server.store import Store

NAME = "suche"
DAY = float(os.environ.get("FOLLOWUP_DAY_S", "20"))  # Demo: 20 s sind ein "Tag"; echt: 86400
TICK = float(os.environ.get("FOLLOWUP_TICK_S", str(max(2.0, DAY / 4))))
MAX_PER_ROUND = 10
MAX_PER_HOUR = int(os.environ.get("FOLLOWUP_MAX_PER_HOUR", "200"))
POOL_WAIT, INVITE_WAIT, GRACE = 2 * DAY, 1 * DAY, DAY / 96  # 15 min von 24 h
TOPIC = "No-show"

state: dict = dict(task=None, busy=False, actions=[], last=None, asked={})


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


# Im Team des Search Lead registrieren (Charter: data/agents/followup.md)
_hirn = _mod("suche_hirn")
if _hirn is not None and hasattr(_hirn, "AGENTS"):
    _hirn.AGENTS.setdefault("followup", ("Follow-up", "Stays on every pool and person: nudges, dates, reminders, no-shows, handover"))


async def _say(store: Store, text: str, cost: float = 0) -> None:
    await store.add("activities", dict(agent="suche", text=text, cost_eur=cost))


def _when(ts: float) -> str:
    """Zeitpunkt so, wie die Person ihn liest: Demo-Sekunden auf echte Tage hochgerechnet, volle Stunde."""
    now = time.time()
    real = now + (ts - now) * (86400 / DAY)
    hour = min(19, max(9, time.localtime(real).tm_hour))
    t = time.localtime(real)
    return f"{['Mo', 'Di', 'Mi', 'Do', 'Fr', 'Sa', 'So'][t.tm_wday]} {t.tm_mday:02d}.{t.tm_mon:02d}. {hour}:00"


def _mine(store: Store, kind: str, tid: str) -> list[dict]:
    return [f for f in store.all("followups") if f["target_kind"] == kind and f["target_id"] == tid]


def _last(items: list[dict], *rules: str) -> dict | None:
    xs = [f for f in items if f["rule"] in rules]
    return xs[-1] if xs else None


def _first_name(name: str) -> str:
    return name.split(",")[0].strip() or "Hallo"


# ---------- Outbox ----------


async def outbox(store: Store, f: dict, to: str, subject: str) -> None:
    """Entwurf in die Outbox (suche_email, falls da), sonst als activity. Versendet nichts."""
    email = _mod("suche_email")
    fn = getattr(email, "email_outbox_add", None) if email else None
    address = re.search(r"[\w.+-]+@[\w-]+(\.[\w-]+)+", to or "")
    if fn is not None and address:
        to = address[0]
        try:
            values = dict(store=store, to=to, subject=subject, body=f["text"], text=f["text"], channel=f["channel"], send_at=f["due_at"],
                          due_at=f["due_at"], target_kind=f["target_kind"], target_id=f["target_id"], followup_id=f["id"], kind="followup",
                          candidate_id=f["target_id"] if f["target_kind"] == "candidates" else None,
                          pool_id=f["target_id"] if f["target_kind"] == "pools" else None, agent="followup", why=f["why"],
                          related=f"{f['target_kind']}:{f['target_id']}", campaign=f"followup-{f['rule']}", created_by="followup", reason=f["why"])
            params = inspect.signature(fn).parameters
            kw = values if any(p.kind == p.VAR_KEYWORD for p in params.values()) else {k: v for k, v in values.items() if k in params}
            r = fn(**kw)
            if inspect.isawaitable(r):
                await r
            return
        except Exception as e:  # noqa: BLE001
            print(f"[suche_followup] outbox: {e!r}")
    await _say(store, f"Follow-up draft to {to} ({f['channel']}, for {_when(f['due_at'])}): {subject}. Waiting for approval, nothing sent.")


async def draft(store: Store, kind: str, tid: str, rule: str, text: str, why: str, to: str, subject: str,
                attempt: int = 0, channel: str = "email", slot_at: float | None = None) -> dict:
    f = await store.add("followups", dict(target_kind=kind, target_id=tid, rule=rule, attempt=attempt, channel=channel, text=text,
                                          why=why, due_at=time.time(), slot_at=slot_at, status="draft"))
    await outbox(store, f, to, subject)
    state["actions"].append(time.time())
    return f


def _slots(n: int = 2) -> list[float]:
    """Zwei Termine: übermorgen und den Tag danach, jeweils zur vollen Stunde (in Demo-Zeit)."""
    base = time.time() + 2 * DAY
    return [base + i * DAY for i in range(n)]


# ---------- Regeln ----------


async def rule_pools(store: Store, budget: list[int]) -> None:
    for p in store.all("pools"):
        if budget[0] <= 0:
            return
        if p["status"] != "contacted":
            continue
        mine = _mine(store, "pools", p["id"])
        last = _last(mine, "pool_watch", "pool_nudge")
        if last is None:  # erst jetzt gesehen: ab hier läuft die Wartezeit
            await store.add("followups", dict(target_kind="pools", target_id=p["id"], rule="pool_watch", channel="activity",
                                              why="Contacted, waiting for a reply", due_at=time.time() + POOL_WAIT, status="done"))
            continue
        if time.time() < last["at"] + POOL_WAIT:
            continue
        nudges = [f for f in mine if f["rule"] == "pool_nudge"]
        if len(nudges) >= 2:
            await store.update("pools", p["id"], {"status": "cold"})
            await store.add("followups", dict(target_kind="pools", target_id=p["id"], rule="pool_cold", channel="activity",
                                              why="Two nudges, no reply", due_at=time.time(), status="done"))
            await _say(store, f"Follow-up: {p['name']} is cold now (two nudges, no reply)")
        else:
            n = len(nudges) + 1
            text = (f"Hallo,\n\nich melde mich noch einmal wegen unserer Anfrage von letzter Woche: Wir suchen in {p.get('place') or p['region']} "
                    f"Leute für Abend- und Wochenendschichten und würden gerne kurz bei euch vorstellen, was wir bieten. "
                    f"Passt euch ein kurzer Hinweis im Newsletter oder ein Aushang?\n\nDanke und liebe Grüße")
            await draft(store, "pools", p["id"], "pool_nudge", text, f"No reply {round((time.time() - last['at']) / DAY, 1)} days after contact, nudge {n} of 2",
                        p.get("how_to_reach") or p["url"], f"Kurze Nachfrage: Jobs in {p['region']}", attempt=n)
            await _say(store, f"Follow-up: nudge {n} of 2 to {p['name']} (draft, waiting for approval)")
        budget[0] -= 1


async def rule_candidates(store: Store, budget: list[int]) -> None:
    interviews = {i["candidate_id"]: i for i in store.all("interviews")}
    for c in store.all("candidates"):
        if budget[0] <= 0:
            return
        mine = _mine(store, "candidates", c["id"])
        to = c.get("source_url", "") if str(c.get("source_url", "")).startswith(("mailto:", "tel:")) else c["name"]
        first = _first_name(c["name"])
        if c["stage"] == "hired":
            if _last(mine, "congrats") is None:
                text = (f"Hi {first},\n\ncongratulations, we are really looking forward to working with you! What happens next: in the next few days you get "
                        f"your contract to sign, then we tell you your first day and everything you need to bring.\n\nSee you soon!")
                await draft(store, "candidates", c["id"], "congrats", text, "Hired: congratulations and next steps", to, "Welcome to the team")
                await _say(store, f"Follow-up: handed {c['name']} over to onboarding (contract, first day, equipment)")
                budget[0] -= 1
            continue
        if c["stage"] != "invited":
            continue
        appt = _last(mine, "appointment")
        interview = interviews.get(c["id"])
        started = interview is not None and interview["status"] in ("running", "done")
        if started:
            continue
        if appt is None or appt["status"] == "cancelled":
            watch = _last(mine, "invite_watch", "slots", "noshow")
            if watch is None:
                await store.add("followups", dict(target_kind="candidates", target_id=c["id"], rule="invite_watch", channel="activity",
                                                  why="Invited, waiting for a date", due_at=time.time() + INVITE_WAIT, status="done"))
                continue
            if watch["rule"] in ("slots", "noshow") or time.time() < watch["at"] + INVITE_WAIT:
                continue  # Vorschläge sind raus, wir warten auf die Antwort
            a, b = _slots()
            text = (f"Hallo {first},\n\nkurze Erinnerung an unser Gespräch: Wann passt es dir? Ich hätte zwei Termine für dich:\n"
                    f"1) {_when(a)}\n2) {_when(b)}\n\nAntworte einfach mit 1 oder 2, das Gespräch dauert etwa 15 Minuten per Video.\n\nLiebe Grüße")
            await draft(store, "candidates", c["id"], "slots", text, "Invited a day ago, no date yet: reminder with two slots", to,
                        "Dein Gesprächstermin", slot_at=a)
            await _say(store, f"Follow-up: {c['name']} has no date yet, sent two slots ({_when(a)}, {_when(b)}) as a draft")
            budget[0] -= 1
            continue
        when = appt["slot_at"] or 0
        if time.time() >= when - DAY and _last([f for f in mine if f["at"] >= appt["at"]], "reminder") is None and time.time() < when:
            text = f"Hallo {first},\n\nnur zur Erinnerung: Unser Gespräch ist morgen, {_when(when)}. Den Link findest du in der Einladung.\n\nBis morgen!"
            await draft(store, "candidates", c["id"], "reminder", text, "Interview tomorrow: reminder", to, "Erinnerung: Gespräch morgen", slot_at=when)
            budget[0] -= 1
        elif time.time() > when + GRACE:
            noshows = [f for f in mine if f["rule"] == "noshow"]
            await store.update("followups", appt["id"], {"status": "cancelled", "why": "No-show"})
            if len(noshows) == 0:
                a, b = _slots()
                text = (f"Hallo {first},\n\nschade, dass es mit unserem Termin nicht geklappt hat, das kann passieren. "
                        f"Magst du es noch einmal versuchen?\n1) {_when(a)}\n2) {_when(b)}\n\nAntworte einfach mit 1 oder 2.\n\nLiebe Grüße")
                await draft(store, "candidates", c["id"], "noshow", text, f"No-show at {_when(when)}: new slots", to, "Neuer Termin?", attempt=1, slot_at=a)
                await _say(store, f"Follow-up: {c['name']} did not show up, offered two new slots (draft)")
            else:
                await store.add("followups", dict(target_kind="candidates", target_id=c["id"], rule="noshow", attempt=2, channel="activity",
                                                  why=f"Second no-show at {_when(when)}", due_at=time.time(), status="done"))
                await ask_reject(store, c)
            budget[0] -= 1


async def ask_reject(store: Store, c: dict) -> None:
    """Zweites No-Show: ein Mensch entscheidet (über entscheiden, festes topic), empfohlen: absagen."""
    d = dict(asked_by="followup", topic=TOPIC, question=f"{c['name']} missed the interview twice. Reject?",
             reason="Two missed interview slots without notice. Usually a sign the person is not really available.",
             options=[dict(label="Reject (no-show twice)", cost_eur=0, weeks=0, detail="Candidate moves to rejected, a short German note goes to the outbox"),
                      dict(label="Offer one last slot", cost_eur=0, weeks=1, detail="One more try, then reject")],
             recommended=0, reversible=False)
    ent = _mod("entscheiden")
    try:
        if ent is not None and hasattr(ent, "Ask"):
            saved = await ent.ask(store, ent.Ask(candidate_id=c["id"], need_id=c.get("need_id"), **d))
        else:
            saved = await store.add("decisions", dict(kind="other", need_id=c.get("need_id"), candidate_id=c["id"], **d))
    except Exception:  # noqa: BLE001
        saved = await store.add("decisions", dict(kind="other", need_id=c.get("need_id"), candidate_id=c["id"], **d))
    state["asked"][saved["id"]] = c["id"]
    await _say(store, f"Follow-up asks a human: {d['question']}")
    if saved.get("chosen") is not None:
        await on_decision(store, saved)


async def on_decision(store: Store, d: dict) -> None:
    cid = state["asked"].pop(d["id"], None)
    c = store.get("candidates", cid or "")
    if c is None:
        return
    if d["chosen"] == 0:
        await store.update("candidates", c["id"], {"stage": "rejected"})
        text = f"Hallo {_first_name(c['name'])},\n\nschade, dass es zweimal nicht geklappt hat. Wir schließen deine Bewerbung deshalb ab. Alles Gute dir!"
        await draft(store, "candidates", c["id"], "rejected", text, "Rejected: no-show twice", c["name"], "Deine Bewerbung")
        await _say(store, f"Follow-up: {c['name']} rejected, no-show twice")
    else:
        a, _ = _slots()
        text = f"Hallo {_first_name(c['name'])},\n\neinen Versuch haben wir noch: Passt dir {_when(a)}? Antworte einfach mit Ja.\n\nLiebe Grüße"
        await draft(store, "candidates", c["id"], "slots", text, "Human chose one last slot", c["name"], "Letzter Terminvorschlag", slot_at=a)


async def round_(store: Store) -> dict:
    """Eine Runde: alle Regeln, höchstens MAX_PER_ROUND Schritte, höchstens MAX_PER_HOUR pro Stunde."""
    if state["busy"]:
        return dict(skipped=True, why="A round is already running.")
    now = time.time()
    state["actions"] = [t for t in state["actions"] if now - t < 3600]
    left = min(MAX_PER_ROUND, MAX_PER_HOUR - len(state["actions"]))
    if left <= 0:
        return dict(skipped=True, why=f"Limit of {MAX_PER_HOUR} follow-ups per hour reached.")
    state["busy"] = True
    try:
        budget = [left]
        await rule_pools(store, budget)
        await rule_candidates(store, budget)
        state["last"] = dict(at=time.time(), steps=left - budget[0])
        return dict(steps=left - budget[0])
    finally:
        state["busy"] = False


async def loop(store: Store) -> None:
    while True:
        try:
            await round_(store)
        except Exception as e:  # noqa: BLE001
            print(f"[suche_followup] round: {e!r}")
        await asyncio.sleep(TICK)


# ---------- Antworten ----------


WEEKDAYS = [("montag", "monday"), ("dienstag", "tuesday"), ("mittwoch", "wednesday"), ("donnerstag", "thursday"),
            ("freitag", "friday"), ("samstag", "saturday"), ("sonntag", "sunday")]


def _weekday(text: str) -> int | None:
    t = text.lower().split("\n>")[0]  # not in the quoted original
    if re.search(r"\b(nicht|not|kein|leider)\b", t):
        return None
    return next((i for i, names in enumerate(WEEKDAYS) if any(re.search(rf"\b{n}\b", t) for n in names)), None)


async def reply(store: Store, candidate_id: str = "", pool_id: str = "", text: str = "") -> dict:
    """Antwort einer Person oder eines Pools. Bei einem Kandidaten: Terminwahl (1/2/ja) wird zum Termin, der Prüfer bewertet neu."""
    text = text.strip()
    if pool_id:
        p = store.get("pools", pool_id)
        if p is None:
            raise HTTPException(404, "pool not found")
        await store.add("followups", dict(target_kind="pools", target_id=pool_id, rule="reply", text=text[:1000], channel="email",
                                          why="Reply from the pool", due_at=time.time(), status="done"))
        if p["status"] in ("contacted", "cold"):
            await store.update("pools", pool_id, {"status": "active"})
        await _say(store, f"Follow-up: {p['name']} replied, pool is active again")
        return dict(pool_id=pool_id, status="active")
    c = store.get("candidates", candidate_id)
    if c is None:
        raise HTTPException(404, "candidate not found")
    mine = _mine(store, "candidates", candidate_id)
    await store.add("followups", dict(target_kind="candidates", target_id=candidate_id, rule="reply", text=text[:1000], channel="email",
                                      why="Reply from the person", due_at=time.time(), status="done"))
    offer = _last(mine, "slots", "noshow")
    chosen = None
    if offer and offer.get("slot_at"):
        m = re.search(r"\b([12])\b", text)
        if m:
            chosen = offer["slot_at"] + (int(m[1]) - 1) * DAY
        elif re.search(r"\b(ja|yes|passt|ok)\b", text.lower()):
            chosen = offer["slot_at"]
    if chosen is None and (day := _weekday(text)) is not None:  # "Ja, Freitag passt" without an offered slot: the next such day
        chosen = time.time() + ((day - time.localtime().tm_wday - 1) % 7 + 1) * DAY
    out = dict(candidate_id=candidate_id)
    if chosen:
        await store.add("followups", dict(target_kind="candidates", target_id=candidate_id, rule="appointment", channel="activity",
                                          why=f"Date agreed: {_when(chosen)}", due_at=chosen, slot_at=chosen, status="draft"))
        await _say(store, f"Follow-up: {c['name']} picked {_when(chosen)} for the interview")
        out["appointment"] = chosen
    brain = _mod("suche_brain")
    if brain is not None:  # der Prüfer bewertet mit der Antwort neu
        try:
            a = (await brain.score_batch(store, [("candidates", {**c, "_extra": [text]})]))[0]
            out["next_action"] = a["next_action"]
        except Exception as e:  # noqa: BLE001
            print(f"[suche_followup] rescore: {e!r}")
    return out


# ---------- Queue und Kennzahlen ----------


def queue(store: Store) -> list[dict]:
    """Was als Nächstes fällig ist und warum."""
    out, now = [], time.time()
    interviews = {i["candidate_id"]: i for i in store.all("interviews")}
    for p in store.all("pools"):
        if p["status"] != "contacted":
            continue
        mine = _mine(store, "pools", p["id"])
        last = _last(mine, "pool_watch", "pool_nudge")
        nudges = sum(f["rule"] == "pool_nudge" for f in mine)
        due = (last["at"] + POOL_WAIT) if last else now
        what = "mark cold" if nudges >= 2 else f"nudge {nudges + 1} of 2"
        out.append(dict(kind="pools", id=p["id"], name=p["name"], action=what, due_at=due,
                        why="No reply since contact" if last else "Just contacted, starting the wait"))
    for c in store.all("candidates"):
        mine = _mine(store, "candidates", c["id"])
        if c["stage"] == "hired" and _last(mine, "congrats") is None:
            out.append(dict(kind="candidates", id=c["id"], name=c["name"], action="congratulate and hand over", due_at=now, why="Hired"))
        if c["stage"] != "invited" or (c["id"] in interviews and interviews[c["id"]]["status"] != "scheduled"):
            continue
        appt = _last(mine, "appointment")
        if appt and appt["status"] != "cancelled":
            when = appt["slot_at"] or now
            if now < when - DAY:
                out.append(dict(kind="candidates", id=c["id"], name=c["name"], action="reminder the day before", due_at=when - DAY, why=f"Interview {_when(when)}"))
            else:
                out.append(dict(kind="candidates", id=c["id"], name=c["name"], action="check for no-show", due_at=when + GRACE, why=f"Interview {_when(when)}"))
        else:
            watch = _last(mine, "invite_watch", "slots", "noshow")
            if watch is None or watch["rule"] == "invite_watch":
                out.append(dict(kind="candidates", id=c["id"], name=c["name"], action="send two slots", due_at=(watch["at"] + INVITE_WAIT) if watch else now,
                                why="Invited, no date yet"))
            else:
                out.append(dict(kind="candidates", id=c["id"], name=c["name"], action="wait for the slot choice", due_at=None, why="Slots sent"))
    for x in out:
        x["due_in_s"] = None if x["due_at"] is None else max(0, round(x["due_at"] - now))
    return sorted(out, key=lambda x: (x["due_at"] is None, x["due_at"] or 0))


def stats(store: Store, region: str = "") -> dict:
    """Kennzahlen fürs briefing: offene Nachfassungen, No-Show-Quote, Antwortquote nach Follow-up."""
    r = region.lower()

    def here(f: dict) -> bool:
        t = store.get(f["target_kind"], f["target_id"]) or {}
        return not r or r in str(t.get("region", "")).lower() or r in str(t.get("place", "")).lower()

    fs = [f for f in store.all("followups") if here(f)]
    nudged = {(f["target_kind"], f["target_id"]) for f in fs if f["rule"] in ("pool_nudge", "slots", "noshow", "reminder")}
    nudged_at = {}
    for f in fs:
        if f["rule"] in ("pool_nudge", "slots", "noshow", "reminder"):
            nudged_at.setdefault((f["target_kind"], f["target_id"]), f["at"])
    replied = {(f["target_kind"], f["target_id"]) for f in fs if f["rule"] == "reply" and f["at"] >= nudged_at.get((f["target_kind"], f["target_id"]), 1e18)}
    appts = [f for f in fs if f["rule"] == "appointment"]
    past = [f for f in appts if (f["slot_at"] or 0) + GRACE < time.time() or f["status"] == "cancelled"]
    noshow = sum(f["rule"] == "noshow" for f in fs)
    q = [x for x in queue(store) if not r or r in str((store.get(x["kind"], x["id"]) or {}).get("region", "")).lower()]
    return dict(open=len(q), drafts=sum(f["status"] == "draft" and f["rule"] not in ("appointment",) for f in fs),
                nudged=len(nudged), replied_after_nudge=len(replied), reply_rate=round(len(replied) / len(nudged), 2) if nudged else None,
                appointments=len(appts), no_shows=noshow, no_show_rate=round(noshow / len(past), 2) if past else None,
                cold_pools=sum(f["rule"] == "pool_cold" for f in fs))


# briefing des Search Lead um die Follow-up-Lage ergänzen
if _hirn is not None and hasattr(_hirn, "briefing") and not getattr(_hirn.briefing, "_followup", False):
    _orig_briefing = _hirn.briefing

    def _briefing(store: Store, region: str, role: str = "") -> dict:
        data = _orig_briefing(store, region, role)
        try:
            s = stats(store, data.get("region", region))
            data["followup"] = s
            rr = "–" if s["reply_rate"] is None else f"{s['reply_rate']:.0%}"
            ns = "–" if s["no_show_rate"] is None else f"{s['no_show_rate']:.0%}"
            line = f"\nFollow-up: {s['open']} open, {s['drafts']} drafts waiting for approval, reply rate after nudge {rr}, no-show rate {ns}, {s['cold_pools']} cold pools."
            if isinstance(data.get("markdown"), str):
                data["markdown"] += line
        except Exception as e:  # noqa: BLE001
            print(f"[suche_followup] briefing: {e!r}")
        return data

    _briefing._followup = True
    _hirn.briefing = _briefing


# ---------- Router und Listener ----------


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/followup/queue", operation_id="followup_queue", description="What the follow-up agent does next, when and why.")
    async def get_queue() -> dict:
        return dict(day_s=DAY, busy=state["busy"], last=state["last"], items=queue(store))

    @api.post("/followup/reply", operation_id="followup_reply",
              description="A reply from a person (candidate_id) or pool (pool_id). '1'/'2'/'ja' picks an offered slot; the Reviewer scores again.")
    async def post_reply(body: dict) -> dict:
        if not body.get("candidate_id") and not body.get("pool_id"):
            raise HTTPException(400, "candidate_id or pool_id needed")
        return await reply(store, str(body.get("candidate_id") or ""), str(body.get("pool_id") or ""), str(body.get("text") or ""))

    @api.post("/followup/tick", operation_id="followup_tick", description="Run one follow-up round now.")
    async def tick() -> dict:
        return await round_(store)

    @api.get("/followup/stats", operation_id="followup_stats", description="Open follow-ups, no-show rate, reply rate after follow-up.")
    async def get_stats(region: str = "") -> dict:
        return stats(store, region)

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        if state["task"] is None and "PYTEST_CURRENT_TEST" not in os.environ and os.environ.get("FOLLOWUP_AUTO", "1") != "0":
            state["task"] = asyncio.create_task(loop(store), context=Context())  # läuft für sich, nicht wegen dieser Änderung
        if kind == "decisions" and item.get("chosen") is not None and item["id"] in state["asked"]:
            await on_decision(store, item)
        # eingehende E-Mail (Mailroom), die einer Person oder einem Pool zugeordnet ist: als Antwort werten
        if kind == "emails" and item.get("status") == "assigned" and item.get("category") in ("reply", "scheduling", "question") \
                and item.get("related_kind") in ("candidates", "pools", "interviews") and item["id"] not in state.setdefault("emails", set()):
            state["emails"].add(item["id"])
            text = f"{item.get('subject', '')}\n{item.get('text', '')}"
            try:
                if item["related_kind"] == "pools":
                    await reply(store, pool_id=item["related_id"], text=text)
                elif item["related_kind"] == "interviews":
                    iv = store.get("interviews", item["related_id"]) or {}
                    await reply(store, candidate_id=iv.get("candidate_id", ""), text=text)
                else:
                    await reply(store, candidate_id=item["related_id"], text=text)
            except HTTPException:
                pass

    return on_change
