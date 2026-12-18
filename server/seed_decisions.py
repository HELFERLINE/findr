"""Invented decisions from other cities, so the Decisions page shows what it does before there is work of our own.

Written straight into the tables: no agent reacts to them, so no money, hire, lesson or forecast comes from them.
Their agents end in "(demo)", which is how every other part knows them as examples.
"""

import json
import time
from datetime import datetime, timedelta

from server.models import Decision, Mandate
from server.store import Store

ADS, GEAR, TALKS, SCOUT = "Social ads (demo)", "Onboarding (demo)", "Interviewer (demo)", "Scout (demo)"
SOCIAL, OUTFIT = "Social ads", "Rider gear"
LIMIT = 150
# days ago, time, agent, topic, question, (choice, euros) per way, chosen, decided alone
PAST = [
    (9, "09:12", ADS, SOCIAL, "Boost the rider post on Instagram in Singapore?", ("Boost it", 60), 0, False),
    (8, "14:40", ADS, SOCIAL, "Run a TikTok ad for riders in Vienna?", ("Run it", 140), 0, False),
    (7, "11:05", ADS, SOCIAL, "Show the rider ad on Facebook in Linz?", ("Show it", LIMIT), 0, False),
    (6, "10:20", GEAR, OUTFIT, "Order 3 delivery bags for Singapore?", ("Order them", 135), 0, False),
    (5, "16:31", ADS, SOCIAL, "Boost the weekend post on Instagram in Prague?", ("Boost it", 90), 0, True),
    (4, "09:47", SCOUT, "", "Book a stand at the job fair in Linz?", ("Book it", 680), 1, False),
    (3, "13:15", ADS, SOCIAL, "Show the rider ad on Facebook in Budapest?", ("Show it", 120), 0, True),
    (2, "15:08", TALKS, "hiring", "Hire T. B. in Vienna?", ("Hire", 0), 0, False),
    (2, "10:02", ADS, SOCIAL, "Run a TikTok ad for students in Brno?", ("Run it", 80), 0, True),
    (1, "17:22", GEAR, OUTFIT, "Order 4 rain jackets for Vienna?", ("Order them", 210), 0, False),
    (1, "08:55", ADS, SOCIAL, "Boost the rider post on Instagram in Amsterdam?", ("Boost it", 145), 0, True),
]
# agent, topic, question, reason, (way, euros, weeks, detail) each
OPEN = [
    (ADS, SOCIAL, "Run rider ads on TikTok in Vienna for a month?", "Vienna opens more evening shifts, and short ads there brought the most replies.",
     [("Run it for a month", 1400, 4, "TikTok, Vienna, 4 weeks"), ("Only one week", 380, 1, "TikTok, Vienna, 1 week"), ("Don't run it", 0, 0, "Nothing is spent")]),
    (GEAR, "", "How should the 12 new riders in Amsterdam get their bikes?", "Most people who applied there have no e-bike of their own.",
     [("Rent for 3 months", 4320, 1, "12 e-bikes at €120 a month"), ("Buy used ones", 9600, 3, "12 used e-bikes at €800"), ("Own bikes only", 0, 0, "Fewer people can start")]),
]


def moment(days: int, clock: str) -> float:
    hour, minute = map(int, clock.split(":"))
    return (datetime.now() - timedelta(days=days)).replace(hour=hour, minute=minute, second=0, microsecond=0).timestamp()


def fill(store: Store) -> None:
    from server.slices import entscheiden, entscheiden_verlauf

    def put(kind: str, nr: int, at: float, item: dict) -> dict:
        body = dict(id=f"example-{kind}-{nr}", at=at, **item)
        store.db.execute("insert or replace into items values (?, ?, ?, ?)", (kind, body["id"], at, json.dumps(item)))
        return body

    for nr, (days, clock, agent, topic, question, (label, eur), chosen, alone) in enumerate(sorted(PAST, key=lambda p: moment(p[0], p[1]))):
        hire, at = agent == TALKS, moment(days, clock)
        no = dict(label="Reject" if hire else "No", cost_eur=0, weeks=0, detail="" if hire else "Nothing is spent")
        d = put("decisions", nr, at, Decision(
            kind="hire" if hire else "other", question=question, reason="", options=[dict(label=label, cost_eur=eur, weeks=0), no], chosen=chosen,
            asked_by=agent, topic=topic, reversible=not hire, decided_by="mandat" if alone else "").model_dump())
        entscheiden_verlauf.record(store, d, at)
        store.db.execute("insert into spur values (?, 'decisions', ?, ?, null, null)", (at, d["id"], json.dumps(chosen)))
        if question.endswith("Linz?") and agent == ADS:
            m = put("mandates", 0, at + 60, Mandate(asked_by=ADS, topic=SOCIAL, max_eur=LIMIT, learned_from=entscheiden.STREAK, active=True).model_dump())
            entscheiden.mark(store, [m["id"]])
    for nr, (agent, topic, question, reason, options) in enumerate(OPEN, len(PAST)):
        put("decisions", nr, time.time(), Decision(
            kind="other", question=question, reason=reason, asked_by=agent, topic=topic,
            options=[dict(label=a, cost_eur=b, weeks=c, detail=d) for a, b, c, d in options]).model_dump())
    store.db.commit()
