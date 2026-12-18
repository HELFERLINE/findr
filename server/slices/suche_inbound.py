"""Data in: company data and signals from outside, as `signals`.

Outside calls (Olostep, xAI/Grok, Overpass) have timeouts and fall back to the files in `data/inbound/`
on an error or without a key, so that the demo never hangs.
"""

import asyncio
import csv
import hashlib
import io
import json
import os
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, HTTPException, Request

from server.slices import suche_fixtures
from server.store import Store

NAME = "suche"
DATA = Path(__file__).resolve().parents[2] / "data" / "inbound"
TIMEOUT = 20
XAI_URL = "https://api.x.ai/v1/chat/completions"
OLOSTEP = "https://api.olostep.com/v1"
EUR_PER_OLOSTEP_CALL = 0.01
NEARBY = {"Singapore": ["Singapore", "Jurong East", "Tampines", "Woodlands", "Punggol"]}
COORDS = {"Singapore": (1.3521, 103.8198), "Vienna": (48.2082, 16.3738)}


def _env(key: str) -> str:
    if key in os.environ:
        return os.environ[key]
    env = Path(__file__).resolve().parents[2] / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            k, _, v = line.partition("=")
            if k.strip() == key:
                return v.strip().strip('"').strip("'")
    return ""


def _fixture(name: str) -> dict:
    return json.loads((DATA / name).read_text())


# ---------- Cache für externe Calls (in derselben SQLite-Datei) ----------


def _cache(store: Store):
    store.db.execute("create table if not exists inbound_cache (key text primary key, at real, body text)")

    def get(key: str, max_age: float = 6 * 3600):
        row = store.db.execute("select at, body from inbound_cache where key = ?", (key,)).fetchone()
        return json.loads(row[1]) if row and time.time() - row[0] < max_age else None

    def put(key: str, value) -> None:
        store.db.execute("insert or replace into inbound_cache values (?, ?, ?)", (key, time.time(), json.dumps(value)))
        store.db.commit()

    return get, put


def _key(*parts) -> str:
    return hashlib.sha1(json.dumps(parts, sort_keys=True).encode()).hexdigest()


# ---------- Dauerbudget pro Region und Monat ----------

DEFAULT_BUDGET = {"Singapore": 300, "Vienna": 300, "London": 300}


async def ensure_budget(store: Store, region: str) -> dict | None:
    """Budget der Region für diesen Monat. Legt eins an, wenn es für die Region ein Standardbudget gibt."""
    month = time.strftime("%Y-%m")
    for b in store.all("budgets"):
        if b["region"].lower() == region.lower() and b["month"] == month:
            return b
    old = [b for b in store.all("budgets") if b["region"].lower() == region.lower()]
    monthly = old[-1]["monthly_eur"] if old else DEFAULT_BUDGET.get(region)
    if monthly is None:
        return None
    return await store.add("budgets", dict(region=region, monthly_eur=monthly, month=month,
                                           note="Ongoing search, scraping and signals without approval"))


async def spend(store: Store, region: str, eur: float, text: str) -> bool:
    """Bucht eur auf das Dauerbudget der Region und schreibt eine activity. False, wenn es nicht reicht oder es keins gibt."""
    budget = await ensure_budget(store, region)
    if budget is None or budget["spent_eur"] + eur > budget["monthly_eur"]:
        left = 0 if budget is None else budget["monthly_eur"] - budget["spent_eur"]
        await store.add("activities", dict(agent="suche", text=f"Not booked, standing budget {region} is too low (€{left:.2f} left): {text}", cost_eur=0))
        return False
    await store.update("budgets", budget["id"], {"spent_eur": round(budget["spent_eur"] + eur, 3)})
    await store.add("activities", dict(agent="suche", text=text, cost_eur=round(eur, 3)))
    return True


# ---------- Firmendaten-Import ----------

ALIASES = {
    "region": "region", "ort": "region", "role": "role", "rolle": "role", "beruf": "role",
    "week": "period", "woche": "period", "period": "period", "date": "period", "datum": "period", "kw": "period",
    "jobs": "jobs_per_week", "auftraege": "jobs_per_week", "aufträge": "jobs_per_week", "jobs_per_week": "jobs_per_week",
    "available_staff": "available_staff", "staff": "available_staff", "verfuegbar": "available_staff", "verfügbar": "available_staff",
}


def _num(v) -> float | None:
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def rows_to_signals(rows: list[dict], source: str) -> list[dict]:
    out = []
    for raw in rows:
        row = {ALIASES.get(str(k).strip().lower(), str(k).strip()): v for k, v in raw.items() if k}
        base = dict(source=source, kind="company", region=str(row.pop("region", "") or ""), role=str(row.pop("role", "") or ""),
                    period=str(row.pop("period", "") or ""), url="", note="company data import")
        for metric, value in row.items():
            if (n := _num(value)) is not None:
                out.append({**base, "metric": metric, "value": n})
    return out


async def import_rows(store: Store, rows: list[dict], source: str) -> dict:
    signals = rows_to_signals(rows, source)
    for s in signals:
        await store.add("signals", s)
    where = ", ".join(sorted({f"{s['region']} {s['role']}".strip() for s in signals})) or "no region"
    await store.add("activities", dict(agent="suche", text=f"Imported {len(rows)} rows of company data ({where})", cost_eur=0))
    return {"rows": len(rows), "signals": len(signals)}


# ---------- Externe Quellen ----------


async def olostep_search(store: Store, query: str, limit: int = 6) -> list[dict]:
    """Websuche über Olostep. Liefert [{url, title, description}], [] bei Fehler oder ohne Key."""
    key = _env("OLOSTEP_API_KEY")
    if not key:
        return []
    get, put = _cache(store)
    ck = _key("olostep", query, limit)
    if (hit := get(ck)) is not None:
        return hit
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT) as http:
            r = await http.post(f"{OLOSTEP}/searches", headers={"Authorization": f"Bearer {key}"}, json={"query": query, "limit": limit})
            r.raise_for_status()
            links = (r.json().get("result") or {}).get("links") or []
        from server.slices.suche_brain import save_raw
        save_raw(store, "olostep", f"{OLOSTEP}/searches?q={query}", r.text)
    except Exception as e:  # noqa: BLE001
        print(f"[suche_inbound] olostep: {e}")
        return []
    out = [{"url": link.get("url", ""), "title": link.get("title", ""), "description": (link.get("description") or "")[:400]} for link in links]
    put(ck, out)
    return out


OSM = {  # Profil-key -> (Overpass-Filter, Metrik, Satz)
    "pv-monteur": ('nwr["craft"~"electrician|photovoltaic|hvac"]', "betriebe_elektro_pv_30km", "electrical, PV and installation firms within 30 km (talent pool and competitors)"),
    "food-rider": ('nwr["amenity"~"restaurant|fast_food"]', "gastro_30km", "restaurants and takeaways within 30 km (possible delivery partners, demand)"),
    "sanitaeter": ('nwr["emergency"="ambulance_station"]', "rettungsstellen_30km", "ambulance stations within 30 km (competing for paramedics)"),
    "zusteller": ('nwr["amenity"~"post_office|parcel_locker"]', "post_paket_30km", "post partners and parcel lockers within 30 km (delivery density)"),
}


OVERPASS = ("https://overpass-api.de/api/interpreter", "https://overpass.kumi.systems/api/interpreter", "https://maps.mail.ru/osm/tools/overpass/api/interpreter")
OSM_CACHE = DATA / "osm_cache.json"


async def overpass_count(store: Store, region: str, osm_filter: str = OSM["pv-monteur"][0]) -> int | None:
    """Anzahl passender Orte im Umkreis von 30 km (OpenStreetMap), Filter je Profil."""
    if region not in COORDS:
        return None
    get, put = _cache(store)
    ck = _key("overpass", region) if osm_filter == OSM["pv-monteur"][0] else _key("overpass", region, osm_filter)
    if (hit := get(ck, 24 * 3600)) is not None:
        return hit
    lat, lon = COORDS[region]
    q = f'[out:json][timeout:8];({osm_filter}(around:30000,{lat},{lon}););out count;'
    file_key = f"{region}|{osm_filter}"
    known = json.loads(OSM_CACHE.read_text()).get(file_key, {}) if OSM_CACHE.exists() else {}
    if known.get("at", "")[:1].isdigit():  # gemessen: die Zahl der Lokale ändert sich langsam, Overpass antwortet oft erst nach 24 s
        return known["value"]
    for endpoint in OVERPASS:
        try:
            async with httpx.AsyncClient(timeout=8) as http:
                r = await http.post(endpoint, data={"data": q}, headers={"User-Agent": "hacker-tom/0.1", "Accept": "application/json"})
                r.raise_for_status()
                n = int(r.json()["elements"][0]["tags"]["total"])
            from server.slices.suche_brain import save_raw
            save_raw(store, "overpass", endpoint, q + "\n" + r.text)
        except Exception as e:  # noqa: BLE001
            print(f"[suche_inbound] overpass {endpoint}: {type(e).__name__}")
            continue
        put(ck, n)
        try:  # Datei-Cache für den nächsten Ausfall
            data = json.loads(OSM_CACHE.read_text()) if OSM_CACHE.exists() else {}
            data[file_key] = {"value": n, "at": time.strftime("%Y-%m-%d")}
            OSM_CACHE.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        except Exception:  # noqa: BLE001
            pass
        return n
    try:  # beide Endpunkte down: letzter bekannter Wert
        return json.loads(OSM_CACHE.read_text()).get(file_key, {}).get("value") if OSM_CACHE.exists() else None
    except Exception:  # noqa: BLE001
        return None


async def public_signals(store: Store, region: str, role: str) -> list[dict]:
    fx = _fixture("public_population.json")
    profile = _profile(store, role)
    near = nearby(region, profile)
    src = fx["elsewhere"].get(region, dict(source="Statistik Austria", url=fx["url"], period=fx["period"]))
    out = [dict(source=src["source"], kind="public", region=name, role="", metric="einwohner", value=float(n),
                period=src["period"], url=src["url"], note=f"Catchment {region}: {name}, about {n:,} residents")
           for name, n in fx["districts"].get(region, []) if not profile or any(name.startswith(p) for p in near)]
    osm_filter, metric, what = OSM.get((profile or {}).get("key", ""), OSM["pv-monteur"] if not profile else (None, "", ""))
    if osm_filter and (n := await overpass_count(store, region, osm_filter)) is not None:
        out.append(dict(source="OpenStreetMap", kind="public", region=region, role=role, metric=metric, value=float(n),
                        period=time.strftime("%Y-%m"), url="https://www.openstreetmap.org/", note=f"{n} {what}"))
    return out


def _profile_key(store: Store | None, role: str) -> str:
    try:
        from server.slices.suche_brain import profile_for
        p = profile_for(store, role) if store is not None else None
        return p["key"] if p else ""
    except Exception:  # noqa: BLE001
        return ""


def _profile(store: Store | None, role: str) -> dict | None:
    if store is None or not role:
        return None
    from server.slices.suche_brain import profile_for
    return profile_for(store, role)


def nearby(region: str, profile: dict | None = None) -> list[str]:
    """Einzugsgebiet: Orte aus places.json, die im Profil-Radius (Rad/Öffis/Auto) liegen. Mindestens die Region selbst."""
    if not profile:
        return NEARBY.get(region, [region])
    from server.slices.suche_brain import PLACES, travel_min
    mode, limit = profile.get("catchment_mode", "car"), profile.get("catchment_min", 30)
    places = [p for p in PLACES.get(region, {}) if not p.startswith("_") and p != region and (travel_min(region, p, mode) or 999) <= limit]
    return [region, *places]


_PUBLIC = ("studen", "einwohner", "bevölkerung", "ausbildung", "schule", "absolvent", "lehrling")
_JOBS = ("stellen", "jobs", "job ", "karriere", "inserat", "rider", "gehalt", "lohn")


def _kind_of(query: str) -> str:
    q = query.lower()
    return "public" if any(k in q for k in _PUBLIC) else "jobs" if any(k in q for k in _JOBS) else "market"


def fallback(kind: str, region: str, role: str, store: Store | None = None) -> list[dict]:
    try:  # Demo-Fälle (suche_fixtures), wenn Rolle passt
        case = suche_fixtures.pick(region, role)
        r, c = role.lower(), case["role"].lower()
        if case["region"].lower() == region.lower() and (r[:4] in c or c[:4] in r):
            return [{**s, "kind": kind, "region": region, "role": role} for s in case["signals"][kind]]
    except Exception:  # noqa: BLE001
        pass
    fx = _fixture("fallback_signals.json")
    key = _profile_key(store, role)
    rows = fx.get("by_role", {}).get(key, {}).get(kind) if key and key != "pv-monteur" else fx[kind]
    return [{**s, "note": s["note"].replace("{region}", region), "kind": kind, "region": region, "role": role} for s in rows or []]


def queries(region: str, role: str, store: Store | None = None, mission: dict | None = None) -> dict[str, list[str]]:
    """Suchbegriffe je Signal-Art, branchenunabhängig: aus dem Profil (signal_queries, industry, role, Einzugsgebiet),
    sonst generische Muster. mission (optional, vom Chef): goal/instructions werden als eigene Suche ergänzt."""
    profile = _profile(store, role)
    industry = (profile or {}).get("industry") or role
    role = (profile or {}).get("role") or role
    out: dict[str, list[str]] = {"market": [], "jobs": [], "public": []}
    for q in (profile or {}).get("signal_queries", []):
        q = q.replace("{region}", region)
        out[_kind_of(q)].append(q)
    out["market"] += [f"Nachfrage {industry} {region} 2027", f"{industry} {region} Trend 2026"]
    out["jobs"] += [f"{role} jobs {region}", f"{role} jobs {region} JobStreet Indeed" if region == "Singapore" else f"{role} Stellen {region} AMS willhaben Indeed"]
    out["jobs"] += [f"{c['name'].removeprefix('Demo: ')} Jobs {region}" for c in (store.all("competitors") if store else [])
                    if c.get("region", "").startswith(region)][:2]
    places = [p for p in nearby(region, profile) if p != region][:2]
    out["public"] += [f"Einwohner {region} {' '.join(places)}".strip()]
    if (profile or {}).get("catchment_mode") == "bike":  # Rad-Jobs: Pool sind vor allem Studierende
        out["public"].insert(0, f"Studierende {region} Anzahl Hochschulen")
    if mission and (extra := f"{mission.get('goal', '')} {mission.get('instructions', '')}".strip()):
        out[_kind_of(extra)].insert(0, f"{extra[:80]} {region}")
    return {k: list(dict.fromkeys(v))[:4] for k, v in out.items()}


# ---------- Grok als Agent: sucht selbst, bewertet und speichert Signale ----------

TOOLS = [
    {"type": "function", "function": {
        "name": "web_search", "description": "Web search (Olostep). Returns hits with URL, title, description.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "save_signal", "description": "Save a signal that affects the forecast for orders or the labour market.",
        "parameters": {"type": "object", "properties": {
            "kind": {"type": "string", "enum": ["market", "jobs"]},
            "source": {"type": "string", "description": "Name of the source, e.g. JobStreet"},
            "metric": {"type": "string", "description": "snake_case, z. B. offene_stellen, pv_foerderung, nachfrage_trend"},
            "value": {"type": ["number", "null"], "description": "A number if there is one (e.g. number of openings)"},
            "period": {"type": "string"},
            "url": {"type": "string"},
            "note": {"type": "string", "description": "1-2 sentences in English on what it means for the forecast, with 'Confidence high/medium/low'"},
        }, "required": ["kind", "source", "metric", "url", "note"]}}},
]


LIVE_PROMPT = (
    "Search X and the web for what happened in the last 7 days that affects hiring {role} in {region}: "
    "companies suddenly recruiting, bonuses, wage moves, strikes, new depots or openings, demand spikes. "
    'Answer only JSON: {{"trends":[{{"note":"one English sentence with numbers if any, plus confidence high/medium/low","url":"source url","source":"X or site name"}}]}} '
    "with 1-4 trends. Only things you actually found, no personal data.")


async def live_trends(store: Store, region: str, role: str, mission: dict | None = None) -> tuple[list[dict], float, str]:
    """Echtzeit-Trends über Grok Live Search (x_search + web_search). Fallback: Demo-Trends aus der Fixture."""
    key = _env("XAI_API_KEY") if os.environ.get("LLM_API", "1") != "0" else ""
    prompt = LIVE_PROMPT.format(role=role, region=region) + (f" Mission: {mission.get('instructions', '')}" if mission else "")
    trends, cost, how = [], 0.0, "stored"
    from server.slices import suche_llm

    if not key or suche_llm.backend() == "cli":
        if suche_llm.backend() == "cli" or "cli" in suche_llm._routes():
            get, put = _cache(store)
            ck = _key("live-cli", region, role, time.strftime("%Y-%m-%d-%H"))
            if (hit := get(ck, 3600)) is not None:
                trends, how = hit, "Grok Build CLI live (cache)"
            else:
                data = await suche_llm.chat_json("You research live hiring trends with web search. End your answer with the JSON object.", prompt,
                                                 store=store, label=f"live trends {role} {region}", web=True, timeout=75)
                trends = [{"note": str(t.get("note", ""))[:300], "url": str(t.get("url") or ""), "source": str(t.get("source") or "Web")}
                          for t in (data or {}).get("trends", []) if isinstance(t, dict) and t.get("note")]
                if trends:
                    put(ck, trends)
                    how = "Grok Build CLI live"
    if key and not trends and not __import__("server.slices.suche_llm", fromlist=["x"]).over_budget():
        get, put = _cache(store)
        ck = _key("live", region, role, time.strftime("%Y-%m-%d" if suche_llm.fast["on"] else "%Y-%m-%d-%H"))  # Demo: einmal pro Tag
        if (hit := get(ck, 3600)) is not None:
            trends, how = hit, "Grok live (cache)"
        else:
            model = _env("XAI_MODEL") or "grok-4.7"
            text = ""
            try:
                async with httpx.AsyncClient(timeout=suche_llm.fast["timeout"] if suche_llm.fast["on"] else TIMEOUT * 3) as http:
                    r = await http.post("https://api.x.ai/v1/responses", headers={"Authorization": f"Bearer {key}"},
                                        json={"model": model, "input": [{"role": "user", "content": prompt}], "tools": [{"type": "x_search"}, {"type": "web_search"}]})
                    if r.status_code >= 400:  # ältere Live-Search-Variante
                        r = await http.post(XAI_URL, headers={"Authorization": f"Bearer {key}"},
                                            json={"model": model, "messages": [{"role": "user", "content": prompt}],
                                                  "search_parameters": {"mode": "on", "sources": [{"type": "x"}, {"type": "web"}], "max_search_results": 10}})
                    r.raise_for_status()
                    data = r.json()
                from server.slices.suche_brain import save_raw
                save_raw(store, "grok_live", "https://api.x.ai/v1/responses", r.text)
                text = data.get("output_text") or ""
                for item in data.get("output") or []:
                    for c in item.get("content") or [] if isinstance(item, dict) else []:
                        if isinstance(c, dict) and c.get("type") in ("output_text", "text"):
                            text += c.get("text", "")
                if not text and data.get("choices"):
                    text = data["choices"][0]["message"].get("content") or ""
                from server.slices import suche_llm
                cost = suche_llm.track(data)
                parsed = json.loads(text[text.find("{"): text.rfind("}") + 1]) if "{" in text else {}
                cites = data.get("citations") or []
                trends = [{"note": str(t.get("note", ""))[:300], "url": str(t.get("url") or (cites[0] if cites else "")), "source": str(t.get("source") or "X")}
                          for t in parsed.get("trends", []) if t.get("note")]
                if trends:
                    put(ck, trends)
                    how = "Grok live"
            except Exception as e:  # noqa: BLE001
                print(f"[suche_inbound] live: {e}")
    if not trends:
        k = _profile_key(store, role) or "food-rider"
        trends = [{**t, "note": t["note"].replace("{region}", region), "url": t["url"].replace("{region}", region)}
                  for t in _fixture("fallback_signals.json").get("x_trends", {}).get(k, [])]
    out = [dict(source=t["source"], kind="market", region=region, role=role, metric="live_trend", value=None, period=time.strftime("%Y-%m-%d"),
                url=t["url"], note=t["note"]) for t in trends]
    return out, round(cost, 3), how


async def grok_agent(store: Store, region: str, role: str, mission: dict | None = None) -> tuple[list[dict], float]:
    """Grok plant die Suchen, liest die Treffer und speichert nur, was belegt ist. ([], 0) ohne Key oder bei Fehler."""
    from server.slices import suche_llm

    if not suche_llm.available() or not _env("OLOSTEP_API_KEY"):
        return [], 0.0
    messages = [
        {"role": "system", "content": (
            "You are the data inbound agent of a field service company. Find public, verifiable signals for the forecast: "
            "kind=market (industry demand, subsidies, season, news) and kind=jobs (open positions for the same role in the region, "
            "count, wages, who is hiring). Use web_search several times with targeted German search terms, then save_signal for 3-6 market "
            "and 2-4 jobs signals, each with a real URL from the hits. No personal data. Write notes in English. At the end say 'done'.\n\n"
            + __import__("server.slices.suche_hirn", fromlist=["x"]).system_prompt("scout", store, region, role))},
        {"role": "user", "content": f"Region: {region} and surroundings ({', '.join(nearby(region, _profile(store, role)))}). Role: {role}. Start 2027.\n"
                                    f"Search ideas: {'; '.join(q for qs in queries(region, role, store, mission).values() for q in qs)}"
                                    + (f"\nMission from the lead: {mission.get('goal', '')}. {mission.get('instructions', '')}" if mission else "")},
    ]
    limit = float((mission or {}).get("budget_eur") or 1.0)
    saved, cost = [], 0.0
    try:
        steps = suche_llm.max_steps(8)
        if True:
            for step in range(steps):
                if cost >= limit:
                    break
                data = await suche_llm.complete(messages, tools=TOOLS, store=store, label=f"Scout step {step + 1}", timeout=90)
                if data is None:
                    break
                from server.slices.suche_brain import save_raw
                save_raw(store, "grok", "grok:" + data.get("via", ""), json.dumps(data["choices"][0]["message"], ensure_ascii=False))
                cost += suche_llm.cost_of(data)
                msg = data["choices"][0]["message"]
                messages.append(msg)
                calls = msg.get("tool_calls") or []
                if not calls:
                    break
                for call in calls:
                    args = json.loads(call["function"].get("arguments") or "{}")
                    if call["function"]["name"] == "web_search":
                        result = await olostep_search(store, args.get("query", ""))
                        cost += EUR_PER_OLOSTEP_CALL
                    else:
                        saved.append(dict(source=args.get("source", ""), kind=args.get("kind", "market") if args.get("kind") in ("market", "jobs") else "market",
                                          region=region, role=role, metric=args.get("metric", ""), value=_num(args.get("value")),
                                          period=str(args.get("period", "")), url=args.get("url", ""), note=args.get("note", "")))
                        result = {"ok": True}
                    messages.append({"role": "tool", "tool_call_id": call["id"], "content": json.dumps(result, ensure_ascii=False)[:6000]})
    except Exception as e:  # noqa: BLE001
        print(f"[suche_inbound] grok: {e}")
    return saved, round(cost, 3)


async def plain_search(store: Store, region: str, role: str, mission: dict | None = None) -> tuple[list[dict], float]:
    """Ohne Grok: Suchbegriffe aus dem Profil über Olostep, Treffer direkt als Signale."""
    out, cost, seen = [], 0.0, set()
    for kind, qs in queries(region, role, store, mission).items():
        results = [await olostep_search(store, q, 4) for q in qs]  # nacheinander, parallel gibt Olostep 429
        cost += EUR_PER_OLOSTEP_CALL * len(qs) if _env("OLOSTEP_API_KEY") else 0
        for q, hits in zip(qs, results):
            for h in [h for h in hits if h["url"].rstrip("/") not in seen][:2]:
                seen.add(h["url"].rstrip("/"))
                out.append(dict(source=httpx.URL(h["url"]).host if h["url"] else "Web", kind=kind, region=region, role=role,
                                metric={"market": "treffer", "jobs": "stellenanzeige"}.get(kind, "pool_treffer"), value=None, period=time.strftime("%Y-%m"),
                                url=h["url"], note=f"{h['title']}: {h['description'][:200]} (search: {q})"))
    return out, cost


# ---------- Refresh ----------

_locks: dict[str, asyncio.Lock] = {}


async def refresh(store: Store, region: str, role: str, mission: dict | None = None) -> dict:
    """mission (optional, vom Chef-Agent): goal, instructions fließen in Suchbegriffe und Grok-Prompt, budget_eur deckelt die Kosten."""
    region, role = region.strip() or "Singapore", role.strip() or "Food-Rider"
    lock = _locks.setdefault(region.lower(), asyncio.Lock())
    waited, asked_at = lock.locked(), time.time()
    async with lock:
        if waited:  # ein anderer Refresh lief gerade: dessen Ergebnis nehmen statt alles noch einmal zu bezahlen
            new = [s for s in store.all("signals") if s.get("region", "").lower() == region.lower() and s["at"] >= asked_at - 60]
            if new:
                counts = {k: sum(s["kind"] == k for s in new) for k in ("market", "jobs", "public")}
                return {"region": region, "role": role, "new": 0, **counts, "how": "just refreshed by another agent", "cost_eur": 0.0}
        budget = await ensure_budget(store, region)
        paid_ok = budget is None or budget["monthly_eur"] - budget["spent_eur"] >= 1
        found, cost = await grok_agent(store, region, role, mission) if paid_ok else ([], 0.0)
        how = "Grok + Olostep" if paid_ok else "standing budget used up"
        if not found and paid_ok:
            found, cost = await plain_search(store, region, role, mission)
            how = "Olostep" if _env("OLOSTEP_API_KEY") else "stored data"
        for kind in ("market", "jobs"):
            if not any(s["kind"] == kind for s in found):
                found += fallback(kind, region, role, store)
                how += "" if "stored data" in how else f", {kind} from stored data"
        live, live_cost, live_how = await live_trends(store, region, role, mission)
        found += live
        cost += live_cost
        how += f", X/web trends: {live_how}"
        found += await public_signals(store, region, role)
        seen = {(s["kind"], s["region"], s["metric"], s["url"] or s["source"]) for s in store.all("signals")}
        new = []
        for s in found:
            k = (s["kind"], s["region"], s["metric"], s["url"] or s["source"])
            if k in seen:
                continue
            seen.add(k)
            new.append(await store.add("signals", s))
        counts = {k: sum(s["kind"] == k for s in new) for k in ("market", "jobs", "public")}
        text = f"Signals for {role} in {region}: {counts['market']} market, {counts['jobs']} job market, {counts['public']} public figures ({how})"
        if budget is not None:
            await spend(store, region, cost, text)
        else:
            await store.add("activities", dict(agent="suche", text=text, cost_eur=cost))
        return {"region": region, "role": role, "new": len(new), **counts, "how": how, "cost_eur": cost}


def summary(store: Store, region: str = "", role: str = "") -> dict:
    def match(s):
        return (not region or region.lower() in s["region"].lower() or s["kind"] == "public") and \
               (not role or not s["role"] or role.lower() in s["role"].lower())

    sigs = [s for s in store.all("signals") if match(s)]
    jobs = sorted((s for s in sigs if s["kind"] == "company" and s["metric"] == "jobs_per_week" and s["value"] is not None), key=lambda s: s["period"])
    staff = sorted((s for s in sigs if s["kind"] == "company" and s["metric"] == "available_staff" and s["value"] is not None), key=lambda s: s["period"])
    company = None
    if jobs:
        vals = [s["value"] for s in jobs]
        n = min(4, len(vals))
        first, last = sum(vals[:n]) / n, sum(vals[-n:]) / n
        change = round((last - first) / first * 100) if first else None
        company = {"weeks": len(vals), "from": jobs[0]["period"], "to": jobs[-1]["period"], "first_avg": round(first, 1),
                   "last_avg": round(last, 1), "latest": vals[-1], "change_pct": change,
                   "available_staff": staff[-1]["value"] if staff else None}
    market = [s for s in sigs if s["kind"] == "market"]
    jobmarket = [s for s in sigs if s["kind"] == "jobs"]
    open_jobs = sum(s["value"] or 0 for s in jobmarket if s["metric"] == "offene_stellen")
    population = sum(s["value"] or 0 for s in sigs if s["kind"] == "public" and s["metric"] == "einwohner")
    parts = []
    if company:
        parts.append(f"orders from {company['first_avg']:g} to {company['last_avg']:g} a week ({company['change_pct']:+d}%)" if company["change_pct"] is not None else "")
    if market:
        parts.append(f"{len(market)} market signals")
    if jobmarket:
        parts.append(f"{len(jobmarket)} job market signals" + (f", about {open_jobs:g} open positions" if open_jobs else ""))
    if population:
        parts.append(f"catchment about {population:,.0f} residents")
    return {"region": region, "role": role, "company": company, "market": len(market), "jobs": len(jobmarket),
            "open_jobs": open_jobs, "population": population, "text": "; ".join(p for p in parts if p) or "No signals yet.",
            "notes": [{"kind": s["kind"], "source": s["source"], "note": s["note"], "url": s["url"]} for s in market + jobmarket][:10]}


# ---------- Router und Listener (gleiche Signatur wie die Slices) ----------


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.post("/import", operation_id="import_company_data",
              description="Company data as CSV (multipart 'file' or text/csv) or a JSON list. Columns e.g. region, role, week, jobs, available_staff.")
    async def import_(request: Request) -> dict:
        ctype = request.headers.get("content-type", "")
        try:
            if ctype.startswith("multipart/"):
                form = await request.form()
                upload = form.get("file") or next(iter(form.values()), None)
                if upload is None:
                    raise HTTPException(400, "Keine Datei im Upload (Feld 'file')")
                text = (await upload.read()).decode("utf-8-sig") if hasattr(upload, "read") else str(upload)
                name = getattr(upload, "filename", "") or "Upload"
                rows = list(csv.DictReader(io.StringIO(text), delimiter=";" if text.count(";") > text.count(",") else ","))
            elif "json" in ctype:
                body = await request.json()
                rows = body if isinstance(body, list) else body.get("rows", [])
                name = "JSON-Import"
            else:
                text = (await request.body()).decode("utf-8-sig")
                rows, name = list(csv.DictReader(io.StringIO(text))), "CSV-Import"
        except HTTPException:
            raise
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"Could not read the data: {e}") from None
        if not rows:
            raise HTTPException(400, "No rows found")
        return await import_rows(store, rows, f"company data ({name})")

    @api.post("/import/demo", operation_id="import_demo_company_data", description="Import demo company data, case by region/role (default Food-Rider Singapore).")
    async def import_demo(region: str = "", role: str = "") -> dict:
        path = suche_fixtures.pick(region, role)["csv"]
        return await import_rows(store, list(csv.DictReader(path.open())), f"company data ({path.name})")

    @api.post("/signals/refresh", operation_id="refresh_signals", description="Fetch market, job market and public signals for a region and role.")
    async def signals_refresh(body: dict) -> dict:
        return await refresh(store, str(body.get("region", "")), str(body.get("role", "")), body.get("mission") or None)

    @api.get("/signals/summary", operation_id="signals_summary", description="Short summary of the signals for the forecast.")
    async def signals_summary(region: str = "", role: str = "") -> dict:
        return summary(store, region, role)

    return api


def _role_for(store: Store, plan: dict) -> str:
    region = plan.get("region", "").lower()
    for kind in ("needs", "forecasts"):
        for item in reversed(store.all(kind)):
            if item.get("region", "").lower() == region and item.get("role"):
                return item["role"]
    try:
        from server.slices.suche_brain import profile_for
        if p := profile_for(store, plan.get("text", "")):
            return p["role"]
    except Exception:  # noqa: BLE001
        pass
    text = plan.get("text", "").lower()
    return "PV-Monteur" if "photovoltaik" in text or "pv" in text else "Food-Rider"


def listener(store: Store):
    done: set[str] = set()
    started: list[bool] = []

    async def on_change(kind: str, item: dict) -> None:
        """Neuer plan mit Region: einmalig Signale holen (proaktiver Inbound). Beim ersten Lauf Budget Singapore anlegen."""
        if not started:
            started.append(True)
            for region in DEFAULT_BUDGET:
                await ensure_budget(store, region)
        if kind != "plans" or not item.get("region") or item["id"] in done:
            return
        done.add(item["id"])
        if os.environ.get("INBOUND_AUTO", "1") == "0":
            return
        region, role = item["region"], _role_for(store, item)
        await store.add("activities", dict(agent="suche", text=f"New plan for {region}: fetching market and job signals", cost_eur=0))
        try:
            await refresh(store, region, role)
        except Exception as e:  # noqa: BLE001
            print(f"[suche_inbound] refresh für Plan {item['id']}: {e}")

    return on_change
