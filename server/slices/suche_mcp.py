"""Curated MCP server for the search, mounted at /mcp/suche/. About 10 clear tools instead of the 118 under /mcp/.

Every tool returns compact JSON. Built on the same store and functions as the REST API.
    app = suche_mcp.http_app(store)   # Starlette app; main.py mounts it and runs app.lifespan
"""

import inspect
from collections import Counter
from typing import Annotated, Literal

from fastmcp import FastMCP
from pydantic import Field

from server.store import Store

INSTRUCTIONS = (
    "Findr search: AI agents find field-service staff (riders, couriers, installers, paramedics). "
    "Start with get_briefing for a region and role. start_cold_start sets up a whole case from one sentence. "
    "find_talent and give_instruction hand work to the search agents, which run in the background; read results later "
    "with get_candidates, get_talent_pools and get_data_coverage. Money above the standing budget always needs a human."
)


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


async def _maybe(value):
    return await value if inspect.isawaitable(value) else value


def _short(item: dict, keys: tuple[str, ...]) -> dict:
    return {k: item.get(k) for k in keys if item.get(k) not in (None, "", [], {})}


def build(store: Store) -> FastMCP:
    mcp = FastMCP("Findr search", instructions=INSTRUCTIONS)

    @mcp.tool
    def get_briefing(region: Annotated[str, Field(description="Region, e.g. Singapore")] = "Singapore",
                     role: Annotated[str, Field(description="Role, e.g. Food-Rider; empty = the region's main role")] = "") -> dict:
        """Everything the system knows about one hiring case: need, company, market signals, competitors, funnel, budget, running missions. Call this first."""
        hirn = _mod("suche_hirn")
        if hirn is None:
            return {"error": "briefing not available"}
        b = hirn.briefing(store, region, role)
        return {"region": b.get("region"), "role": b.get("role"), "briefing": (b.get("markdown") or "")[:6000]}

    @mcp.tool
    async def start_cold_start(text: Annotated[str, Field(description="One sentence, e.g. 'Delivery service in Singapore needs 20 riders for evenings from January'")],
                               website: Annotated[str, Field(description="Optional company website to read")] = "") -> dict:
        """Set up a complete hiring case from one sentence: profile, company, need, market signals, feasibility, then the search starts. Runs in the background."""
        ks = _mod("suche_kaltstart")
        if ks is None:
            return {"error": "cold start not available"}
        k = await ks.kickoff(store, text, website)
        return {"cold_start_id": k["id"], "status": k["status"], "steps": [s["label"] for s in k.get("steps", [])],
                "next": "Poll get_briefing or get_candidates in a minute."}

    @mcp.tool
    async def find_talent(region: Annotated[str, Field(description="Region, e.g. Singapore")],
                          role: Annotated[str, Field(description="Role, e.g. Food-Rider")],
                          goal: Annotated[str, Field(description="Optional extra goal, e.g. 'near the universities, evening shifts'")] = "") -> dict:
        """Send the sourcer agent to find people and talent pools for a role in a region. Runs in the background within the standing budget."""
        hirn = _mod("suche_hirn")
        if hirn is None:
            return {"error": "agents not available"}
        m = await hirn.add_mission(store, "sourcer", region, role, goal=f"Find {role} in {region}" + (f": {goal}" if goal else ""),
                                   instructions=goal, source="mcp")
        return {"mission_id": m["id"], "agent": "sourcer", "status": m["status"], "budget_eur": m["budget_eur"]}

    @mcp.tool
    def get_talent_pools(region: Annotated[str, Field(description="Optional region filter")] = "") -> dict:
        """Places where suitable people are (unis, clubs, groups, job boards) with reach and how to reach them."""
        pools = [p for p in store.all("pools") if not region or region.lower() in (p.get("region") or "").lower()]
        return {"count": len(pools), "pools": [_short(p, ("name", "kind", "place", "reach_estimate", "how_to_reach", "status", "url")) for p in pools[-25:]]}

    @mcp.tool
    def get_candidates(stage: Annotated[Literal["", "found", "invited", "interviewed", "hired", "rejected"], Field(description="Optional stage filter")] = "",
                       region: Annotated[str, Field(description="Optional region filter")] = "") -> dict:
        """People the search found, with source, reason and stage."""
        people = [c for c in store.all("candidates") if (not stage or c["stage"] == stage) and (not region or region.lower() in c["region"].lower())]
        return {"count": len(people), "by_stage": dict(Counter(c["stage"] for c in people)),
                "candidates": [_short(c, ("id", "name", "role", "region", "source", "why", "stage")) for c in people[-25:]]}

    @mcp.tool
    async def refresh_market_data(region: Annotated[str, Field(description="Region, e.g. Singapore")] = "Singapore",
                                  role: Annotated[str, Field(description="Role, e.g. Food-Rider")] = "Food-Rider") -> dict:
        """Fetch fresh market, job-market and public signals (demand, wages, who is hiring, population). Costs a few cents from the standing budget."""
        inbound = _mod("suche_inbound")
        if inbound is None:
            return {"error": "market data not available"}
        r = await inbound.refresh(store, region, role)
        s = inbound.summary(store, region, role)
        return {"refresh": {k: v for k, v in r.items() if not isinstance(v, list)}, "summary": s.get("text", "")}

    @mcp.tool
    async def get_data_coverage(region: Annotated[str, Field(description="Optional region filter")] = "") -> dict:
        """Which data the agents have: signals by kind and source, connected data sources and their status, and what is missing."""
        feeds = _mod("suche_feeds")
        if feeds is not None and hasattr(feeds, "coverage"):
            try:
                fn = feeds.coverage
                return await _maybe(fn(store, region) if "region" in inspect.signature(fn).parameters else fn(store))
            except Exception as e:  # noqa: BLE001
                print(f"[suche_mcp] feeds.coverage: {e!r}")
        sigs = [s for s in store.all("signals") if not region or not s["region"] or region.lower() in s["region"].lower()]
        kinds = Counter(s["kind"] for s in sigs)
        missing = [k for k in ("company", "market", "jobs", "public") if not kinds.get(k)]
        return {"signals": len(sigs), "by_kind": dict(kinds), "top_sources": dict(Counter(s["source"] for s in sigs).most_common(8)),
                "connections": [_short(c, ("id", "kind", "name", "status", "note")) for c in store.all("connections")],
                "missing": missing}

    @mcp.tool
    async def get_demand_drivers(region: Annotated[str, Field(description="Region, e.g. Singapore")] = "Singapore",
                                 role: Annotated[str, Field(description="Role, e.g. Food-Rider")] = "") -> dict:
        """What drives demand for this role in the region (events, seasons, market growth, competitors hiring)."""
        research = _mod("suche_research")
        for name in ("demand_drivers", "drivers", "get_demand_drivers"):
            if research is not None and hasattr(research, name):
                try:
                    return await _maybe(getattr(research, name)(store, region, role))
                except Exception as e:  # noqa: BLE001
                    print(f"[suche_mcp] research.{name}: {e!r}")
        sigs = [s for s in store.all("signals") if s["kind"] in ("market", "jobs") and (not s["region"] or region.lower() in s["region"].lower())]
        comps = [c for c in store.all("competitors") if region.lower() in (c.get("region") or "").lower()]
        return {"source": "signals", "drivers": [_short(s, ("source", "metric", "value", "period", "note")) for s in sigs[-12:]],
                "competitors_hiring": [_short(c, ("name", "note")) for c in comps[-8:]]}

    @mcp.tool
    async def connect_data_source(kind: Annotated[Literal["database", "mcp", "notion", "sheet"], Field(description="database (read-only SQL URL), mcp (server URL), notion, sheet (CSV/Sheet URL)")],
                                  config: Annotated[dict, Field(description="e.g. {\"url\": \"sqlite:///demo/company.sqlite\"} or {\"database_id\": \"...\"}")],
                                  name: Annotated[str, Field(description="Display name")] = "",
                                  secret: Annotated[str, Field(description="Token or password, stored server-side only")] = "",
                                  region: Annotated[str, Field(description="Region the data is about")] = "") -> dict:
        """Plug in a company data source. It is tested at once; the agent then reads it read-only and turns it into signals."""
        connect = _mod("suche_connect")
        if connect is None:
            return {"error": "connect not available"}
        c = await connect.connect(store, kind, name or kind, config, secret, region)
        return _short(c, ("id", "kind", "name", "status", "note", "tools"))

    @mcp.tool
    async def give_instruction(agent: Annotated[Literal["chef", "scout", "sourcer", "pruefer", "kanal"], Field(description="chef = Search Lead (plans a round), scout = market data, sourcer = people and pools, pruefer = reviewer, kanal = channels and ads")],
                               text: Annotated[str, Field(description="What the agent should do, in plain words")],
                               region: Annotated[str, Field(description="Region, e.g. Singapore")] = "Singapore",
                               role: Annotated[str, Field(description="Optional role")] = "") -> dict:
        """Give a search agent a mission. It runs right away in the background within the standing budget."""
        hirn = _mod("suche_hirn")
        if hirn is None:
            return {"error": "agents not available"}
        m = await hirn.add_mission(store, agent, region, role, goal=text[:120], instructions=text, source="mcp")
        return _short(m, ("id", "agent", "region", "role", "goal", "status", "budget_eur"))

    return mcp


def http_app(store: Store):
    return build(store).http_app(path="/")
