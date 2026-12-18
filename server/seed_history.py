"""What happened before today in the other markets, so decisions, people and money tell the same story on every page.

Written straight into the tables: nothing reacts to the past.
"""

import json
import time

from server.models import Candidate, Decision, Interview
from server.seed_decisions import moment
from server.slices import entscheiden_verlauf
from server.store import Store

# Zurich chose the faster of three ways, see CHOICE in seed_examples: 1900 euros more, 3 weeks earlier.
ZURICH = [("Recommended", 1200, 5), ("Faster", 3100, 2), ("Cheaper", 600, 8)]


def fill(store: Store) -> None:
    def put(kind: str, id: str, at: float, item: dict) -> dict:
        store.db.execute("insert or replace into items values (?, ?, ?, ?)", (kind, id, at, json.dumps(item)))
        return dict(id=id, at=at, **item)

    needs = {n["region"]: n for n in store.all("needs")}
    hire = next(d for d in store.all("decisions") if d["question"] == "Hire T. B. in Vienna?")
    put("candidates", "past-tb", hire["at"], Candidate(
        name="T. B.", role="Rider, e-bike, 2 years", region="Vienna", source="willhaben", source_url="https://www.willhaben.at/jobs/",
        why="Lives in Leopoldstadt, fits the Vienna shifts", stage="hired", need_id=needs["Vienna"]["id"]).model_dump())
    at = moment(3, "11:20")
    put("decisions", "past-zurich", at, d := Decision(
        kind="budget", question="How should we find 3 people for Zurich?", reason="40 shifts per week, one person handles 5.", need_id=needs["Zurich"]["id"],
        asked_by="Forecast", topic="hiring budget", options=[dict(label=a, cost_eur=b, weeks=c) for a, b, c in ZURICH], chosen=1).model_dump())
    entscheiden_verlauf.record(store, dict(id="past-zurich", at=at, **d), at)
    talked = {i["candidate_id"] for i in store.all("interviews") if i["status"] == "done"}
    for nr, c in enumerate(c for c in store.all("candidates") if c["stage"] in ("interviewed", "hired") and c["id"] not in talked):
        put("interviews", f"past-{nr}", min(c["at"], time.time()) - 3600, Interview(
            candidate_id=c["id"], status="done", score=8 if c["stage"] == "hired" else 7, interviewer_name="Tom", interviewer_voice="derek",
            summary=f"{c['role']}. Can start in {needs_region(c, needs)} on evenings and weekends.").model_dump())
        if c["stage"] == "interviewed":
            put("decisions", f"hire-{nr}", time.time() + 60, Decision(  # after the questions of the home market, which the forecast asks a moment later
                kind="hire", question=f"Hire {c['name']}?", reason="Score 7 of 10.", options=[dict(label="Hire", cost_eur=0, weeks=0), dict(label="Reject", cost_eur=0, weeks=0)],
                candidate_id=c["id"], asked_by="gespraech", topic="hiring", reversible=False).model_dump())
    store.db.commit()


def needs_region(c: dict, needs: dict[str, dict]) -> str:
    return next((r for r, n in needs.items() if n["id"] == c["need_id"]), c["region"])
