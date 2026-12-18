"""Demo of the Decisions page: an invented agent asks about job ads until it may do the small ones alone."""

import asyncio
from itertools import cycle

from server.models import Option
from server.slices import entscheiden
from server.store import Store

AGENT, TOPIC = "Ad agent (demo)", "Job ads"
EARN = [
    (180, "Put the rider ad on FastJobs for a week?", "The old ad ran out and evening shifts in Singapore are still open.", "FastJobs, 7 days"),
    (450, "Put the rider ad on JobStreet for a month?", "Few applications came from Tanjong Pagar and Bugis this week.", "JobStreet, 30 days"),
    (320, "Show the rider ad to students in Singapore?", "Term starts soon and students look for evening shifts.", "Social media, 14 days"),
]
WITHIN = (390, "Renew the rider ad for weekend shifts?", "Weekend shifts are the hardest to fill.", "FastJobs, 14 days")
ABOVE = (1900, "Book the front page for the rider ad?", "It would reach all of Singapore at once.", "Front page, 30 days")


class Demo:
    def __init__(self, store: Store):
        self.store, self.task = store, None

    @property
    def running(self) -> bool:
        return self.task is not None and not self.task.done()

    def play(self) -> None:
        if self.task:
            self.task.cancel()
        mine = lambda kind: [x["id"] for x in self.store.all(kind) if x["asked_by"] == AGENT]
        for kind in ("mandates", "decisions"):
            entscheiden.forget(self.store, kind, mine(kind))
        self.task = asyncio.create_task(self.run())
        self.task.add_done_callback(lambda _: entscheiden.nudge(self.store, "mandates"))

    async def run(self) -> None:
        """Die Pausen sind für das Publikum, sonst wartet der Agent nur auf Antworten."""
        script = cycle(EARN)
        while not await self.mandate():
            d = await self.ask(*next(script))
            await entscheiden.answered(self.store, d["id"])
            await entscheiden.learn(self.store, (AGENT, TOPIC))
            await asyncio.sleep(0.7)
        await asyncio.sleep(1.5)
        await self.ask(*WITHIN)
        await asyncio.sleep(6)
        d = await self.ask(*ABOVE)
        await entscheiden.answered(self.store, d["id"])

    async def mandate(self) -> bool:
        """Wartet, solange der Vorschlag offen ist: True, wenn er angenommen wurde."""
        queue: asyncio.Queue = asyncio.Queue()
        self.store.streams.add(queue)
        try:
            while m := next((m for m in self.store.all("mandates") if m["asked_by"] == AGENT), None):
                if m["active"]:
                    return True
                await queue.get()
            return False
        finally:
            self.store.streams.discard(queue)

    async def ask(self, eur: int, question: str, reason: str, where: str) -> dict:
        return await entscheiden.ask(self.store, entscheiden.Ask(
            asked_by=AGENT, topic=TOPIC, question=question, reason=f"{reason} (Invented for the demo.)",
            options=[Option(label="Place the ad", cost_eur=eur, weeks=0, detail=where), Option(label="Don't place it", cost_eur=0, weeks=0, detail="Nothing is spent")],
        ))
