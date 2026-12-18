"""One SQLite store for all objects from models.py that announces every change."""

import asyncio
import json
import sqlite3
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from typing import NamedTuple

from server.models import KINDS

# Die Änderung, auf die gerade reagiert wird. Jeder Task, den ein Listener startet, erbt sie, auch über mehrere Schritte.
CAUSE: ContextVar[tuple[str, str] | None] = ContextVar("cause", default=None)

# Die Felder, deren Wechsel ein Schritt in der Spur einer Entscheidung ist. Andere Arten stehen dort nur mit ihrem Anlegen.
STATE = {"decisions": "chosen", "candidates": "stage", "interviews": "status", "missions": "status", "mandates": "active", "channels": "status", "pools": "status", "budgets": "monthly_eur", "onboardings": "status", "needs": "required available"}

Listener = Callable[[str, dict], Awaitable[None]]


class Change(NamedTuple):
    """Ein Objekt, wie es jetzt ist."""

    kind: str
    id: str
    json: str


def as_json(id: str, at: float, body: str) -> str:
    return f'{{"id": {json.dumps(id)}, "at": {json.dumps(at)}, {body[1:]}'


def as_events(batch: list[Change | str]) -> str:
    """Änderungen als Server-Sent Events: je Art eine Nachricht mit ihrem Namen, dazu ein Ereignis `changes` mit den Objekten selbst.

    Ein bloßer Name im Stapel heißt: in dieser Art wurde auch gelöscht, die Liste muss neu geladen werden.
    """
    reload = {c for c in batch if isinstance(c, str)}
    items = {(c.kind, c.id): c for c in batch if isinstance(c, Change) and c.kind not in reload}
    kinds = dict.fromkeys(c if isinstance(c, str) else c.kind for c in batch)
    objects = ", ".join(f'{{"kind": {json.dumps(c.kind)}, "item": {c.json}}}' for c in items.values())
    return "".join(f"data: {kind}\n\n" for kind in kinds) + f'event: changes\ndata: {{"reload": {json.dumps(sorted(reload))}, "items": [{objects}]}}\n\n'


def state_of(kind: str, item: dict) -> str | None:
    """Der Stand eines Objekts in der Spur, als JSON: ein Wert, oder bei mehreren Feldern eine Liste."""
    values = [item.get(field) for field in STATE.get(kind, "").split()]
    return json.dumps(values[0] if len(values) == 1 else values) if values else None


class Store:
    def __init__(self, path: str):
        # no statement cache: two threads asking the same question would share one statement and read each other's rows
        self.db = sqlite3.connect(path, check_same_thread=False, cached_statements=0)
        # a commit then no longer waits for the disk (https://sqlite.org/wal.html); only a power cut can lose the last ones
        self.db.execute("pragma journal_mode = wal")
        self.db.execute("pragma synchronous = normal")
        self.db.execute("create table if not exists items (kind text, id text primary key, at real, body text)")
        self.db.execute("create index if not exists items_by_kind on items (kind, at)")
        self.db.execute("create table if not exists spur (at real, kind text, id text, state text, cause_kind text, cause_id text)")
        self.listeners: list[Listener] = []
        self.streams: set[asyncio.Queue[Change | str]] = set()
        self.running: set[asyncio.Task] = set()

    def all(self, kind: str) -> list[dict]:
        rows = self.db.execute("select id, at, body from items where kind = ? order by at", (kind,))
        return [{"id": i, "at": at, **json.loads(body)} for i, at, body in rows]

    def get(self, kind: str, id: str) -> dict | None:
        row = self.db.execute("select at, body from items where id = ? and kind = ?", (id, kind)).fetchone()
        return {"id": id, "at": row[0], **json.loads(row[1])} if row else None

    def all_json(self, kind: str) -> str:
        """Dasselbe wie `all`, als JSON-Text und ohne jede Zeile zu lesen und wieder zu schreiben."""
        rows = self.db.execute("select id, at, body from items where kind = ? order by at", (kind,))
        return f"[{','.join(as_json(*row) for row in rows)}]"

    async def add(self, kind: str, body: dict) -> dict:
        item = {"id": uuid.uuid4().hex[:8], "at": time.time(), **KINDS[kind](**body).model_dump()}
        return await self._save(kind, item)

    async def update(self, kind: str, id: str, changes: dict) -> dict:
        old = self.get(kind, id)
        if old is None:
            raise KeyError(id)
        return await self._save(kind, {"id": id, "at": old["at"], **KINDS[kind](**{**old, **changes}).model_dump()})

    async def _save(self, kind: str, item: dict) -> dict:
        body = json.dumps({k: v for k, v in item.items() if k not in ("id", "at")})
        old = self.db.execute("select body from items where id = ?", (item["id"],)).fetchone()
        state = state_of(kind, item)
        if old is None or state != state_of(kind, json.loads(old[0])):
            self.db.execute("insert into spur values (?, ?, ?, ?, ?, ?)", (time.time(), kind, item["id"], state, *(CAUSE.get() or (None, None))))
        self.db.execute("insert or replace into items values (?, ?, ?, ?)", (kind, item["id"], item["at"], body))
        self.db.commit()
        change = Change(kind, item["id"], as_json(item["id"], item["at"], body))
        for queue in self.streams:
            queue.put_nowait(change)
        before = CAUSE.set((kind, item["id"]))
        for listener in self.listeners:
            task = asyncio.create_task(listener(kind, item))
            self.running.add(task)
            task.add_done_callback(self.running.discard)
        CAUSE.reset(before)
        return item
