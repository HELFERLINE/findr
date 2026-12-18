"""Partner acquisition: for two-sided marketplaces the bottleneck can be supply, not staff.

If riders in a zone sit idle (few orders per rider hour, fast deliveries), more riders do not help: more restaurants do.
1. utilization(store, region): orders per active rider hour, cancellations and delivery time per zone from company data
   (connected SQLite with orders/riders, else demo/company.sqlite) -> "recruit riders" or "recruit partners".
2. Restaurants in an idle zone from OpenStreetMap (Nominatim, bounded to the zone, cached).
3. Platform check via Olostep search: not_listed | competitor_only | already_ours | own_delivery | unknown.
4. Score with the partner_restaurant profile (platform, cuisine gap, idle zone, rating, contact), saved as an assessment,
   German outreach draft into the mailroom outbox (approval needed, nothing is sent without it).
Search Lead: plugin agent "partner" (suche_hirn PLUGINS); proposes a "partner scan" mission when a zone is idle.
Only offered when the company's business_model is a marketplace.
"""

import asyncio
import json
import re
import sqlite3
import unicodedata
from pathlib import Path
from statistics import median

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server import demo_assets
from server.store import Store

NAME = "suche"
AGENT = dict(key="partner", name="Partner Scout", title="Finds restaurants for zones where riders sit idle, drafts partner offers", budget=0.3)
ROOT = Path(__file__).resolve().parents[2]
DEMO_DB = demo_assets.COMPANY_DB  # Flinkbox demo (demo/make.py)
CACHE = ROOT / "data" / "partner" / "cache"
CONFIG = json.loads((ROOT / "data" / "partner" / "config.json").read_text())
NOMINATIM = "https://nominatim.openstreetmap.org/search"
UA = {"User-Agent": "hacker-tom/0.1 (hackathon demo)"}
WINDOW_DAYS = 28
IDLE_OPH = 1.0  # orders per rider hour below this: riders wait
BUSY_OPH = 1.5
MAX_CHECKS = 10
MAX_EUR = 0.3
PLATFORMS = {"foodora": ("foodora.at", "foodora."), "wolt": ("wolt.com",), "lieferando": ("lieferando.at", "lieferando."), "mjam": ("mjam.net",)}
TOPIC = "partner outreach"


def _cache(name: str):
    path = CACHE / f"{re.sub(r'[^a-z0-9]+', '_', name.lower())[:80]}.json"
    return json.loads(path.read_text()) if path.exists() else None


def _put(name: str, value) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{re.sub(r'[^a-z0-9]+', '_', name.lower())[:80]}.json").write_text(json.dumps(value, ensure_ascii=False))


# ---------- Company and mode ----------


def company(store: Store) -> dict:
    """The marketplace company (business_model contains 'marketplace'), from the store, else from companies.json."""
    pool = store.all("companies") + json.loads((ROOT / "data" / "profiles" / "companies.json").read_text())
    return next((c for c in pool if "marketplace" in (c.get("business_model") or "").lower()), {})


def offered(store: Store) -> bool:
    return bool(company(store))


# ---------- 1. Utilization per zone ----------


def _db(store: Store) -> sqlite3.Connection:
    url = next((c["config"].get("url", "") for c in store.all("connections") if c["kind"] == "database" and c["status"] == "ok"
                and str(c["config"].get("url", "")).startswith("sqlite:///")), "")
    path = Path(url.removeprefix("sqlite:///")) if url else DEMO_DB
    path = path if path.is_absolute() else ROOT / path
    return sqlite3.connect(f"file:{path}?mode=ro", uri=True)


SQL = """
with o as (select * from orders where created_at >= date((select max(created_at) from orders), '-{days} days')),
per_rider as (select rider_id, count(*) n from o where rider_id is not null group by rider_id),
hours as (select o.zone, sum(1.0 / p.n * r.hours_per_week * {weeks}) h from o join per_rider p using (rider_id) join riders r on r.id = o.rider_id group by o.zone)
select o.city, o.zone, count(*) orders, sum(o.status = 'cancelled') cancelled, avg(o.delivery_min) delivery_min,
       count(distinct o.rider_id) riders, h.h rider_hours, min(o.created_at) since, max(o.created_at) until
from o join hours h using (zone) group by o.city, o.zone
"""


SHIFT_HOURS = 4

FLINKBOX_SQL = """
with o as (select city, district, sum(orders) orders, sum(cancelled) cancelled, sum(avg_delivery_min * orders) * 1.0 / max(1, sum(orders)) delivery_min,
                  min(day) since, max(day) until
           from orders where day >= date((select max(day) from orders), '-{days} days') group by city, district),
s as (select city, district, sum(needed) needed, sum(filled) filled,
             sum(case when slot = 'evening' then needed - filled else 0 end) * 1.0 / max(1, sum(case when slot = 'evening' then needed else 0 end)) evening_gap
      from shifts where day >= date((select max(day) from shifts), '-{days} days') group by city, district),
r as (select city, district, count(*) restaurants, sum(status = 'partner') partners from restaurants group by city, district)
select o.*, s.needed, s.filled, s.evening_gap, s.filled * {shift_hours} rider_hours, r.restaurants, r.partners
from o join s using (city, district) left join r using (city, district)
"""


def _flinkbox_zones(rows: list[dict]) -> list[dict]:
    """Aggregated schema (orders per day/hour/district, shifts with needed/filled, restaurants with partner status)."""
    zones = []
    for r in rows:
        oph = r["orders"] / r["rider_hours"] if r["rider_hours"] else 0
        share = (r["partners"] or 0) / r["restaurants"] if r["restaurants"] else 1
        over = r["filled"] / r["needed"] - 1 if r["needed"] else 0
        if r["evening_gap"] >= 0.15:
            verdict, why = "recruit riders", f"{r['evening_gap'] * 100:.0f} % of evening shifts unfilled, {r['delivery_min']:.0f} min delivery"
        elif r["restaurants"] and r["restaurants"] >= 8 and share < 0.3:
            verdict, why = "recruit partners", f"only {r['partners']} of {r['restaurants']} restaurants are partners, food comes from far ({r['delivery_min']:.0f} min)"
        elif over >= 0.08:
            verdict, why = "recruit partners", f"riders wait: {over * 100:.0f} % more riders than shifts, {oph:.2f} orders per rider hour"
        else:
            verdict, why = "balanced", f"{oph:.2f} orders per rider hour, {r['delivery_min']:.0f} min delivery"
        zones.append(dict(city=r["city"], zone=r["district"], orders=r["orders"], riders=round(r["filled"] / max(1, WINDOW_DAYS / 7) / 4),
                          rider_hours=round(r["rider_hours"] or 0), orders_per_rider_hour=round(oph, 2), delivery_min=round(r["delivery_min"], 1),
                          cancel_rate=round(r["cancelled"] / max(1, r["orders"]), 3), verdict=verdict, why=why, since=r["since"][:10], until=r["until"][:10]))
    return zones


def utilization(store: Store, region: str = "Singapore") -> dict:
    """Per zone (last 4 weeks): busy zones need riders, idle or partner-poor zones need restaurants.

    Flinkbox schema (orders per district, shifts needed/filled, restaurants): unfilled evening shifts, partner share, overstaffing.
    Order-level schema: orders per active rider hour (rider hours = each rider's weekly hours spread over the zones by their orders)."""
    try:
        with _db(store) as db:
            db.row_factory = sqlite3.Row
            cols = {c[1] for c in db.execute("pragma table_info(orders)")}
            if "district" in cols:
                raw = [dict(r) for r in db.execute(FLINKBOX_SQL.format(days=WINDOW_DAYS, shift_hours=SHIFT_HOURS))]
                raw = [r for r in raw if r["city"].lower() == region.lower()] or raw
                zones = _flinkbox_zones(raw)
                zones.sort(key=lambda z: z["orders_per_rider_hour"])
                idle = [z["zone"] for z in zones if z["verdict"] == "recruit partners"]
                busy = [z["zone"] for z in zones if z["verdict"] == "recruit riders"]
                text = (f"Last {WINDOW_DAYS} days: " + (f"riders missing in {', '.join(busy)} → recruit riders there" if busy else "no zone short of riders")
                        + (f"; restaurants missing in {', '.join(idle)} → recruit partners there" if idle else "") + ".")
                return dict(zones=zones, idle=idle, busy=busy, text=text)
            rows = [dict(r) for r in db.execute(SQL.format(days=WINDOW_DAYS, weeks=WINDOW_DAYS / 7))]
    except sqlite3.Error as e:
        return dict(zones=[], text=f"No order data ({e}).")
    rows = [r for r in rows if region.lower() in r["city"].lower() or region.lower() == "singapore" and r["city"].startswith("Singapore")] or rows
    if not rows:
        return dict(zones=[], text="No order data.")
    med_min = median(r["delivery_min"] for r in rows)
    zones = []
    for r in rows:
        oph = r["orders"] / r["rider_hours"] if r["rider_hours"] else 0
        cancel = r["cancelled"] / r["orders"]
        if oph >= BUSY_OPH or r["delivery_min"] > med_min * 1.2:
            verdict, why = "recruit riders", f"orders wait: {r['delivery_min']:.0f} min delivery (median {med_min:.0f}), {oph:.2f} orders per rider hour"
        elif oph < IDLE_OPH and r["delivery_min"] <= med_min + 2:
            verdict, why = "recruit partners", f"riders wait: only {oph:.2f} orders per rider hour (target {IDLE_OPH:.1f}+), deliveries fast ({r['delivery_min']:.0f} min)"
        else:
            verdict, why = "balanced", f"{oph:.2f} orders per rider hour, {r['delivery_min']:.0f} min delivery"
        zones.append(dict(city=r["city"], zone=r["zone"], orders=r["orders"], riders=r["riders"], rider_hours=round(r["rider_hours"]),
                          orders_per_rider_hour=round(oph, 2), delivery_min=round(r["delivery_min"], 1), cancel_rate=round(cancel, 3),
                          verdict=verdict, why=why, since=r["since"][:10], until=r["until"][:10]))
    zones.sort(key=lambda z: z["orders_per_rider_hour"])
    idle = [z["zone"] for z in zones if z["verdict"] == "recruit partners"]
    busy = [z["zone"] for z in zones if z["verdict"] == "recruit riders"]
    text = (f"Last {WINDOW_DAYS} days: " + (f"riders idle in {', '.join(idle)} → recruit partners there" if idle else "no idle zone")
            + (f"; riders missing in {', '.join(busy)} → recruit riders there" if busy else "") + ".")
    return dict(zones=zones, idle=idle, busy=busy, text=text)


# ---------- 2. Restaurants from OpenStreetMap ----------


async def _nominatim(params: dict) -> list[dict]:
    key = "nom_" + json.dumps(params, sort_keys=True)
    if (hit := _cache(key)) is not None:
        return hit
    await asyncio.sleep(1.1)  # Nominatim policy: at most one request per second
    try:
        async with httpx.AsyncClient(timeout=25, headers=UA) as http:
            r = await http.get(NOMINATIM, params={**params, "format": "jsonv2"})
            r.raise_for_status()
            out = r.json()
    except Exception as e:  # noqa: BLE001
        print(f"[suche_partner] nominatim: {e!r}")
        return []
    _put(key, out)
    return out


def _zone_query(zone: str, city: str) -> str:
    z = zone.replace("St. ", "Sankt ")
    return CONFIG.get("zone_names", {}).get(zone) or f"{z}, {city}"


async def restaurants(zone: str, city: str = "Singapore", limit: int = 40) -> list[dict]:
    """Restaurants and takeaways inside the zone's bounding box (name, address, cuisine, website, e-mail, OSM id)."""
    area = await _nominatim(dict(q=_zone_query(zone, city), limit=1))
    if not area:
        return []
    s, n, w, e = (float(x) for x in area[0]["boundingbox"])
    seen, out = set(), []
    for q in ("restaurant", "fast food"):
        for p in await _nominatim(dict(q=q, viewbox=f"{w},{n},{e},{s}", bounded=1, limit=50, extratags=1, addressdetails=1)):
            name, tags, addr = p.get("name") or "", p.get("extratags") or {}, p.get("address") or {}
            norm = unicodedata.normalize("NFKD", name.lower()).encode("ascii", "ignore").decode()
            dedup = " ".join(re.findall(r"[a-z0-9]+", norm)[:2])
            if not name or dedup in seen:
                continue
            seen.add(dedup)
            out.append(dict(name=name, osm_id=f"{p.get('osm_type', '')}/{p.get('osm_id', '')}", cuisine=(tags.get("cuisine") or "").replace(";", ", ").replace("_", " "),
                            address=" ".join(x for x in (addr.get("road"), addr.get("house_number")) if x) + (f", {addr.get('postcode', '')} {city}" if addr.get("postcode") else ""),
                            url=tags.get("website") or tags.get("contact:website") or "", email=tags.get("email") or tags.get("contact:email") or "",
                            delivery=tags.get("delivery", ""), takeaway=tags.get("takeaway", "")))
    return out[:limit]


# ---------- 3. Platform check ----------


def _tokens(name: str) -> list[str]:
    stop = {"restaurant", "pizzeria", "the", "und", "das", "der", "die", "singapore", "cafe", "café", "bar", "gasthaus", "&"}
    return [t for t in re.findall(r"[\wäöüß]+", name.lower()) if len(t) > 2 and t not in stop]


def classify(name: str, links: list[dict], own: str = "", osm_delivery: str = "") -> tuple[str, list[str], list[str]]:
    """Platform status from search hits: a hit on a platform domain whose title or URL names the restaurant counts as listed."""
    toks = _tokens(name) or [name.lower()]
    found, ev = [], []
    own_words = _tokens(own)[:1]
    for link in links:
        url, title = (link.get("url") or "").lower(), (link.get("title") or "").lower()
        if not any(t in url or t in title for t in toks):
            continue
        if own_words and any(w in url for w in own_words):
            return "already_ours", [own], [link["url"]]
        for p, domains in PLATFORMS.items():
            if any(d in url for d in domains) and p not in found:
                found.append(p)
                ev.append(link["url"])
    if found:
        return "competitor_only", found, ev
    if osm_delivery == "yes" or any(re.search(r"lieferservice|zustellung|online bestellen|order online|lieferung", f"{l.get('title', '')} {l.get('description', '')}", re.I)
                                    and any(t in (l.get("url") or "").lower() for t in toks) for l in links):
        return "own_delivery", [], [l["url"] for l in links[:1]]
    return "not_listed", [], []


RATING = re.compile(r"(\d[.,]\d)\s?(?:/\s?5|★|stars|sterne|von 5)", re.I)


def rating(links: list[dict], name: str) -> float | None:
    toks = _tokens(name)
    for link in links:
        text = f"{link.get('title', '')} {link.get('description', '')}"
        if toks and not any(t in text.lower() for t in toks):
            continue
        if m := RATING.search(text):
            v = float(m.group(1).replace(",", "."))
            if 1 <= v <= 5:
                return v
    return None


async def check_platforms(store: Store, region: str, r: dict, city: str, budget: list[float]) -> dict:
    from server.slices import suche_sourcing

    per_call = 15 * suche_sourcing.EUR_PER_CREDIT  # eine Olostep-Suche; nur starten, wenn sie noch ganz in den Deckel passt
    if budget[0] + 1e-9 < per_call or not suche_sourcing._env("OLOSTEP_API_KEY"):
        return dict(platform_status="unknown", platforms=[], evidence=[], rating=None)
    try:
        links, cost = await suche_sourcing.web_search_cost(f"{r['name']} {city} foodora wolt lieferando")
    except Exception as e:  # noqa: BLE001
        print(f"[suche_partner] search: {e!r}")
        return dict(platform_status="unknown", platforms=[], evidence=[], rating=None)
    budget[0] -= cost
    if cost:
        await suche_sourcing.spend(store, region, cost, f"Partner Scout: platform check for {r['name']}")
    status, platforms, ev = classify(r["name"], links, company(store).get("name", ""), r.get("delivery", ""))
    return dict(platform_status=status, platforms=platforms, evidence=ev, rating=rating(links, r["name"]))


# ---------- 4. Score and outreach ----------


def score(p: dict, zone: dict, cuisines: dict[str, int]) -> tuple[int, list[str], str]:
    """partner_restaurant profile: platform 35, cuisine gap 20, idle zone 20, rating 15, contact 10."""
    pts, why = 0, []
    st = p["platform_status"]
    pts += {"not_listed": 35, "competitor_only": 25, "unknown": 15, "own_delivery": 10, "already_ours": 0}[st]
    why.append({"not_listed": "on no delivery platform yet", "competitor_only": f"only on {', '.join(p['platforms'])} so far",
                "unknown": "platform status unknown", "own_delivery": "delivers itself", "already_ours": "already on our platform"}[st])
    main = (p["cuisine"].split(",")[0].strip() or "").lower()
    if main and cuisines.get(main, 0) <= 1:
        pts, _ = pts + 20, why.append(f"only {main} place in {zone['zone']}")
    elif main and cuisines.get(main, 0) <= 2:
        pts, _ = pts + 10, why.append(f"{main} is rare in {zone['zone']}")
    if zone["verdict"] == "recruit partners":
        pts, _ = pts + 20, why.append(f"{zone['zone']}: {zone['riders']} riders, only {zone['orders_per_rider_hour']} orders per rider hour")
    elif zone["verdict"] == "balanced":
        pts += 10
    if p.get("rating"):
        pts += 15 if p["rating"] >= 4.3 else 10 if p["rating"] >= 4.0 else 0
        why.append(f"rating {p['rating']}")
    if p.get("email") or p.get("url"):
        pts, _ = pts + 10, why.append("contact: " + (p.get("email") or p.get("url")))
    pts = min(100, pts)
    action = "verwerfen" if st == "already_ours" else "ansprechen" if pts >= 60 else "pruefen" if pts >= 40 else "verwerfen"
    return pts, why, action


CUISINE_DE = {"italian": "italienisch", "pizza": "Pizza", "indian": "indisch", "chinese": "chinesisch", "asian": "asiatisch", "vietnamese": "vietnamesisch",
              "thai": "thailändisch", "japanese": "japanisch", "sushi": "Sushi", "burger": "Burger", "kebab": "Kebab", "regional": "steirisch",
              "brazilian": "brasilianisch", "persian": "persisch", "nepalese": "nepalesisch", "oriental": "orientalisch", "mexican": "mexikanisch",
              "greek": "griechisch", "turkish": "türkisch", "korean": "koreanisch", "vegan": "vegan", "vegetarian": "vegetarisch", "austrian": "österreichisch"}


def draft(p: dict, zone: dict, comp: dict) -> tuple[str, str]:
    """German outreach to the restaurant. Conditions come from data/partner/config.json (set by management)."""
    name = (comp.get("name") or "unser Lieferdienst").replace("(Demo)", "").strip()
    plat = {"not_listed": "Ihr seid bisher auf keiner Lieferplattform, damit verschenkt ihr gerade die Abende, an denen niemand mehr rausgeht.",
            "competitor_only": f"Ihr seid schon auf {', '.join(x.title() for x in p['platforms'])}. Mit uns erreicht ihr zusätzliche Gäste, ohne Exklusivbindung.",
            "own_delivery": "Ihr liefert schon selbst. Wir übernehmen die Spitzen, wenn eure eigenen Fahrer:innen ausgelastet sind.",
            "unknown": "Wir würden euch gern auf unsere Plattform holen."}.get(p["platform_status"], "")
    de = CUISINE_DE.get(p["cuisine"].split(",")[0].strip().lower(), "")
    kitchen = f" Eure Küche ({de}) fehlt bei uns in {zone['zone']} noch, das würden unsere Kund:innen sofort merken." if de else ""
    subject = f"{p['name']} auf {name}: Lieferung in {zone['zone']} ohne eigene Fahrer"
    body = (f"Hallo liebes Team vom {p['name']},\n\n"
            f"wir sind {name}. In {zone['zone']} sind gerade {zone['riders']} Rider:innen von uns unterwegs, die abends noch Kapazität frei haben. "
            f"Wir holen euch auf die Plattform und eure Gerichte sind in rund {CONFIG['delivery_min']} Minuten bei den Gäst:innen. {plat}{kitchen}\n\n"
            f"Konditionen zum Start: {CONFIG['conditions']}\n\n"
            "Hättet ihr diese Woche 15 Minuten für ein kurzes Gespräch, gern auch direkt bei euch im Lokal?\n\n"
            f"Viele Grüße\nPartner-Team, {name}")
    return subject, body


async def outreach(store: Store, partner: dict, zone: dict) -> dict:
    subject, body = draft(partner, zone, company(store))
    changes = dict(message=f"{subject}\n\n{body}", outreach_status="draft")
    email = _mod("suche_email")
    if partner["email"] and email is not None:
        o = await email.email_outbox_add(store, partner["email"], subject, body, related=f"partners:{partner['id']}",
                                         campaign=f"Partner outreach {zone['zone']}", created_by="partner", reason="Partner acquisition draft")
        changes |= dict(outbox_id=o["id"], outreach_status="sent" if o["status"] == "sent" else "waiting" if o.get("decision_id") else "draft")
    return await store.update("partners", partner["id"], changes)


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


async def _assessment(store: Store, p: dict, why: list[str], action: str) -> None:
    checklist = [dict(item="Not on our platform yet", must=True, status="nicht_erfuellt" if p["platform_status"] == "already_ours" else "erfuellt" if p["platform_status"] != "unknown" else "unbekannt", evidence=", ".join(p["evidence"][:2])),
                 dict(item="Inside a zone with idle riders", must=True, status="erfuellt", evidence=p["place"]),
                 dict(item="Good rating (4.0+)", must=False, status="unbekannt" if p["rating"] is None else "erfuellt" if p["rating"] >= 4 else "nicht_erfuellt", evidence=str(p["rating"] or "")),
                 dict(item="Website or e-mail for contact", must=False, status="erfuellt" if p["url"] or p["email"] else "unbekannt", evidence=p["email"] or p["url"])]
    body = dict(target_kind="partners", target_id=p["id"], profile_key="partner_restaurant", source="OpenStreetMap + platform check", relevant=True,
                fit=p["score"], trust=70, checklist=checklist, red_flags=[] if p["platform_status"] != "already_ours" else [dict(flag="Already on our platform", reason="found on our own site", hard=True)],
                next_action=action, reasons=why, enriched=True)
    old = next((a for a in store.all("assessments") if a["target_kind"] == "partners" and a["target_id"] == p["id"]), None)
    await (store.update("assessments", old["id"], body) if old else store.add("assessments", body))


async def scan(store: Store, region: str = "Singapore", zone: str | None = None, max_eur: float = MAX_EUR, mission: dict | None = None) -> dict:
    """Partner scan: utilization, restaurants in the idle zone, platform check, score, outreach drafts for the best."""
    if not offered(store):
        return dict(text="Partner acquisition is only offered for marketplace business models (companies.business_model).", partners=[])
    u = utilization(store, region)
    zones = {z["zone"]: z for z in u["zones"]}
    target = zones.get(zone) if zone else next((zones[z] for z in u.get("idle", [])), None)
    if target is None:
        return dict(text=f"{u['text']} No zone to scan" + (f" ({zone} unknown)." if zone else "."), utilization=u, partners=[])
    budget = [min(max_eur, float((mission or {}).get("budget_eur") or max_eur))]
    start_budget = budget[0]
    found = await restaurants(target["zone"], target["city"])
    known = {p["osm_id"]: p for p in store.all("partners")}
    cuisines: dict[str, int] = {}
    for r in found:
        if c := r["cuisine"].split(",")[0].strip().lower():
            cuisines[c] = cuisines.get(c, 0) + 1
    # bevorzugt prüfen: unbekannt, mit Kontakt, seltene Küche
    found.sort(key=lambda r: (r["osm_id"] in known, not (r["url"] or r["email"]), cuisines.get(r["cuisine"].split(",")[0].strip().lower(), 9)))
    out = []
    for i, r in enumerate(found):
        old = known.get(r["osm_id"])
        if old and old["platform_status"] != "unknown":
            chk = {k: old[k] for k in ("platform_status", "platforms", "evidence", "rating")}
        elif i < MAX_CHECKS:
            chk = await check_platforms(store, region, r, target["city"], budget)
        else:
            chk = dict(platform_status="unknown", platforms=[], evidence=[], rating=None)
        p = {k: v for k, v in r.items() if k not in ("delivery", "takeaway")} | chk | dict(region=region, place=target["zone"])
        p["score"], p["reasons"], p["next_action"] = score(p, target, cuisines)
        saved = await store.update("partners", old["id"], p) if old else await store.add("partners", p)
        await _assessment(store, saved, p["reasons"], p["next_action"])
        out.append(saved)
    best = sorted([p for p in out if p["next_action"] == "ansprechen" and p["outreach_status"] == "none"], key=lambda p: (-p["score"], not p["email"]))[:5]
    for i, p in enumerate(best):
        best[i] = await outreach(store, p, target)
    spent = round(start_budget - budget[0], 3)
    counts = {s: sum(p["platform_status"] == s for p in out) for s in ("not_listed", "competitor_only", "own_delivery", "already_ours", "unknown")}
    text = (f"Partner scan {target['zone']}: {target['why']}. {len(out)} restaurants ("
            + ", ".join(f"{v} {k.replace('_', ' ')}" for k, v in counts.items() if v) + f"), {len(best)} outreach drafts"
            + (f" (best: {', '.join(p['name'] for p in best[:3])})" if best else "") + f". €{spent:.2f}; nothing sent without approval.")
    await store.add("activities", dict(agent="suche", text=text, cost_eur=0))
    out = [store.get("partners", p["id"]) for p in out]
    return dict(text=text, zone=target, utilization=u, partners=sorted(out, key=lambda p: -p["score"]), outreach=[p["id"] for p in best], cost_eur=spent)


# ---------- Search Lead (suche_hirn PLUGINS) ----------


def briefing_part(store: Store, region: str, role: str = "") -> dict:
    if not offered(store):
        return {}
    u = utilization(store, region)
    ps = [p for p in store.all("partners") if p["region"].lower() == region.lower()]
    return dict(idle=u.get("idle", []), busy=u.get("busy", []), partners=len(ps), drafts=sum(p["outreach_status"] != "none" for p in ps),
                text=f"Partner side: {u['text']} {len(ps)} partner leads, {sum(p['outreach_status'] != 'none' for p in ps)} drafts.")


def propose(b: dict) -> list[dict]:
    """Mission 'partner scan' when a zone is idle and nobody scanned it yet."""
    pb = b.get("partner") or {}
    idle = pb.get("idle") or []
    if not idle or pb.get("partners") or "partner" in {m["agent"] for m in b.get("missions", [])[-3:]}:
        return []
    return [dict(agent="partner", goal=f"Partner scan {idle[0]}", instructions=f"Riders sit idle in {', '.join(idle)}: find restaurants not on our platform, check foodora/Wolt/Lieferando, draft offers.",
                 why=f"{pb['text']} More riders will not help there, more restaurants will.")]


async def run_mission(store: Store, mission: dict) -> str:
    m = re.search(r"partner scan\s+(.+)$", mission["goal"], re.I)
    r = await scan(store, mission["region"], m.group(1).strip() if m else None, mission=mission)
    return r["text"]


# ---------- API ----------


class ScanBody(BaseModel):
    region: str = "Singapore"
    zone: str | None = None
    max_eur: float = MAX_EUR


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/partners")
    async def get_partners(region: str = "", zone: str = "") -> dict:
        """Partner leads (restaurants) with platform status, score and outreach status, plus utilization per zone."""
        ps = [p for p in store.all("partners") if (not region or p["region"].lower() == region.lower()) and (not zone or p["place"] == zone)]
        return dict(offered=offered(store), utilization=utilization(store, region or "Singapore"), partners=sorted(ps, key=lambda p: -p["score"]))

    @api.get("/partners/utilization")
    async def get_utilization(region: str = "Singapore") -> dict:
        return utilization(store, region)

    @api.post("/partners/scan")
    async def post_scan(body: ScanBody) -> dict:
        r = await scan(store, body.region, body.zone, min(body.max_eur, 1.0))
        if not r.get("zone") and body.zone:
            raise HTTPException(404, r["text"])
        return r

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change

