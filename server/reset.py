"""Back to the start without a restart: cancel running work, delete the data, create the example data again."""

import asyncio
from collections.abc import Callable
from pathlib import Path

from server import seed
from server.models import KINDS
from server.slices import suche_autopilot, suche_channels, suche_connect, suche_demo, suche_followup, suche_hirn, suche_sourcing, suche_talentmemory
from server.store import Listener, Store

HERE = str(Path(__file__).parent)
MEMORY = [suche_sourcing.running, suche_sourcing.handled, suche_sourcing.sent, suche_sourcing.handled_pairs, suche_sourcing.ours,
          suche_autopilot.state, suche_autopilot.handled, suche_channels.running, suche_hirn._busy, suche_connect._busy, suche_talentmemory._seeded]


async def start_over(store: Store, listeners: Callable[[], list[Listener]]) -> None:
    """`listeners` baut die Listener neu, weil sie sich merken, was sie schon bearbeitet haben."""
    work = [t for t in asyncio.all_tasks() if t is not asyncio.current_task() and (code := getattr(t.get_coro(), "cr_code", None)) and code.co_filename.startswith(HERE)]
    for task in work:
        task.cancel()
    await asyncio.gather(*work, return_exceptions=True)
    for memory in MEMORY:
        memory.clear()
    suche_demo.state.update(running=False, steps=[], step=None, started_at=None, error="", task=None)
    suche_followup.state.update(task=None, busy=False, actions=[], last=None, asked={}, emails=set())
    for (table,) in store.db.execute("select name from sqlite_master where type = 'table' and name not like 'sqlite_%'").fetchall():
        store.db.execute(f'delete from "{table}"')
    store.db.commit()
    store.listeners[:] = listeners()
    await seed.fill(store)
    for queue in store.streams:
        for kind in KINDS:
            queue.put_nowait(kind)
