"""Invented outreach tests and lessons from other countries, so the lab and "What the agents learned" show what they do before there is work of our own.

They live in the management's own table under their own kinds. No agent or forecast reads them. Their messages count as contacted people, so the lab and the totals agree.
"""

from server.slices.management import IDEAS, Own, judge
from server.slices.suche_brain import K
from server.store import Store

TEXT = dict(IDEAS)
ROLE = "food rider"
# city, round, (idea, sent, replies) twice; the winner comes from the same rule as for real tests
TESTS = [
    ("Amsterdam", 2, ("Flexible", 64, 15), ("Formal", 61, 4)),
    ("Munich", 1, ("Money first", 58, 14), ("Local hero", 60, 5)),
    ("Prague", 1, ("Personal", 72, 17), ("Flexible", 70, 7)),
    ("Zurich", 3, ("Question", 49, 11), ("Money first", 51, 3)),
    ("Ljubljana", 2, ("Local hero", 45, 12), ("Personal", 44, 4)),
    ("Budapest", 1, ("Question", 22, 4), ("Formal", 21, 3)),
]
# city, source, what happened, trust at the start, good and bad signs, as `suche_brain.source_table` counts them
TRUST = [
    ("Prague", "Student job board", "17 of 72 people answered", 0.6, 7, 1),
    ("Ljubljana", "Classified ads", "4 of 44 people answered", 0.6, 2, 4),
]
# city, people, euros more, weeks earlier
CHOICE = ("Zurich", 3, 1900, 3)


def lessons(tests: list[dict]) -> list[dict]:
    won = next(t for t in tests if t["winner"] is not None)
    best, other = won["variants"][won["winner"]], won["variants"][1 - won["winner"]]
    city, people, euros, weeks = CHOICE
    trust = [dict(place=c, rule=f"{source}: {why}. Trust in this source is now {(start * K + good) / (K + good + bad):.0%}, it started at {start:.0%}") for c, source, why, start, good, bad in TRUST]
    return [
        trust[0],
        dict(place=city, rule=f"Management pays €{euros:,} more to be done {weeks} weeks earlier (“How should we find {people} people for {city}?”)"),
        dict(place=won["place"], rule=f"Picked \"{best['label']}\" in {won['place']}: {best['replies'] / best['sent']:.0%} replies vs {other['replies'] / other['sent']:.0%}. Testing a new idea against it."),
        trust[1],
    ]


def fill(store: Store) -> None:
    own = Own(store)
    tests = []
    for city, nth, *pair in TESTS:
        variants = [dict(label=label, text=TEXT[label].format(name="{name}", place=city, role=ROLE), sent=sent, replies=replies) for label, sent, replies in pair]
        tests.append(dict(place=city, round=nth, variants=variants, winner=judge(dict(variants=variants))))
    for t in tests:
        own.save("example_tests", t)
        own.save("pipeline", dict(place=t["place"], contacted=sum(v["sent"] for v in t["variants"]), replied=sum(v["replies"] for v in t["variants"])))
    for x in lessons(tests):
        own.save("example_lessons", dict(x, evidence=""))
