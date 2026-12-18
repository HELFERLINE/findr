"""Autopilot per region: the search carries on by itself while there is standing budget.

Each round the Search Lead (suche_hirn) reads the briefing and hands out 1-3 missions, which run one after another.
Off when the server starts. At most one round at a time per region, with a cap per hour.
"""

import asyncio
import re
import os
import time

from fastapi import APIRouter
from pydantic import BaseModel

from server.slices import suche_hirn as hirn
from server.slices import suche_sourcing as sourcing
from server.store import Store

INTERVAL = float(os.environ.get("AUTOPILOT_INTERVAL_S", "45"))
MAX_PER_HOUR = int(os.environ.get("AUTOPILOT_MAX_PER_HOUR", "30"))
MIN_LEFT_EUR = 0.5
TOPUP_EUR = 100
state: dict[str, dict] = {}
AUTOPILOT_QUESTION = re.compile(r"^(?:Dauerbudget|Standing budget) (.+) (?:ist aufgebraucht\. Autopilot|is used up\. Keep the autopilot)")
handled: set[str] = set()


def _inbound():
    try:
        from server.slices import suche_inbound
    except ImportError:
        return None
    return suche_inbound


def _state(region: str) -> dict:
    return state.setdefault(region, dict(region=region, on=False, busy=False, next_at=None, last=None, rounds=[], task=None, history=[]))


def regions(store: Store) -> list[str]:
    found = [n["region"] for n in store.all("needs")] + [b["region"] for b in store.all("budgets")]
    return list(dict.fromkeys(r for r in found if r))


def _public(s: dict) -> dict:
    now = time.time()
    return dict(
        region=s["region"], on=s["on"], busy=s["busy"], last=s["last"],
        next_in=None if not s["on"] or s["next_at"] is None else max(0, round(s["next_at"] - now)),
        rounds_last_hour=sum(1 for t in s["rounds"] if now - t < 3600), max_per_hour=MAX_PER_HOUR, interval_s=INTERVAL,
    )


# --- Ausführen: eine Runde = Chef plant, Missionen laufen nacheinander (suche_hirn) ------------------


async def _left(store: Store, region: str) -> float | None:
    inbound = _inbound()
    if inbound is None:
        return None
    budget = await inbound.ensure_budget(store, region)
    return None if budget is None else budget["monthly_eur"] - budget["spent_eur"]


async def ask(store: Store, d: dict) -> dict:
    """Frage ans Management über entscheiden.py, damit Mandate gelten."""
    from server.slices import entscheiden

    return await entscheiden.ask(store, entscheiden.Ask(**d))


async def pause_for_budget(store: Store, region: str, left: float) -> None:
    s = _state(region)
    s["on"], s["next_at"] = False, None
    s["last"] = dict(action="pause", label="Paused", why=f"Standing budget {region} is almost used up (€{left:.2f} left). Waiting for your approval.", at=time.time())
    question = f"Standing budget {region} is used up. Keep the autopilot running?"
    mine = any(d["chosen"] is None and (m := AUTOPILOT_QUESTION.match(d["question"])) and m.group(1) == region for d in store.all("decisions"))
    if mine or sourcing.budget_question_open(store, region):
        await sourcing._activity(store, f"Autopilot {region} paused: standing budget used up, question to management already waiting")
        return
    await ask(store, dict(
        kind="budget", question=question, asked_by="suche", topic="standing budget", recommended=0, reversible=True,
        reason="The autopilot has used this month's standing budget for the region and has stopped. Without approval it spends nothing more.",
        options=[dict(label=f"Add €{TOPUP_EUR}", cost_eur=TOPUP_EUR, weeks=0, detail="Autopilot continues right away"),
                 dict(label="Wait until next month", cost_eur=0, weeks=0, detail="Autopilot stays off")],
    ))
    await sourcing._activity(store, f"Autopilot {region} paused: standing budget used up, asked management")


async def round_(store: Store, region: str) -> None:
    s = _state(region)
    if s["busy"]:
        return
    now = time.time()
    s["rounds"] = [t for t in s["rounds"] if now - t < 3600]
    if len(s["rounds"]) >= MAX_PER_HOUR:
        s["last"] = dict(action="pause", label="Paused", why=f"Limit of {MAX_PER_HOUR} rounds per hour reached.", at=now)
        return
    s["busy"] = True
    try:
        left = await _left(store, region)
        if left is not None and left < MIN_LEFT_EUR:
            await pause_for_budget(store, region, left)
            return
        result = await hirn.runde(store, region)
        if result.get("skipped"):
            return
        missions = result["missions"]
        action = "pause" if not missions else "missionen"
        label = "Paused" if not missions else ", ".join(f"{m['agent']}: {m['status']}" for m in missions)
        s["last"] = dict(action=action, label=label, why=result["why"], at=time.time())
        if missions or result.get("cost_eur"):
            s["rounds"].append(now)
        s["history"] = (s["history"] + [dict(action=action, at=time.time())])[-20:]
    except Exception as e:  # noqa: BLE001
        await sourcing._activity(store, f"Autopilot {region}: error in round ({type(e).__name__}), next round runs anyway")
    finally:
        s["busy"] = False


async def loop(store: Store, region: str) -> None:
    s = _state(region)
    while s["on"]:
        s["next_at"] = time.time() + INTERVAL
        await round_(store, region)
        if not s["on"]:
            break
        s["next_at"] = max(s["next_at"], time.time() + 1)
        await asyncio.sleep(max(0, s["next_at"] - time.time()))
    s["next_at"] = None


def switch(store: Store, region: str, on: bool) -> dict:
    s = _state(region)
    if on and not s["on"]:
        s["on"] = True
        if s["task"] is None or s["task"].done():
            s["task"] = asyncio.create_task(loop(store, region))
            store.running.add(s["task"])
            s["task"].add_done_callback(store.running.discard)
    elif not on and s["on"]:
        s["on"] = False
        if s["task"] is not None and not s["busy"]:
            s["task"].cancel()
        s["next_at"] = None
    return _public(s)


class SwitchBody(BaseModel):
    region: str
    on: bool


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/autopilot", operation_id="suche_autopilot_status", description="Autopilot per region: on/off, next round, last decision.")
    async def status() -> list[dict]:
        return [_public(_state(r)) for r in regions(store)]

    @api.post("/autopilot", operation_id="suche_autopilot_switch", description="Switch the autopilot of a region on or off.")
    async def set_(body: SwitchBody) -> dict:
        changed = _state(body.region)["on"] != body.on
        result = switch(store, body.region, body.on)
        if changed:
            await sourcing._activity(store, f"Autopilot {body.region} {'switched on' if body.on else 'switched off'}")
        return result

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        if kind != "decisions" or item.get("chosen") is None or item["id"] in handled:
            return
        match = AUTOPILOT_QUESTION.match(item.get("question", ""))
        if not match:
            return
        handled.add(item["id"])
        region = match.group(1)
        option = item["options"][item["chosen"]]
        if option["cost_eur"] <= 0:
            await sourcing._activity(store, f"Autopilot {region} stays off: {option['label']}")
            return
        await sourcing.topup(store, region, option["cost_eur"])
        await sourcing._activity(store, f"Autopilot {region}: €{option['cost_eur']} approved, running again")
        switch(store, region, True)

    return on_change
