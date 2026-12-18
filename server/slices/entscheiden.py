"""Decisions between agents and the human, the same for every agent.

An agent asks, with a reason and options, and waits for the answer. Once it has learned what the human agrees to,
the system offers a mandate: up to the highest amount agreed to, the agent does it alone.
Taken back, learning starts again. Hiring and everything that cannot be undone stay with the human.
"""

import asyncio
import time
from collections.abc import Iterable
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from server.models import Option
from server.store import Store

NAME = "entscheiden"
STREAK = 3


class Ask(BaseModel):
    asked_by: str = Field(description="Name of the agent that asks")
    topic: str = Field(description="Kind of question, short and always written the same way, for example 'job ad'")
    question: str
    reason: str = Field(description="Why the question comes now, with the numbers behind it")
    options: list[Option] = Field(min_length=2)
    recommended: int = Field(0, ge=0, description="Index of the option the agent would take")
    reversible: bool = Field(True, description="False if the consequence cannot be undone. Such questions are always decided by a human")
    kind: Literal["budget", "hire", "shift", "other"] = "other"
    need_id: str | None = None
    candidate_id: str | None = None


def covers(m: dict, d: dict) -> bool:
    return earnable(d) and m["active"] and key(m) == key(d) and d["options"][d["recommended"]]["cost_eur"] <= m["max_eur"]


def earnable(d: dict) -> bool:
    return bool(d["topic"]) and d["reversible"] and d.get("kind") != "hire"


def key(x: dict) -> tuple[str, str]:
    return x["asked_by"], x["topic"]


async def ask(store: Store, body: Ask) -> dict:
    d = body.model_dump()
    if any(covers(m, d) for m in store.all("mandates")):
        d |= dict(chosen=body.recommended, decided_by="mandat")
        o = body.options[body.recommended]
        await store.add("activities", dict(agent="management", text=f"{body.asked_by} decided alone: {body.topic}, {o.label}", cost_eur=0))
    return await store.add("decisions", d)


async def answered(store: Store, id: str) -> dict | None:
    """Wartet, bis jemand entschieden hat. None, wenn es die Frage nicht (mehr) gibt."""
    queue: asyncio.Queue = asyncio.Queue()
    store.streams.add(queue)
    try:
        while (d := store.get("decisions", id)) and d["chosen"] is None:
            await queue.get()
        return d
    finally:
        store.streams.discard(queue)


def answered_by_human(store: Store) -> dict[tuple[str, str], list[dict]]:
    """Antworten des Menschen je Art Frage, seit zuletzt ein Mandat zurückgenommen wurde."""
    old, out = marked(store), {}
    for d in store.all("decisions"):
        if earnable(d) and d["chosen"] is not None and d["decided_by"] != "mandat" and d["id"] not in old:
            out.setdefault(key(d), []).append(d)
    return out


def answers(store: Store, k: tuple[str, str]) -> list[dict]:
    return answered_by_human(store).get(k, [])


def streak(done: list[dict]) -> list[int]:
    """Die Beträge der Jas in Folge, von der letzten Antwort rückwärts."""
    run = []
    for d in reversed(done):
        if d["chosen"] != d["recommended"]:
            break
        run.insert(0, d["options"][d["chosen"]]["cost_eur"])
    return run[-STREAK:]


async def learn(store: Store, k: tuple[str, str]) -> None:
    """Reicht die Serie, kommt ein Vorschlag. Reißt sie, bevor er angenommen ist, verschwindet er wieder."""
    run, mandate = streak(answers(store, k)), next((m for m in store.all("mandates") if key(m) == k), None)
    if mandate is None and len(run) == STREAK:
        await store.add("mandates", dict(asked_by=k[0], topic=k[1], max_eur=max(run), learned_from=len(run)))
    elif mandate and not mandate["active"] and len(run) < STREAK:
        forget(store, "mandates", [mandate["id"]])


def take_back(store: Store, mandate: dict) -> None:
    mark(store, [d["id"] for d in answers(store, key(mandate))])
    forget(store, "mandates", [mandate["id"]])


def ways(store: Store) -> list[dict]:
    """Für jede Art Frage, wie weit der Agent auf dem Weg zum eigenen Entscheiden ist."""
    decisions, mandates = store.all("decisions"), {key(m): m for m in store.all("mandates")}
    out, human = [], {("gespraech", "hiring"): 0}
    done_by, alone_by = answered_by_human(store), {}
    for d in decisions:
        if d["decided_by"] == "mandat" and d["chosen"] is not None:
            alone_by.setdefault(key(d), []).append(d["options"][d["chosen"]]["cost_eur"])
        if d["kind"] == "hire":
            human[("gespraech", "hiring")] += 1
        elif d["topic"] and not d["reversible"]:
            human[key(d)] = human.get(key(d), 0) + 1
    for k in dict.fromkeys([key(d) for d in decisions if earnable(d)] + list(mandates)):
        human.pop(k, None)
        m, done = mandates.get(k), done_by.get(k, [])
        if m:
            done = [d for d in done if d["at"] <= m["at"]]
        alone = alone_by.get(k, [])
        over = [d["options"][d["recommended"]]["cost_eur"] for d in decisions if m and m["active"] and key(d) == k and d["at"] > m["at"] and not covers(m, d) and earnable(d)]
        state = "asks" if m is None else "alone" if m["active"] else "offered"
        out.append(dict(asked_by=k[0], topic=k[1], state=state, yeses=streak(done), needed=STREAK, max_eur=m and m["max_eur"], mandate_id=m and m["id"], alone_count=len(alone), alone_eur=sum(alone), alone=alone, over=over))
    return out + [dict(asked_by=a, topic=t, state="human", yeses=[], needed=STREAK, max_eur=None, mandate_id=None, alone_count=0, alone_eur=0, alone=[], over=[]) for a, t in human]


def marked(store: Store) -> set[str]:
    store.db.execute("create table if not exists entscheiden_erledigt (id text primary key)")
    return {i for (i,) in store.db.execute("select id from entscheiden_erledigt")}


def mark(store: Store, ids: Iterable[str]) -> None:
    """Merkt sich Antworten, die für keine Serie mehr zählen, und Mandate, die schon einmal galten."""
    marked(store)
    store.db.executemany("insert or ignore into entscheiden_erledigt values (?)", [(i,) for i in ids])
    store.db.commit()


def forget(store: Store, kind: str, ids: list[str]) -> None:
    store.db.executemany("delete from items where id = ?", [(i,) for i in ids])
    store.db.commit()
    nudge(store, kind)


def nudge(store: Store, kind: str) -> None:
    for queue in store.streams:
        queue.put_nowait(kind)


def router(store: Store) -> APIRouter:
    from server.slices import entscheiden_kommendes
    from server.slices import entscheiden_verlauf as verlauf
    from server.slices.entscheiden_demo import Demo

    api, demo = APIRouter(), Demo(store)

    @api.post("/fragen", operation_id="ask_decision", description="Get a decision from the human. If `chosen` is set, a mandate already covers it: carry on. Otherwise wait with wait_for_decision.")
    async def fragen(body: Ask) -> dict:
        if body.recommended >= len(body.options):
            raise HTTPException(422, "recommended zeigt auf keinen Weg")
        return await ask(store, body)

    @api.get("/warten/{id}", operation_id="wait_for_decision", description="Waits up to 50 seconds for the answer. `chosen` is null while nobody has decided: then call it again.")
    async def wait(id: str) -> dict:
        try:
            async with asyncio.timeout(50):
                d = await answered(store, id)
        except TimeoutError:
            d = store.get("decisions", id)
        if d is None:
            raise HTTPException(404, "Entscheidung gibt es nicht")
        return d

    @api.get("/wege", include_in_schema=False)
    async def wege() -> dict:
        return dict(ways=ways(store), demo=demo.running)

    @api.get("/verlauf", include_in_schema=False)
    async def alle() -> list[dict]:
        return verlauf.history(store)

    @api.get("/kommendes", operation_id="what_is_coming", description="What is ahead for hiring: plans someone entered, and examples from the demo data (example=true).")
    async def kommendes() -> list[dict]:
        return entscheiden_kommendes.coming(store)

    @api.post("/rueckgaengig/{id}", include_in_schema=False)
    async def rueckgaengig(id: str) -> dict:
        """Take back one decision: the question is open again."""
        return await verlauf.undo(store, id)

    @api.post("/zuruecknehmen/{id}", include_in_schema=False)
    async def zuruecknehmen(id: str) -> dict:
        """Take back a mandate or decline an offer. What is already decided stays."""
        if mandate := store.get("mandates", id):
            take_back(store, mandate)
        return dict(ok=True)

    @api.post("/demo", include_in_schema=False)
    async def play() -> dict:
        demo.play()
        return dict(ok=True)

    return api


def listener(store: Store):
    from server.slices import entscheiden_verlauf as verlauf

    async def on_change(kind: str, item: dict) -> None:
        if kind == "decisions" and item["chosen"] is not None and (now := store.get("decisions", item["id"])) and now["chosen"] == item["chosen"]:
            verlauf.record(store, item, time.time())
        if kind == "mandates":
            if item["active"]:
                mark(store, [item["id"]])
            elif item["id"] in marked(store) and store.get("mandates", item["id"]):
                take_back(store, item)
        elif kind == "decisions" and item["chosen"] is not None and earnable(item) and item["decided_by"] != "mandat":
            await learn(store, key(item))

    return on_change
