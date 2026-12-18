"""The history of all decisions, and taking a single one back.

Only what can be fully restored here can be taken back. Everything else says why not.
"""

import asyncio
import json
import time

from fastapi import HTTPException

from server.slices import entscheiden, suche_autopilot, suche_sourcing
from server.slices.entscheiden_worte import group, outcome, outlet
from server.store import Store

FORECAST, EXAMPLE = "Forecast", "(demo)"


def table(store: Store) -> None:
    store.db.execute("create table if not exists entscheiden_verlauf (nr integer primary key, decision_id text, at real, chosen int, decided_by text, question text, label text, cost_eur int, undone_at real)")


def picked(d: dict) -> dict:
    return d["options"][d["chosen"]] if 0 <= d["chosen"] < len(d["options"]) else dict(label="Answered", cost_eur=0)


def record(store: Store, d: dict, at: float | None) -> None:
    """Merkt sich, wann was gewählt wurde, mit dem Wortlaut von damals. Eine geänderte Antwort beendet die alte Zeile."""
    table(store)
    open_row = store.db.execute("select nr, chosen from entscheiden_verlauf where decision_id = ? and undone_at is null", (d["id"],)).fetchone()
    if open_row and open_row[1] == d["chosen"]:
        return
    option = picked(d)
    store.db.execute("update entscheiden_verlauf set undone_at = ? where decision_id = ? and undone_at is null", (time.time(), d["id"]))
    store.db.execute("insert into entscheiden_verlauf (decision_id, at, chosen, decided_by, question, label, cost_eur) values (?, ?, ?, ?, ?, ?, ?)",
                     (d["id"], at, d["chosen"], d["decided_by"], d["question"], option["label"], option["cost_eur"]))
    store.db.commit()


def history(store: Store) -> list[dict]:
    """Neueste zuerst. Ist der Moment der Antwort nicht bekannt, steht in `at` der Moment der Frage; `final` sagt, warum es kein Zurück gibt."""
    from server.slices import spur  # spur braucht entscheiden, das diese Datei lädt

    table(store)
    decisions = {d["id"]: d for d in store.all("decisions")}
    rows = store.db.execute("select nr, decision_id, at, decided_by, question, label, cost_eur, undone_at from entscheiden_verlauf ").fetchall()
    known = {r[1] for r in rows}
    rows += [(0, d["id"], None, d["decided_by"], d["question"], picked(d)["label"], picked(d)["cost_eur"], None) for d in reversed(decisions.values()) if d["chosen"] is not None and d["id"] not in known]
    chosen_at = dict(store.db.execute("select id, max(at) from spur where kind = 'decisions' and state != 'null' group by id"))
    needs, log, out = {n["id"]: n for n in store.all("needs")}, spur.Log(store), []
    changes = {id: len(spur.Trail(store, d, log).after()) for id, d in decisions.items()}
    for nr, id, at, by, question, label, cost, undone in rows:
        if d := decisions.get(id):
            out.append(dict(key=f"{id}-{nr}", decision_id=id, at=at or chosen_at.get(id) or d["at"], example=d["asked_by"].endswith(EXAMPLE), undone_at=undone, question=question, cost_eur=cost, changes=0 if undone else changes[id],
                            **outcome(d, label, cost, question, needs.get(d["need_id"], {}).get("role", "")), group=group(d) if cost else "", outlet=outlet(d) if group(d) else "", asked_by=d["asked_by"],
                            agent=d["asked_by"] if by == "mandat" else "", final="" if undone or d["chosen"] is None else final(store, d)))
    return sorted(out, key=lambda e: e["at"], reverse=True)


def final(store: Store, d: dict) -> str:
    """Warum sich diese Antwort nicht zurücknehmen lässt, leer wenn doch."""
    if d["kind"] == "hire":
        started = any(o["candidate_id"] == d["candidate_id"] for o in store.all("onboardings"))
        return "Onboarding has started" if started else "An answer to a person is final"
    if not d["reversible"]:
        return "Cannot be undone"
    if d["asked_by"].endswith(EXAMPLE):
        return ""
    if d["asked_by"] == FORECAST and d["kind"] == "budget":
        at = decided_at(store, d)
        if any(m["chosen"] == 0 for m in moves(store, d)):
            return "Money was moved on top of it"
        if any(o["id"] != d["id"] and o["kind"] == "budget" and o["asked_by"] == FORECAST and o["need_id"] == d["need_id"] and o["at"] > d["at"] for o in store.all("decisions")):
            return "A newer budget replaced it"
        if at is None or any(c["at"] > at and c["need_id"] == d["need_id"] and c["stage"] != "found" for c in store.all("candidates")) or any(p["at"] > at and p["need_id"] == d["need_id"] and p["status"] != "found" for p in store.all("pools")):
            return "People were already contacted"
        return ""
    if d["asked_by"] == FORECAST and d["kind"] == "shift":
        return ""
    if d["topic"] == "standing budget" and d["options"][d["chosen"]]["cost_eur"] == 0:
        return ""
    return "The agent has already acted on it"


def decided_at(store: Store, d: dict) -> float | None:
    table(store)
    row = store.db.execute("select at from entscheiden_verlauf where decision_id = ? and undone_at is null", (d["id"],)).fetchone()
    return row and row[0]


def moves(store: Store, budget: dict) -> list[dict]:
    """Verschiebungen, die auf diesem Budget aufbauen."""
    saved = dict(store.db.execute("select decision_id, body from auswertung_wege"))
    return [d for d in store.all("decisions") if d["kind"] == "shift" and d["id"] in saved and json.loads(saved[d["id"]]).get("budget_id") == budget["id"]]


async def undo(store: Store, id: str) -> dict:
    """Macht die Frage wieder offen und nimmt zurück, was die Antwort geändert hat."""
    d = store.get("decisions", id)
    if d is None or d["chosen"] is None:
        raise HTTPException(409, "This question is already open")
    if why := final(store, d):
        raise HTTPException(409, why)
    label, at = picked(d)["label"], decided_at(store, d) or time.time()
    if decided_at(store, d) is None:
        record(store, d, None)
    store.db.execute("update entscheiden_verlauf set undone_at = ? where decision_id = ? and undone_at is null", (time.time(), id))
    store.db.commit()
    plan = d["asked_by"] == FORECAST and d["kind"] == "budget"
    if plan:
        await stop_search(store, d)
    for memory in (suche_sourcing.handled, suche_autopilot.handled):
        memory.discard(id)
    entscheiden.forget(store, "lessons", [x["id"] for x in store.all("lessons") if x["evidence"].startswith(f"decision {id}:")])
    await store.update("decisions", id, dict(chosen=None, decided_by=""))
    if entscheiden.earnable(d):
        await entscheiden.learn(store, entscheiden.key(d))
    if d["asked_by"] == FORECAST:
        part, need = store.auswertung, store.get("needs", d["need_id"])
        if need:
            await part.recalculate(part.case(need["region"], need["role"]), f"Plan taken back: {d['question']}")
    await store.add("activities", dict(agent="management", text=f"Undone: {d['question']} {label}", cost_eur=0))
    found = sum(c["at"] > at and c["need_id"] == d["need_id"] for c in store.all("candidates")) if plan else 0
    return dict(stays=f"The search has stopped. {'One person' if found == 1 else f'{found} people'} it found {'stays' if found == 1 else 'stay'} on the list." if found else "")


async def stop_search(store: Store, d: dict) -> None:
    """Hält die Suche an, die diese Antwort gestartet hat, und stellt bezahlte Kanäle wieder auf „wartet“."""
    searches = [t for t in store.running if (c := t.get_coro()) and getattr(c, "cr_code", None) is suche_sourcing.run.__code__ and c.cr_frame and c.cr_frame.f_locals.get("need_id") == d["need_id"]]
    for t in searches:
        t.cancel()
    await asyncio.gather(*searches, return_exceptions=True)
    for c in store.all("channels"):
        if c["decision_id"] == d["id"] and c["status"] in ("aktiv", "abgelehnt"):
            await store.update("channels", c["id"], dict(status="wartet"))
    entscheiden.forget(store, "decisions", [m["id"] for m in moves(store, d) if m["chosen"] is None])
