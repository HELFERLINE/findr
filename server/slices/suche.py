"""Search: find and contact people, find competitors in the area.

Starts when a budget is approved. Creates candidates and competitors.
Joins the search modules (suche_*) into one router and one listener.
"""

import sys
from pathlib import Path

from dotenv import load_dotenv
from fastapi import APIRouter

# Keys (XAI_API_KEY, OLOSTEP_API_KEY, ...) aus dem Repo-Root, bevor die suche_*-Teile sie lesen. uvicorn lädt .env nicht selbst.
# In Tests nicht, damit pytest keine echten Calls macht.
if "pytest" not in sys.modules:
    _ROOT = Path(__file__).resolve().parents[2]
    load_dotenv(_ROOT / ".env.local")
    load_dotenv(_ROOT / ".env")

from server.slices import suche_autopilot, suche_sourcing
from server.store import Store

try:
    from server.slices import suche_inbound
except ImportError:
    suche_inbound = None

NAME = "suche"
try:
    from server.slices import suche_brain
except ImportError:
    suche_brain = None

from server.slices import suche_hirn

try:
    from server.slices import suche_channels
except ImportError:
    suche_channels = None

try:
    from server.slices import suche_kaltstart
except ImportError:
    suche_kaltstart = None

try:
    from server.slices import suche_feeds
except ImportError:
    suche_feeds = None

try:
    from server.slices import suche_buero
except ImportError:
    suche_buero = None

try:
    from server.slices import suche_connect
except ImportError:
    suche_connect = None

try:
    from server.slices import suche_demo
except ImportError:
    suche_demo = None

try:
    from server.slices import suche_research
except ImportError:
    suche_research = None

try:
    from server.slices import suche_followup
except ImportError:
    suche_followup = None

try:
    from server.slices import suche_talentmemory
except ImportError:
    suche_talentmemory = None

try:
    from server.slices import suche_email
except ImportError:
    suche_email = None

try:
    from server.slices import suche_capacity
except ImportError:
    suche_capacity = None

try:
    from server.slices import suche_partner
except ImportError:
    suche_partner = None

try:
    from server.slices import suche_outcomes
except ImportError:
    suche_outcomes = None

try:
    from server.slices import suche_onboarding
except ImportError:
    suche_onboarding = None

try:
    from server.slices import suche_automations
except ImportError:
    suche_automations = None

try:
    from server.slices import suche_value
except ImportError:
    suche_value = None

try:
    from server.slices import suche_insights
except ImportError:
    suche_insights = None

try:
    from server.slices import suche_onboarding_wizard
except ImportError:
    suche_onboarding_wizard = None

try:
    from server.slices import suche_sources
except ImportError:
    suche_sources = None

PARTS = [p for p in (suche_sourcing, suche_inbound, suche_autopilot, suche_brain, suche_hirn, suche_channels, suche_kaltstart, suche_buero, suche_connect, suche_feeds, suche_demo, suche_research, suche_talentmemory, suche_email, suche_followup, suche_capacity, suche_partner, suche_outcomes, suche_onboarding, suche_automations, suche_value, suche_insights, suche_onboarding_wizard, suche_sources) if p is not None]


async def startup(store: Store) -> None:
    """Beim Serverstart: jeder Teil mit startup(store) räumt Liegengebliebenes auf."""
    for part in PARTS:
        fn = getattr(part, "startup", None)
        if fn is not None:
            try:
                await fn(store)
            except Exception as e:  # noqa: BLE001
                print(f"[suche] startup {part.__name__}: {e!r}")


def router(store: Store) -> APIRouter:
    """Eigene Endpunkte, unter /api/suche."""
    api = APIRouter()
    for part in PARTS:
        api.include_router(part.router(store))
    return api


def listener(store: Store):
    listeners = [part.listener(store) for part in PARTS]

    async def on_change(kind: str, item: dict) -> None:
        """Läuft nach jeder Änderung an irgendeinem Objekt."""
        for listen in listeners:
            try:
                await listen(kind, item)
            except Exception as e:  # noqa: BLE001
                if kind == "activities":  # sonst meldet sich ein Fehler endlos selbst
                    print(f"[suche] Listener-Fehler bei activities: {e!r}")
                    continue
                await store.add("activities", dict(agent="suche", text=f"Search stopped at {kind}: {type(e).__name__}: {str(e)[:120]}", cost_eur=0))

    return on_change
