"""The numbers more than one page shows, each defined once.

- candidate: a person in the store, rejected ones too. They count where their need is.
- hired: candidates on stage `hired`.
- required: people a place needs in all. Staffed are those already there, hires included; missing are the rest.
- needed: people to find, missing plus hired.
- approved: the newest answered hiring budget of each need. An older one is replaced, not added.
- spent: the cost of every activity.
- waiting: open questions, and agents that ask to decide alone.

`by_place` counts per place, `total` adds those rows up. Nothing else may count these.
"""

from collections import Counter
from collections.abc import Callable

from server.store import Store

STAGES = ("found", "invited", "interviewed", "hired", "rejected")
KEYS = ("required", "available", "missing", "needed", "candidates", "approved_eur", *STAGES)


def region_of(person: dict, needs: dict[str, dict]) -> str:
    return needs[person["need_id"]]["region"] if person.get("need_id") in needs else person["region"]


def by_place(store: Store, name: Callable[[str], str] = str) -> dict[str, dict]:
    """One row per `name(region)`, for every place with a need or a candidate."""
    needs = {n["id"]: n for n in store.all("needs")}
    rows: dict[str, dict] = {}

    def row(region: str) -> dict:
        return rows.setdefault(name(region), dict.fromkeys(KEYS, 0))

    for n in needs.values():
        r = row(n["region"])
        r["required"] += n["required"]
        r["available"] += n["available"]
        r["missing"] += max(0, n["required"] - n["available"])
    for p in store.all("candidates"):
        r = row(region_of(p, needs))
        r["candidates"] += 1
        r[p["stage"]] += 1
    budgets = {d["need_id"]: d["options"][d["chosen"]]["cost_eur"] for d in store.all("decisions") if d["kind"] == "budget" and d["chosen"] is not None and d["need_id"] in needs}
    for need_id, cost in budgets.items():
        row(needs[need_id]["region"])["approved_eur"] += cost
    for r in rows.values():
        r["needed"] = r["missing"] + r["hired"]
    return rows


def by_need(store: Store) -> dict[str, dict]:
    """Missing, hired and needed of each need on its own; a place can have several."""
    hired = Counter(p["need_id"] for p in store.all("candidates") if p["stage"] == "hired")
    return {n["id"]: dict(missing=(left := max(0, n["required"] - n["available"])), hired=hired[n["id"]], needed=left + hired[n["id"]]) for n in store.all("needs")}


def total(rows: dict[str, dict]) -> dict:
    return {k: sum(r[k] for r in rows.values()) for k in KEYS}


def spent(store: Store) -> float:
    return round(sum(a["cost_eur"] for a in store.all("activities")), 2)


def waiting(store: Store) -> int:
    from server.slices import entscheiden

    gone = entscheiden.marked(store)
    return sum(d["chosen"] is None for d in store.all("decisions")) + sum(not m["active"] and m["id"] not in gone for m in store.all("mandates"))
