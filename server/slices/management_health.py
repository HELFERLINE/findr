"""How stressed the Chief Agent is: what waits for the human, what is urgent, how much feedback is still missing.

Reads only: open decisions (also those asked through entscheiden), offered mandates, needs and plans.
Answering goes through the existing APIs (PATCH decisions, PATCH mandates, POST /api/entscheiden/zuruecknehmen).
"""

import math
import time
from datetime import date, datetime

from server.slices import entscheiden
from server.store import Store

URGENT_DAYS = 7  # less slack than this before a plan's start is urgent
HIRE_DAYS = 2  # a candidate waits for an answer, that is urgent after two days


def day(s: str) -> date | None:
    try:
        return date.fromisoformat(s[:10])
    except (TypeError, ValueError):
        return None


def weekday(d: date) -> str:
    return d.strftime("%a %d %b") if (d - date.today()).days > 6 else d.strftime("%a")


def euro(n: float) -> str:
    return f"€{n:,.0f}"


def health(store: Store, today: date | None = None) -> dict:
    """Stress 0..1 and the most pressing things the human can answer right now."""
    today = today or date.today()
    needs = {n["id"]: n for n in store.all("needs")}
    plans = store.all("plans")
    items: list[dict] = []

    for d in store.all("decisions"):
        if d["chosen"] is not None:
            continue
        opts = d["options"] or [{}]
        rec = opts[min(d.get("recommended", 0), len(opts) - 1)]
        need = needs.get(d.get("need_id") or "")
        start = day(need["start"]) if need else None
        if not start:  # no need: the next plan in the same region
            region = need["region"] if need else ""
            starts = [day(p["start"]) for p in plans if p.get("start") and (not region or region.lower() in (p.get("region") or "").lower())]
            start = min((s for s in starts if s and s >= today), default=None) if d["kind"] == "budget" else None
        lead = 7 * int(rec.get("weeks") or 0)
        if start:
            deadline = date.fromordinal(start.toordinal() - lead)
        elif d["kind"] == "hire":
            asked = datetime.fromtimestamp(d.get("at") or time.time()).date()
            deadline = date.fromordinal(asked.toordinal() + HIRE_DAYS)
        else:
            deadline = None
        slack = (deadline - today).days if deadline else None
        urgent = slack is not None and slack <= URGENT_DAYS
        cost = rec.get("cost_eur") or 0
        what = {"budget": "budget", "hire": "hire", "shift": "shift"}.get(d["kind"], d.get("topic") or "decision")
        where = need["region"] if need else ""
        short = f"{what}{f' {euro(cost)}' if cost and d['kind'] != 'hire' else ''}{f' for {where}' if where else ''}"
        if d["kind"] == "hire":
            short = d["question"].rstrip("?")
        items.append(dict(
            type="decision", id=d["id"], kind=d["kind"], question=d["question"], reason=d["reason"], options=d["options"],
            recommended=d.get("recommended", 0), asked_by=d.get("asked_by", ""), short=short,
            deadline=deadline.isoformat() if deadline else None, slack_days=slack, urgent=urgent,
            why=(f"Starts {start.isoformat()}, needs {rec.get('weeks')} weeks lead time" if start and lead else
                 f"Starts {start.isoformat()}" if start else "A candidate is waiting for an answer" if d["kind"] == "hire" else ""),
        ))

    gone = entscheiden.marked(store)
    for m in store.all("mandates"):
        if not m["active"] and m["id"] not in gone:
            items.append(dict(
                type="mandate", id=m["id"], kind="mandate", question=f"May {m['asked_by']} decide '{m['topic']}' alone up to {euro(m['max_eur'])}?",
                reason=f"You followed the recommendation {m['learned_from']} times in a row.", options=[], recommended=0,
                asked_by=m["asked_by"], short=f"mandate for {m['asked_by']}", deadline=None, slack_days=None, urgent=False, why="",
            ))

    ways = entscheiden.ways(store)
    feedback = sum(max(0, w["needed"] - len(w["yeses"])) for w in ways if w["state"] == "asks")
    learning = sum(w["state"] == "asks" for w in ways)

    items.sort(key=lambda x: (not x["urgent"], x["slack_days"] if x["slack_days"] is not None else 999, x["type"] != "decision"))
    waiting = len(items)
    urgent = [x for x in items if x["urgent"]]
    overdue = sum(x["slack_days"] is not None and x["slack_days"] < 0 for x in urgent)
    load = 0.22 * waiting + 0.5 * len(urgent) + 0.4 * overdue + 0.04 * feedback
    stress = round(1 - math.exp(-load), 2)

    if not waiting:
        headline = "Nothing waiting for you"
    else:
        headline = f"{waiting} decision{'s' if waiting != 1 else ''} waiting"
        if urgent:
            top = urgent[0]
            by = f" by {weekday(day(top['deadline']))}" if top["deadline"] and top["slack_days"] >= 0 else " (overdue)" if top["deadline"] else ""
            headline += f", {len(urgent)} urgent: {top['short']}{by}"
    mood = "calm" if stress < 0.35 else "busy" if stress < 0.7 else "stressed"
    return dict(
        stress=stress, mood=mood, waiting=waiting, urgent=len(urgent), overdue=overdue,
        feedback_needed=feedback, learning_topics=learning, headline=headline, items=items[:6],
    )
