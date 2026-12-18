"""Management, demo: customer orders of a food-delivery platform, live on the Organization map.

Invented data, no real people or restaurants. Every order follows from a fixed seed per region and minute,
so the server needs no table and every request sees the same world: orders come in, wait for a rider,
are on the way and get delivered. Demo time runs SPEED times faster than the clock, so the map moves.

Per region the snapshot says how long customers wait, how satisfied they are, and how recruiting reacts:
long waits and unhappy customers mean more riders wanted (`recruiting`), linked to the region's need,
the candidates the sourcing agents found there and their running missions.
"""

import math
import random
import time
from datetime import date, timedelta

from server.store import Store

SPEED = 4  # demo minutes per real minute
SLOT = 60  # demo seconds per seeded batch of orders
WINDOW = 100 * 60  # demo seconds of history: older orders are delivered and gone
SHOW_DELIVERED = 8 * 60  # delivered orders stay on the map this long (demo seconds)

# name, country, centre, towns (extra centres for rural regions), spread km, orders per demo minute, base load, promised minutes.
# Load is riders vs. demand: 1 is balanced, above 1 customers wait for a rider. Cities match the markets in web/src/data/europe.ts.
REGIONS: list[dict] = [
    dict(name="Singapore", country="SG", ll=(1.3521, 103.8198), spread=6, rate=1.8, load=1.5, promised=35),
    dict(name="Vienna", country="AT", ll=(48.2082, 16.3738), spread=7, rate=3.6, load=1.2, promised=35),
    dict(name="London", country="GB", ll=(51.5074, -0.1278), spread=8, rate=2.4, load=1.45, promised=40),
    dict(name="Linz", country="AT", ll=(48.3069, 14.2858), spread=4.5, rate=1.1, load=0.95, promised=35),
    dict(name="Salzburg", country="AT", ll=(47.8095, 13.055), spread=4, rate=0.9, load=1.05, promised=35),
    dict(name="Innsbruck", country="AT", ll=(47.2692, 11.4041), spread=3.5, rate=0.8, load=1.3, promised=35),
    dict(name="Munich", country="DE", ll=(48.137, 11.575), spread=7, rate=2.3, load=1.0, promised=35),
    dict(name="Berlin", country="DE", ll=(52.52, 13.405), spread=9, rate=3.6, load=0.9, promised=35),
    dict(name="Hamburg", country="DE", ll=(53.5511, 9.9937), spread=7, rate=2.0, load=1.1, promised=35),
    dict(name="Zurich", country="CH", ll=(47.3769, 8.5417), spread=4, rate=1.2, load=0.85, promised=35),
    dict(name="Prague", country="CZ", ll=(50.0755, 14.4378), spread=6, rate=2.0, load=1.0, promised=35),
    dict(name="Budapest", country="HU", ll=(47.4979, 19.0402), spread=7, rate=1.8, load=1.35, promised=35),
    dict(name="Milan", country="IT", ll=(45.4642, 9.19), spread=6, rate=2.5, load=1.25, promised=35),
    dict(name="Paris", country="FR", ll=(48.8566, 2.3522), spread=7, rate=4.0, load=1.05, promised=35),
    dict(name="Amsterdam", country="NL", ll=(52.3676, 4.9041), spread=5, rate=2.0, load=0.85, promised=35),
    dict(name="Warsaw", country="PL", ll=(52.2297, 21.0122), spread=7, rate=2.2, load=1.15, promised=35),
    dict(name="Ljubljana", country="SI", ll=(46.0569, 14.5058), spread=4, rate=0.6, load=0.9, promised=35),
    dict(name="Bratislava", country="SK", ll=(48.1486, 17.1077), spread=4.5, rate=0.8, load=1.1, promised=35),
]
KITCHENS = ["Pizzeria", "Pho", "Burger", "Sushi", "Curry", "Kebab", "Schnitzel", "Bowl", "Tacos", "Dim Sum", "Falafel", "Pasta", "Poke", "Thai"]
NAMES = ["Corner", "No. 7", "am Eck", "Express", "Garden", "Street", "Kitchen", "House", "Bar", "Stube", "Point", "Place"]
STATUS = ("open", "on_way", "late", "delivered")
RIDER_WORDS = ("rider", "fahrer", "zusteller", "courier", "kurier", "lieferant", "bote")


def _offset(rng: random.Random, ll: tuple[float, float], km: float) -> tuple[float, float]:
    lat, lon = ll
    return lat + rng.gauss(0, km) / 111, lon + rng.gauss(0, km) / (111 * math.cos(math.radians(lat)))


def _km(a: tuple[float, float], b: tuple[float, float]) -> float:
    return math.hypot((a[0] - b[0]) * 111, (a[1] - b[1]) * 111 * math.cos(math.radians(a[0])))


def _restaurants(r: dict) -> list[dict]:
    rng = random.Random(f"kitchens:{r['name']}")
    towns = r.get("towns") or [r["ll"]]
    n = max(6, round(r["rate"] * 9))
    return [
        dict(name=f"{rng.choice(KITCHENS)} {rng.choice(NAMES)}", ll=_offset(rng, towns[i % len(towns)], r["spread"] / (3 if len(towns) == 1 else 6)))
        for i in range(n)
    ]


KITCHEN_LIST = {r["name"]: _restaurants(r) for r in REGIONS}


def load(r: dict, t: float) -> float:
    """Riders vs. demand at demo time t: the base load drifts in a slow wave, each region on its own phase."""
    phase = random.Random(f"phase:{r['name']}").uniform(0, 2 * math.pi)
    return r["load"] * (1 + 0.22 * math.sin(2 * math.pi * t / (45 * 60) + phase))


def _orders(r: dict, now: float) -> list[dict]:
    """Every order of the last WINDOW demo seconds in one region, with its state at `now` (demo seconds)."""
    kitchens, towns = KITCHEN_LIST[r["name"]], r.get("towns") or [r["ll"]]
    out = []
    first = int((now - WINDOW) // SLOT)
    for slot in range(first, int(now // SLOT) + 1):
        start = slot * SLOT
        rng = random.Random(f"{r['name']}:{slot}")
        ld = load(r, start)
        # Poisson count: busier when the wave is high (demand and missing riders go together at lunch and dinner).
        lam, k, p = r["rate"] * (0.75 + 0.25 * ld), 0, math.exp(-r["rate"] * (0.75 + 0.25 * ld))
        acc = rng.random()
        while acc > p and k < 40:
            acc *= rng.random()
            k += 1
        for i in range(k):
            placed = start + rng.uniform(0, SLOT)
            if placed > now:
                continue
            kitchen = rng.randrange(len(kitchens))
            pickup = kitchens[kitchen]["ll"]
            drop = _offset(rng, towns[rng.randrange(len(towns))], r["spread"] / 2)
            prep = rng.uniform(8, 16)
            rider_wait = max(0.0, rng.gauss(22 * (ld - 0.85), 4))
            travel = 3 + _km(pickup, drop) / 16 * 60 * rng.uniform(0.85, 1.25)
            picked = max(prep, rider_wait + rng.uniform(1, 4))
            total = picked + travel  # minutes from order to door
            age = (now - placed) / 60
            late_by = total - r["promised"]
            rating = None
            if age >= total:
                status = "delivered"
                rating = max(1, min(5, round(4.75 - max(0.0, late_by) * 0.16 - max(0.0, total - 25) * 0.02 + rng.gauss(0, 0.45))))
            elif age > r["promised"]:
                status = "late"
            else:
                status = "on_way" if age >= picked else "open"
            progress = min(1.0, max(0.0, (age - picked) / travel)) if age >= picked else 0.0
            out.append(dict(
                id=f"{r['name'][:3].lower()}-{slot}-{i}", region=r["name"], status=status, kitchen=kitchen,
                pickup=pickup, dropoff=drop, progress=progress, wait_min=round(min(age, total), 1),
                total_min=round(total, 1), done_ago=(age - total) * 60 if status == "delivered" else None, rating=rating,
                placed_at=placed / SPEED,
            ))
    return out


def recruiting(r: dict, avg_wait: float, satisfaction: float | None, late_share: float) -> dict:
    """Simple rule: every 3 minutes over target, every tenth of a star under 4.3 and late orders call for riders."""
    target = r["promised"] - 7
    stars_low = max(0.0, 4.3 - (satisfaction or 4.3))
    riders = round(max(0.0, avg_wait - target) / 3 + stars_low * 6 + late_share * 8)
    riders = max(0, min(15, riders))
    if riders >= 5:
        level, text = "up", f"Recruiting stepped up: +{riders} riders wanted"
    elif riders >= 1:
        level, text = "more", f"Recruiting raised: +{riders} rider{'s' if riders > 1 else ''} wanted"
    else:
        level, text = "steady", "Recruiting steady: enough riders"
    why = []
    if avg_wait > target:
        why.append(f"wait {avg_wait:.0f} min vs. target {target}")
    if stars_low > 0:
        why.append(f"satisfaction {satisfaction:.1f}★")
    if late_share >= 0.1:
        why.append(f"{late_share:.0%} late")
    return dict(level=level, riders=riders, text=text, why=", ".join(why) or "waits on target, customers happy", target_min=target)


def _link(store: Store | None, name: str) -> dict:
    """What the recruiting agents already do in this region: the need, candidates found, running missions."""
    if store is None:
        return {}
    low = name.lower()
    alias = {"vienna": "wien", "munich": "münchen", "zurich": "zürich"}.get(low, low)
    here = lambda text: low in (text or "").lower() or alias in (text or "").lower()  # noqa: E731
    needs = [n for n in store.all("needs") if here(n["region"])]
    rider_needs = [n for n in needs if any(w in n["role"].lower() for w in RIDER_WORDS)] or needs
    need_ids = {n["id"] for n in rider_needs}
    people = [c for c in store.all("candidates") if c.get("need_id") in need_ids or here(c["region"])]
    missions = [m for m in store.all("missions") if here(m["region"]) and m["status"] in ("queued", "running")] if "missions" in _kinds() else []
    out: dict = {}
    if rider_needs:
        n = rider_needs[0]
        out["need"] = dict(id=n["id"], role=n["role"], required=n["required"], missing=max(0, n["required"] - n["available"]), start=n["start"])
    if people:
        out["candidates"] = dict(
            found=len(people), invited=sum(c["stage"] == "invited" for c in people),
            interviewed=sum(c["stage"] == "interviewed" for c in people), hired=sum(c["stage"] == "hired" for c in people),
        )
    if missions:
        out["missions"] = [dict(agent=m["agent"], goal=m["goal"], status=m["status"]) for m in missions[:3]]
    return out


def _kinds() -> dict:
    from server.models import KINDS

    return KINDS


# What is coming: per region the next rise in orders, days from today. Singapore takes its numbers from the real
# `forecasts` and `needs` of the Forecast agent when they exist; the rest is invented for the demo.
COMING: dict[str, dict] = {
    "Singapore": dict(days=24, kind="partners", why="9 new restaurant partners in Tanjong Pagar and Bugis", change=0.22),
    "Vienna": dict(days=21, kind="partners", why="14 new restaurant partners in Favoriten and Ottakring", change=0.18),
    "London": dict(days=28, kind="launch", why="Market launch in Shoreditch and Camden", change=0.6),
    "Linz": dict(days=1, kind="weather", why="Rainy weekend, orders rise on wet evenings", change=0.25, length=2),
    "Salzburg": dict(days=13, kind="event", why="New Year's Eve and the Christmas markets", change=0.35, length=3),
    "Munich": dict(days=20, kind="partners", why="A burger chain with 6 branches joins", change=0.15),
    "Berlin": dict(days=1, kind="weekend", why="Weekend with rain and the last Advent shopping", change=0.3, length=2),
    "Milan": dict(days=33, kind="launch", why="Delivery zone grows to Città Studi and Lambrate", change=0.2),
    "Warsaw": dict(days=17, kind="partners", why="22 new restaurant partners in Mokotów", change=0.16),
    "Bratislava": dict(days=45, kind="launch", why="Second delivery zone in Petržalka", change=0.4),
}
ORDERS_PER_SHIFT = 22  # deliveries one rider makes in a 5-hour shift
SHIFTS_PER_PERSON = 5  # same as the Forecast agent: one person handles 5 shifts a week


def coming(store: Store | None, r: dict, today: date) -> dict | None:
    """The next expected rise in orders for one region, and what recruiting does about it already."""
    c = COMING.get(r["name"])
    if not c:
        return None
    per_day = round(r["rate"] * 60 * 11)  # demo rate over an 11-hour delivery day
    start = today + timedelta(days=c["days"])
    extra_day = per_day * c["change"]
    shifts = round(extra_day * 7 / ORDERS_PER_SHIFT) if not c.get("length") else round(extra_day * c["length"] / ORDERS_PER_SHIFT)
    riders = max(1, math.ceil(shifts / SHIFTS_PER_PERSON))
    link = _link(store, r["name"])
    source = "demo"
    fc = None
    if store is not None:
        low = r["name"].lower()
        fc = next((f for f in store.all("forecasts") if low in f["region"].lower()), None)
    if fc and link.get("need"):
        # The Forecast agent's own numbers: shifts per week from its start date, people from the need.
        start, shifts, riders, source = date.fromisoformat(fc["start"]), fc["jobs_per_week"], link["need"]["required"], "forecast"
    seed = random.Random(f"found:{r['name']}")
    found = link.get("candidates", {}).get("found", seed.randint(0, max(1, riders // 2)))
    unit = "shifts/week" if not c.get("length") else f"extra shifts over {c['length']} days"
    when = start.strftime("%d.%m.")
    return dict(
        kind=c["kind"], why=c["why"], start=start.isoformat(), days=(start - today).days, length_days=c.get("length"),
        change_pct=round(c["change"] * 100), orders_per_day_now=per_day, orders_per_day_then=round(per_day + extra_day),
        shifts=shifts, riders=riders, found=found, source=source, trend=fc["trend"] if source == "forecast" else "",
        text=f"From {when} ~{shifts} {unit} expected → {riders} rider{'s' if riders != 1 else ''} wanted, {found} found",
    )


_cache: dict = {"at": 0.0, "data": None}


def snapshot(store: Store | None = None, now: float | None = None) -> dict:
    """All regions: orders on the map (compact rows) and per region waits, satisfaction and the recruiting response."""
    real = time.time() if now is None else now
    if now is None and _cache["data"] and real - _cache["at"] < 2:
        return _cache["data"]
    t = real * SPEED
    today = date.fromtimestamp(real)
    rows, regions = [], []
    for ri, r in enumerate(REGIONS):
        orders = _orders(r, t)
        active = [o for o in orders if o["status"] != "delivered"]
        recent = [o for o in orders if o["status"] == "delivered" and o["done_ago"] <= 30 * 60]
        rated = [o["rating"] for o in orders if o["rating"] is not None]
        waits = [o["wait_min"] for o in active] + [o["total_min"] for o in recent]
        avg_wait = sum(waits) / len(waits) if waits else 0.0
        satisfaction = sum(rated) / len(rated) if rated else None
        late = sum(o["status"] == "late" for o in active)
        late_share = late / len(active) if active else 0.0
        rec = recruiting(r, avg_wait, satisfaction, late_share)
        rec.update(_link(store, r["name"]))
        regions.append(dict(
            name=r["name"], country=r["country"], ll=r["ll"], spread_km=r["spread"] * (2.2 if r.get("towns") else 1),
            open=len(active), waiting=sum(o["status"] == "open" for o in active), on_way=sum(o["status"] == "on_way" for o in active), late=late,
            delivered_hour=sum(o["status"] == "delivered" and o["done_ago"] <= 60 * 60 for o in orders),
            avg_wait_min=round(avg_wait, 1), promised_min=r["promised"], load=round(load(r, t), 2),
            satisfaction=round(satisfaction, 2) if satisfaction is not None else None,
            unhappy_share=round(sum(x <= 2 for x in rated) / len(rated), 2) if rated else 0.0,
            recruiting=rec, kitchens=[k["name"] for k in KITCHEN_LIST[r["name"]]],
            forecast=coming(store, r, today),
        ))
        for o in orders:
            if o["status"] == "delivered" and o["done_ago"] > SHOW_DELIVERED:
                continue
            rows.append([
                o["id"], ri, STATUS.index(o["status"]), round(o["dropoff"][0], 4), round(o["dropoff"][1], 4),
                round(o["pickup"][0], 4), round(o["pickup"][1], 4), round(o["progress"], 2), round(o["wait_min"]), o["rating"] or 0, o["kitchen"],
            ])
    data = dict(
        at=real, speed=SPEED, status=list(STATUS),
        fields=["id", "region", "status", "lat", "lon", "pickup_lat", "pickup_lon", "progress", "wait_min", "rating", "kitchen"],
        regions=regions, orders=rows,
        totals=dict(open=sum(x["open"] for x in regions), late=sum(x["late"] for x in regions),
                    riders_wanted=sum(x["recruiting"]["riders"] for x in regions)),
    )
    if now is None:
        _cache.update(at=real, data=data)
    return data
