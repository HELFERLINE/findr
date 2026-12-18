"""Expansion: where Findr is live, launching and planned, under /api/management/expansion.

`data/expansion/world.json` holds countries, cities, launch plans and revenue. People and open roles are not in it:
they are counted in the store by `server.numbers`, per city, so this page adds up to the same totals as every other.
Plans, budgets and forecasts in the store go on top; a place the file does not know becomes a new market.
"""

import copy
import json
import time
from functools import cache
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server import numbers
from server.slices.management import Own, place
from server.store import Store

NAME = "management"
SEED = Path(__file__).resolve().parents[2] / "data" / "expansion" / "world.json"

# German and local spellings people type, to the seed's city names.
ALIAS = {"wien": "vienna", "münchen": "munich", "zürich": "zurich", "köln": "cologne", "prag": "prague", "genf": "geneva", "rom": "rome",
         "mailand": "milan", "warschau": "warsaw", "krakau": "kraków", "pressburg": "bratislava", "laibach": "ljubljana", "agram": "zagreb"}
STAGE = {"found": "sourced", "invited": "screening", "interviewed": "interview", "hired": "hired", "rejected": "rejected"}


@cache
def seed() -> dict:
    return json.loads(SEED.read_text())


def town_of(region: str) -> str:
    """The city of a district: "Singapore-Bugis" is Singapore, "Baden-Baden" stays, because only known cities are cut."""
    known = {key(m["city"]): m["city"] for c in seed()["countries"] for m in c["markets"]}
    return known.get(key(region)) or known.get(key(region.split("-")[0])) or region


def key(city: str) -> str:
    k = city.strip().lower()
    return ALIAS.get(k, k)


class PlanMarket(BaseModel):
    """Plan a market: becomes a `plan` (the forecast turns it into a need and a budget question), optionally a Search cold start."""

    country: str
    city: str
    role: str = "Food rider"
    start: str = ""
    budget: int = 0
    kaltstart: bool = False


def build(store: Store, own: Own) -> dict:
    data = copy.deepcopy(seed())
    countries = {c["code"]: c for c in data["countries"]}
    by_name = {c["name"].lower(): c for c in data["countries"]}
    markets = {key(m["city"]): m for c in data["countries"] for m in c["markets"]}
    for c in data["countries"]:
        c["source"], c["live"] = "seed", []
        for m in c["markets"]:
            m["source"], m["live"] = "seed", []
            m.update(candidates=0, hired=0, open_roles=0)
    known = {key(x["city"]): x for x in own.all("expansion_markets")}

    def market(region: str) -> dict | None:
        """The market for a region, made if a real object names a place the seed does not know."""
        k = key(region)
        if not k:
            return None
        if k in markets:
            return markets[k]
        hint = known.get(k)
        country = countries.get(hint["country"]) if hint else by_name.get(place(region)[0].lower())
        if not country:
            return None
        m = {"id": f"{country['code']}-live-{len(country['markets'])}", "country": country["code"], "city": region.strip().title(),
             "ll": (hint or {}).get("ll") or (country["markets"][0]["ll"] if country["markets"] else [48.2, 16.37]), "status": "planned", "progress": 0,
             "milestones": [], "open_roles": 0, "hired": 0, "candidates": 0, "source": "live", "live": ["market"]}
        country["markets"].append(m)
        markets[k] = m
        return m

    def mark(m: dict, **fields) -> None:
        m.update(fields)
        m["source"] = "live"
        m["live"] = sorted(set(m["live"]) | set(fields))

    for region, row in numbers.by_place(store, lambda r: town_of(r)).items():
        if m := market(region):
            mark(m, open_roles=row["missing"], candidates=row["candidates"], hired=row["hired"])
    needs = {n["id"]: n for n in store.all("needs")}
    for n in needs.values():  # a place that is not open yet opens when its people are needed
        if m := market(town_of(n["region"])):
            m["milestones"] = [{**x, "date": n["start"][:10]} if x["name"] == "Go-live" and not x["done"] and n["start"] else x for x in m["milestones"]]
    data["candidates"] = [
        {"id": c["id"], "name": c["name"], "role": c["role"], "country": m["country"], "market": m["city"], "stage": STAGE.get(c["stage"], "sourced"),
         "date": time.strftime("%Y-%m-%d", time.localtime(c["at"])), "score": c.get("score") or 0, "source": "live"}
        for c in store.all("candidates") if (m := market(town_of(numbers.region_of(c, needs))))]
    for p in store.all("plans"):
        if (m := market(p["region"])) is not None:
            fields: dict = {"plan": p["text"]}
            if m["status"] in ("evaluating", "not_planned"):
                fields["status"] = "planned"
            if p.get("start"):
                fields["milestones"] = [x for x in m["milestones"] if x["name"] != "Go-live"] + [{"name": "Go-live", "date": p["start"][:10], "done": False}]
            mark(m, **fields)
    for f in store.all("forecasts"):
        if m := market(f["region"]):
            mark(m, jobs_per_week=f["jobs_per_week"])
    for b in store.all("budgets"):
        if m := market(b["region"]):
            mark(m, monthly_budget_eur=b["monthly_eur"], spent_eur=b.get("spent_eur", 0))

    for c in data["countries"]:
        live = [m for m in c["markets"] if m["source"] == "live"]
        for k in ("candidates", "hired", "open_roles"):
            c[k] = sum(m[k] for m in c["markets"])
        if not live:
            continue
        if c["status"] in ("evaluating", "not_planned") and any("plan" in m for m in live):
            c["status"] = "planned"
        c["source"], c["live"] = "live", sorted({f for m in live for f in m["live"]} & {"candidates", "hired", "open_roles", "status", "plan"} | {"markets"})
        plan = next((p for p in data["plans"] if p["country"] == c["code"]), None)
        monthly = sum(m.get("monthly_budget_eur", 0) for m in live)
        if plan is not None and monthly:
            plan["monthly_budget_eur"], plan["source"] = monthly, "live"
    data["live"] = {"markets": sum(m["source"] == "live" for c in data["countries"] for m in c["markets"]),
                    "candidates": sum(x["source"] == "live" for x in data["candidates"])}
    return data


def router(store: Store) -> APIRouter:
    api, own = APIRouter(), Own(store)

    @api.get("/expansion", operation_id="expansion_overview",
             description="Countries, markets, candidates and expansion plans across Europe. Seed data with live needs, candidates, plans, forecasts and budgets on top; every live value says source=live.")
    async def expansion() -> dict:
        return build(store, own)

    @api.post("/expansion/plan", operation_id="plan_market", description=PlanMarket.__doc__)
    async def plan_market(body: PlanMarket) -> dict:
        country = next((c for c in seed()["countries"] if body.country.strip().lower() in (c["code"].lower(), c["name"].lower())), None)
        if not country or not body.city.strip():
            raise HTTPException(400, "Name a country (code or name) from the map and a city")
        city = body.city.strip()
        hit = next((m for m in country["markets"] if key(m["city"]) == key(city)), None)
        if not hit:
            own.save("expansion_markets", {"city": city, "country": country["code"], "ll": country["markets"][0]["ll"] if country["markets"] else None})
        text = f"Launch {body.role} in {city}, {country['name']}" + (f" from {body.start}" if body.start else "") + (f", budget €{body.budget:,}" if body.budget else "")
        plan = await store.add("plans", dict(text=text, region=city, role=body.role, start=body.start))
        if body.budget:
            await store.add("budgets", dict(region=city, monthly_eur=body.budget, month=time.strftime("%Y-%m"), note="Expansion plan"))
        out: dict = {"plan": plan}
        if body.kaltstart:
            from server.slices import suche_kaltstart

            out["kaltstart"] = await suche_kaltstart.kickoff(store, text)
        return out

    return api


def listener(store: Store):
    own = Own(store)

    async def on_change(kind: str, item: dict) -> None:
        """A hired person joins the team at once, so missing falls with hired. The forecast writes the same number a moment later."""
        if kind != "candidates" or item["stage"] != "hired" or any(h["candidate"] == item["id"] for h in own.all("joined")):
            return
        need = store.get("needs", item["need_id"] or "")
        if need:
            own.save("joined", {"candidate": item["id"]})
            await store.update("needs", need["id"], {"available": need["available"] + 1})

    return on_change
