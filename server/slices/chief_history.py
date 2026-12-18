"""Chief Agent history: the operator chat and the board's Agent 1on1 survive leaving the page.

Every line is a `chief_messages` object (audience, role, text, conversation_id). Each audience has one current
conversation, the one started last; `POST /new` starts a fresh one. `management.chat` records its turns here itself.
"""

import time
import uuid
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from server.store import Store

NAME = "chief"
Audience = Literal["operator", "board"]


def _table(store: Store) -> None:
    store.db.execute("create table if not exists chief_conversations (id text primary key, audience text, at real)")


def current(store: Store, audience: str) -> str:
    """The conversation this audience is in; starts one if there is none."""
    _table(store)
    row = store.db.execute("select id from chief_conversations where audience = ? order by at desc limit 1", (audience,)).fetchone()
    return row[0] if row else start(store, audience)


def start(store: Store, audience: str) -> str:
    _table(store)
    id = uuid.uuid4().hex[:8]
    store.db.execute("insert into chief_conversations values (?, ?, ?)", (id, audience, time.time()))
    store.db.commit()
    return id


def history(store: Store, audience: str, conversation_id: str | None = None) -> list[dict]:
    cid = conversation_id or current(store, audience)
    return [m for m in store.all("chief_messages") if m["audience"] == audience and m["conversation_id"] == cid]


async def record(store: Store, audience: str, role: str, text: str, done: list[str] | None = None) -> dict:
    return await store.add("chief_messages", dict(audience=audience, role=role, text=text, done=done or [], conversation_id=current(store, audience)))


class Line(BaseModel):
    """One line to add to the current conversation, e.g. from a voice client that talks to the Chief Agent elsewhere."""

    audience: Audience = "board"
    role: Literal["user", "assistant"]
    text: str
    done: list[str] = []


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/history", operation_id="chief_history", description="The current conversation with the Chief Agent for one audience (operator or board), oldest first.")
    async def get_history(audience: Audience = "board") -> dict:
        cid = current(store, audience)
        return {"conversation_id": cid, "messages": history(store, audience, cid)}

    @api.post("/history", operation_id="add_chief_history", description=Line.__doc__)
    async def add(body: Line) -> dict:
        return await record(store, body.audience, body.role, body.text, body.done)

    @api.post("/history/new", operation_id="new_chief_conversation", description="Start a new conversation with the Chief Agent; the old one stays stored.")
    async def new(audience: Audience = "board") -> dict:
        return {"conversation_id": start(store, audience), "messages": []}

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        pass

    return on_change
