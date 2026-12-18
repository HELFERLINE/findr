"""Data feeds: weather, events, job market over time, company data from a URL, data quality per case.

Everything becomes `signals` (source, kind, region, role, metric, value, period, url, note) plus an activity; cost via spend().
refresh_all(store, region, role, mission=None) calls all feeds one after another, to stay below Olostep's rate limit.
Endpoints under /api/suche/feeds/...
"""

import asyncio
import csv
import datetime as dt
import io
import json
import os
import re
import time
import uuid
from pathlib import Path
from urllib.parse import quote, urlparse

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.slices import suche_inbound as inbound
from server.store import Store

NAME = "suche"
TIMEOUT = 15
UA = {"User-Agent": "hacker-tom/0.1 (hackathon demo)"}
WEEKDAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]


def _today() -> dt.date:
    return dt.date.today()


def _role_key(store: Store, role: str) -> str:
    key = inbound._profile_key(store, role) or ""
    r = f"{key} {role}".lower()
    if "rider" in r or "food" in r or "liefer" in r:
        return "food-rider"
    if "zustell" in r or "paket" in r or "post" in r:
        return "zusteller"
    if "sanit" in r or "rettung" in r:
        return "sanitaeter"
    if "pv" in r or "monteur" in r or "solar" in r:
        return "pv-monteur"
    return key or r.strip()


async def _save(store: Store, signals: list[dict]) -> list[dict]:
    """Neue Signale speichern; gleiche (source, kind, region, role, metric, period, url) werden übersprungen."""
    def k(s):
        return (s.get("source"), s.get("kind"), (s.get("region") or "").lower(), (s.get("role") or "").lower(), s.get("metric"), s.get("period"), s.get("url"))
    seen = {k(s) for s in store.all("signals")}
    out = []
    for s in signals:
        if k(s) in seen:
            continue
        seen.add(k(s))
        out.append(await store.add("signals", s))
    return out


async def _log(store: Store, region: str, eur: float, text: str) -> None:
    if eur > 0 and await inbound.spend(store, region, eur, text):
        return
    if eur <= 0:
        await store.add("activities", dict(agent="suche", text=text, cost_eur=0))


async def _http_json(url: str, **kw) -> dict | None:
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, headers=UA) as http:
            r = await http.get(url, **kw)
            r.raise_for_status()
            return r.json()
    except Exception as e:  # noqa: BLE001
        print(f"[suche_feeds] {urlparse(url).hostname}: {type(e).__name__}")
        return None


# ---------- Ort ----------


async def geocode(store: Store, region: str) -> tuple[float, float] | None:
    if region in inbound.COORDS:
        return inbound.COORDS[region]
    get, put = inbound._cache(store)
    ck = inbound._key("geocode", region)
    if (hit := get(ck, 30 * 24 * 3600)) is not None:
        return tuple(hit) if hit else None
    data = await _http_json("https://geocoding-api.open-meteo.com/v1/search", params={"name": region, "count": 1, "language": "de", "country": "AT"})
    res = (data or {}).get("results") or []
    pos = (res[0]["latitude"], res[0]["longitude"]) if res else None
    if data is not None:
        put(ck, list(pos) if pos else [])
    return pos


# ---------- 1. Wetter ----------


def _weather_effect(key: str, d: dict) -> tuple[str, str] | None:
    """(metric, Satz) wenn der Tag die Nachfrage oder die Arbeit verändert."""
    rain, snow, tmax, tmin = d["rain"] or 0, d["snow"] or 0, d["tmax"], d["tmin"]
    if key == "food-rider":
        if snow >= 1:
            return "weather_snow", f"snow ({snow:g} cm): many more delivery orders, fewer riders on the road"
        if rain >= 2:
            return "weather_rain", f"rain ({rain:g} mm): more delivery orders in the evening"
        if tmax is not None and tmax <= 3:
            return "weather_cold", f"cold (max {tmax:g} °C): people stay home and order"
    elif key == "zusteller":
        if tmin is not None and tmin <= 0 and (rain + snow) > 0:
            return "weather_ice", f"black ice risk (min {tmin:g} °C with precipitation): slower routes, plan extra drivers"
        if snow >= 2:
            return "weather_snow", f"snow ({snow:g} cm): slower routes, plan extra drivers"
        if tmax is not None and tmax >= 30:
            return "weather_heat", f"heat ({tmax:g} °C): shorter shifts, plan extra drivers"
    else:
        if snow >= 2 or (tmin is not None and tmin <= -5):
            return "weather_hard", f"snow or frost (min {tmin:g} °C): outdoor work slows down"
        if rain >= 8:
            return "weather_rain", f"heavy rain ({rain:g} mm): outdoor work may move"
    return None


async def weather(store: Store, region: str, role: str) -> list[dict]:
    """Open-Meteo 7-Tage-Prognose (ohne Key) → Signale für Nachfragespitzen. Kostenlos, gecacht 3 h."""
    pos = await geocode(store, region)
    if pos is None:
        return []
    get, put = inbound._cache(store)
    ck = inbound._key("open-meteo", round(pos[0], 2), round(pos[1], 2), _today().isoformat())
    days = get(ck, 3 * 3600)
    if days is None:
        data = await _http_json("https://api.open-meteo.com/v1/forecast", params={
            "latitude": pos[0], "longitude": pos[1], "timezone": "auto", "forecast_days": 7,
            "daily": "temperature_2m_max,temperature_2m_min,rain_sum,snowfall_sum,precipitation_sum"})
        if not data or "daily" not in data:
            return []
        dd = data["daily"]
        days = [dict(date=dd["time"][i], tmax=dd["temperature_2m_max"][i], tmin=dd["temperature_2m_min"][i],
                     rain=dd["rain_sum"][i], snow=dd["snowfall_sum"][i]) for i in range(len(dd["time"]))]
        put(ck, days)
    key = _role_key(store, role)
    url = f"https://open-meteo.com/en/docs#latitude={pos[0]:.2f}&longitude={pos[1]:.2f}"
    out = []
    for d in days:
        effect = _weather_effect(key, d)
        if effect:
            day = dt.date.fromisoformat(d["date"])
            out.append(dict(source="Open-Meteo", kind="market", region=region, role=role, metric=effect[0], value=d["rain"] or d["snow"] or d["tmax"],
                            period=d["date"], url=url, note=f"Demand spike {WEEKDAY[day.weekday()]} {day:%d %b}: {effect[1]}."))
    spikes = len(out)
    spike_days = ", ".join(s["period"][5:] for s in out)
    out.append(dict(source="Open-Meteo", kind="market", region=region, role=role, metric="weather_spike_days_7d", value=spikes, period=_today().isoformat(), url=url,
                    note=f"Next 7 days in {region}: {spikes} day(s) with weather that changes demand or work"
                         + (f" ({spike_days})." if spikes else ".")))
    new = await _save(store, out)
    await _log(store, region, 0, f"Weather feed {region}: {spikes} spike day(s) in the next 7 days, {len(new)} new signals (Open-Meteo)")
    return new


# ---------- 2. Events ----------

CALENDAR = json.loads((Path(__file__).resolve().parents[2] / "data" / "research" / "calendar.json").read_text())
HOLIDAYS = {  # feste österreichische Feiertage und Tage mit vielen Bestellungen
    "12-24": "Christmas Eve", "12-25": "Christmas Day", "12-26": "St Stephen's Day", "12-31": "New Year's Eve",
    "01-01": "New Year's Day", "01-06": "Epiphany", "05-01": "Labour Day", "08-15": "Assumption Day",
    "10-26": "National Day", "11-01": "All Saints' Day", "12-08": "Immaculate Conception",
}
MONTHS = {"jänner": 1, "januar": 1, "jan": 1, "februar": 2, "feb": 2, "märz": 3, "april": 4, "apr": 4, "mai": 5, "juni": 6, "juli": 7,
          "august": 8, "aug": 8, "september": 9, "sept": 9, "sep": 9, "oktober": 10, "okt": 10, "november": 11, "nov": 11, "dezember": 12, "dez": 12,
          "january": 1, "february": 2, "march": 3, "may": 5, "june": 6, "july": 7, "october": 10, "december": 12, "dec": 12}
EVENT_WORDS = re.compile(r"konzert|festival|messe|markt|ball|silvester|match|spiel|derby|heimspiel|marathon|lauf|party|semester|show|fest|eishockey|fußball|sturm|gak|99ers", re.I)


def _dates(text: str, today: dt.date) -> list[dt.date]:
    out = []
    for d, m, y in re.findall(r"\b(\d{1,2})\.\s?(\d{1,2})\.(\d{2,4})?", text):
        out.append((int(d), int(m), int(y) if y else None))
    for d, mname, y in re.findall(r"\b(\d{1,2})\.?\s+(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?\s*(\d{4})?", text, re.I):
        out.append((int(d), MONTHS[mname.lower()], int(y) if y else None))
    dates = []
    for d, m, y in out:
        if y is not None and y < 100:
            y += 2000
        for year in ([y] if y else [today.year, today.year + 1]):
            try:
                day = dt.date(year, m, d)
            except ValueError:
                continue
            if today <= day <= today + dt.timedelta(days=28):
                dates.append(day)
                break
    return sorted(set(dates))


def _event_queries(region: str, role_key: str, today: dt.date) -> list[str]:
    end = today + dt.timedelta(days=28)
    months = " ".join(sorted({["Jänner", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"][m.month - 1] for m in (today, end)}))
    q = [f"Veranstaltungen {region} {months} {end.year}", f"{region} Konzerte Messe Termine {months} {end.year}"]
    if role_key in ("food-rider", "zusteller"):
        q.append(f"{region} Heimspiel Fußball Eishockey Termine {months}")
    return q


async def events(store: Store, region: str, role: str, max_searches: int = 3) -> list[dict]:
    """Veranstaltungen der nächsten 4 Wochen (Olostep-Suche in Stadt- und Event-Kalendern) plus Feiertage → demand spikes."""
    today = _today()
    key = _role_key(store, role)
    out = []
    for i in range(29):  # Feiertage sind sicher
        day = today + dt.timedelta(days=i)
        own = CALENDAR["public_holidays"].get(region)
        if (name := own.get(day.isoformat()) if own else HOLIDAYS.get(f"{day:%m-%d}")):
            why = "restaurants closed, delivery orders peak" if key == "food-rider" else "no or reduced service, plan shifts around it"
            out.append(dict(source=f"Public holidays {region}" if own else "Austrian public holidays", kind="market", region=region, role=role, metric="event_holiday", value=None,
                            period=day.isoformat(), url="https://www.mom.gov.sg/employment-practices/public-holidays" if own else "https://www.help.gv.at/linkaufgaben/feiertage",
                            note=f"Demand spike {WEEKDAY[day.weekday()]} {day:%d %b}: {name}, {why}."))
    searches = 0
    for q in _event_queries(region, key, today)[:max_searches]:
        hits = await inbound.olostep_search(store, q, limit=8)
        searches += 1
        for h in hits:
            text = f"{h['title']} {h['description']}"
            dates = _dates(text, today)
            if not dates or not EVENT_WORDS.search(text):
                continue
            day = dates[0]
            out.append(dict(source=urlparse(h["url"]).hostname or "web", kind="market", region=region, role=role, metric="event",
                            value=None, period=day.isoformat(), url=h["url"],
                            note=f"Demand spike {WEEKDAY[day.weekday()]} {day:%d %b}: {h['title'][:120]} (search: {q})"))
    new = await _save(store, out)
    found = sum(1 for s in out if s["metric"] == "event")
    cost = searches * inbound.EUR_PER_OLOSTEP_CALL if inbound._env("OLOSTEP_API_KEY") else 0
    await _log(store, region, cost, f"Event feed {region}: {found} events with a date in the next 4 weeks, "
                                    f"{len(out) - found} holidays, {len(new)} new signals ({searches} Olostep searches)")
    return new


# ---------- 3. Jobmarkt als Zeitreihe ----------

TERMS = {  # Fallback, wenn das Profil keine job_terms hat
    "food-rider": ["Essenszusteller", "Fahrradkurier", "Rider", "Lieferfahrer", "food delivery"],
    "pv-monteur": ["PV Monteur", "Photovoltaik Monteur", "Solarteur", "Elektriker Photovoltaik"],
    "sanitaeter": ["Rettungssanitäter", "Notfallsanitäter", "Sanitäter"],
    "zusteller": ["Paketzusteller", "Zusteller", "Auslieferungsfahrer"],
}
JS_BOARDS = {"AMS eJob-Room"}  # rendert per JavaScript, Zählung über Scrape nicht verlässlich
BOARDS = {
    "karriere.at": lambda t, r: f"https://www.karriere.at/jobs/{quote(t.lower().replace(' ', '-'))}/{quote(r.lower())}",
    "willhaben": lambda t, r: f"https://www.willhaben.at/jobs/suche?keyword={quote(t)}&location={quote(r)}",
    "Indeed": lambda t, r: f"https://at.indeed.com/jobs?q={quote(t)}&l={quote(r)}",
    "AMS eJob-Room": lambda t, r: f"https://jobs.ams.at/public/emps/jobs?query={quote(t)}&location={quote(r)}",
}
SINGAPORE_BOARDS = {
    "JobStreet": lambda t, r: f"https://sg.jobstreet.com/{quote(t.lower().replace(' ', '-'))}-jobs",
    "Indeed": lambda t, r: f"https://sg.indeed.com/jobs?q={quote(t)}&l={quote(r)}",
}
NONE_FOUND = re.compile(r"keine (aktuellen )?(jobs|stellen|ergebnisse|treffer)|no jobs found|0 (jobs|stellen|ergebnisse)", re.I)
COUNT = re.compile(r"(\d{1,3}(?:[.,]\d{3})*|\d+)\s+(?:passende\s+|aktuelle\s+|offene\s+)?(?:Jobs|Stellen|Stellenangebote|Ergebnisse|Treffer|Jobangebote)\b", re.I)


async def olostep_scrape(store: Store, url: str) -> str | None:
    """Seite als Markdown über Olostep, gecacht 12 h. None bei Fehler oder ohne Key."""
    key = inbound._env("OLOSTEP_API_KEY")
    if not key:
        return None
    get, put = inbound._cache(store)
    ck = inbound._key("olostep-scrape", url)
    if (hit := get(ck, 12 * 3600)) is not None:
        return hit
    try:
        async with httpx.AsyncClient(timeout=60) as http:
            r = await http.post(f"{inbound.OLOSTEP}/scrapes", headers={"Authorization": f"Bearer {key}"},
                                json={"url_to_scrape": url, "formats": ["markdown"]})
            r.raise_for_status()
            md = (r.json().get("result") or {}).get("markdown_content") or ""
    except Exception as e:  # noqa: BLE001
        print(f"[suche_feeds] olostep scrape {urlparse(url).hostname}: {type(e).__name__}")
        return None
    from server.slices.suche_brain import save_raw
    save_raw(store, "olostep-scrape", url, md)
    put(ck, md)
    return md


def count_jobs(md: str) -> int | None:
    if NONE_FOUND.search(md):
        return 0
    nums = [int(re.sub(r"[.,]", "", m)) for m in COUNT.findall(md)]
    nums = [n for n in nums if n < 100000]
    return max(nums) if nums else None


def job_terms(store: Store, role: str) -> list[str]:
    """Suchbegriffe für Jobbörsen: aus dem Profil (job_terms), sonst Fallback je Rolle, sonst die Rolle selbst."""
    profile = inbound._profile(store, role)
    terms = (profile or {}).get("job_terms") or TERMS.get(_role_key(store, role)) or [role]
    return list(dict.fromkeys(t for t in terms if t))[:6]


async def jobs(store: Store, region: str, role: str) -> list[dict]:
    """Offene Stellen für Rolle und Region je Jobbörse, summiert über die Suchbegriffe des Profils, heute als Punkt einer Zeitreihe."""
    terms = job_terms(store, role)
    today = _today().isoformat()
    out, calls, counts, unmeasurable = [], 0, {}, []
    for board, make in (SINGAPORE_BOARDS if region == "Singapore" else BOARDS).items():
        per_term: dict[str, int] = {}
        for term in terms:
            url = make(term, region)
            md = await olostep_scrape(store, url)
            calls += md is not None
            n = count_jobs(md) if md else None
            if n is None or (n == 0 and board in JS_BOARDS):
                continue
            per_term[term] = n
        url = make(terms[0], region)
        if not per_term:
            unmeasurable.append(board)
            out.append(dict(source=board, kind="jobs", region=region, role=role, metric="open_jobs", value=None, period=today, url=url,
                            note=f"not measurable: {board} " + ("renders its results with JavaScript" if board in JS_BOARDS else "returned no readable count")
                                 + f" for {', '.join(terms)} in {region}."))
            continue
        n = sum(per_term.values())
        counts[board] = n
        detail = ", ".join(f"{t} {c}" for t, c in per_term.items())
        out.append(dict(source=board, kind="jobs", region=region, role=role, metric="open_jobs", value=n, period=today, url=url,
                        note=f"{n} open positions in {region} on {board} today ({detail}; terms can overlap)."))
    if counts:
        total = sum(counts.values())
        prev = [s for s in store.all("signals") if s["metric"] == "open_jobs_total" and s["region"].lower() == region.lower()
                and s["role"].lower() == role.lower() and s["period"] < today and s["value"] is not None]
        trend = f", was {prev[-1]['value']:g} on {prev[-1]['period']}" if prev else ", first data point"
        out.append(dict(source="Job market feed", kind="jobs", region=region, role=role, metric="open_jobs_total", value=total, period=today, url="",
                        note=f"{total} open positions for {role} in {region} today across {', '.join(f'{b} {n}' for b, n in counts.items())}{trend}"
                             + (f"; not measurable: {', '.join(unmeasurable)}." if unmeasurable else ".")))
    new = await _save(store, out)
    await _log(store, region, calls * inbound.EUR_PER_OLOSTEP_CALL,
               f"Job market feed {region} / {role}: " + (", ".join(f"{b} {n}" for b, n in counts.items()) or "no counts readable")
               + (f", not measurable: {', '.join(unmeasurable)}" if unmeasurable else "") + f" ({calls} pages read, terms: {', '.join(terms)})")
    return new


# ---------- 4. Firmendaten von einer URL ----------


def _csv_url(url: str) -> str:
    """Google-Sheets-Link → öffentlicher CSV-Export."""
    m = re.search(r"docs\.google\.com/spreadsheets/d/([\w-]+)", url)
    if not m:
        return url
    gid = re.search(r"[#&?]gid=(\d+)", url)
    return f"https://docs.google.com/spreadsheets/d/{m.group(1)}/export?format=csv" + (f"&gid={gid.group(1)}" if gid else "")


async def connect_source(store: Store, url: str, region: str = "", role: str = "") -> dict:
    """Firmendaten von einer URL (CSV, JSON-Liste oder öffentliches Google Sheet) laden, wie /api/suche/import."""
    src = _csv_url(url.strip())
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT, headers=UA, follow_redirects=True) as http:
            r = await http.get(src)
            r.raise_for_status()
    except Exception as e:  # noqa: BLE001
        raise ValueError(f"Could not load {urlparse(src).hostname}: {type(e).__name__}") from None
    text = r.text.lstrip("﻿")
    if text.lstrip().startswith(("[", "{")):
        data = json.loads(text)
        rows = data if isinstance(data, list) else data.get("rows") or data.get("data") or []
    elif text.lstrip().lower().startswith("<"):
        raise ValueError("The link returns a web page, not CSV. For Google Sheets: share as 'anyone with the link'.")
    else:
        sample = text[:2000]
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t") if sample else csv.excel
        rows = list(csv.DictReader(io.StringIO(text), dialect=dialect))
    if not rows:
        raise ValueError("No rows found")
    for row in rows:
        if region and not row.get("region"):
            row["region"] = region
        if role and not row.get("role"):
            row["role"] = role
    host = urlparse(url).hostname or "url"
    signals = inbound.rows_to_signals(rows, f"connected source ({host})")
    for s in signals:
        s["url"] = url
        s["note"] = f"company data from {host}"
    for s in signals:
        await store.add("signals", s)
    where = ", ".join(sorted({f"{s['region']} {s['role']}".strip() for s in signals})) or "no region"
    await store.add("activities", dict(agent="suche", text=f"Connected data source {host}: {len(rows)} rows, {len(signals)} signals ({where})", cost_eur=0))
    return {"rows": len(rows), "signals": len(signals), "url": src}


# ---------- 6. Datenqualität ----------


def coverage(store: Store, region: str = "Singapore", role: str = "") -> dict:
    """Was wir über den Fall wissen: Signale je kind und source, jüngstes Datum, Lücken."""
    r, ro = region.lower(), role.lower()
    sigs = [s for s in store.all("signals") if (s.get("region") or "").lower() in (r, "")
            and (not ro or not s.get("role") or ro in s["role"].lower() or s["role"].lower() in ro)]
    by_kind: dict[str, dict] = {}
    for s in sigs:
        k = by_kind.setdefault(s["kind"], {"count": 0, "sources": {}, "latest_at": 0, "latest_period": ""})
        k["count"] += 1
        k["sources"][s["source"]] = k["sources"].get(s["source"], 0) + 1
        k["latest_at"] = max(k["latest_at"], s["at"])
        k["latest_period"] = max(k["latest_period"], s.get("period") or "")
    for k in by_kind.values():
        k["latest"] = dt.datetime.fromtimestamp(k.pop("latest_at")).isoformat(timespec="minutes")
    metrics = {s["metric"] for s in sigs}
    text = " ".join(f"{s.get('metric', '')} {s.get('note', '')}" for s in sigs).lower()
    company = next((c for c in store.all("companies") if any(r in loc.lower() for loc in c.get("locations", []))), None)
    gaps = []
    if "company" not in by_kind:
        gaps.append("no company data (import or connect a source)")
    if not metrics & {"event", "event_holiday"}:
        gaps.append("no event data")
    if not any(m.startswith("weather") for m in metrics):
        gaps.append("no weather data")
    if not metrics & {"open_jobs", "open_jobs_total"}:
        gaps.append("no job counts")
    else:
        days = {s["period"] for s in sigs if s["metric"] == "open_jobs_total"}
        if len(days) < 2:
            gaps.append("job counts from one day only, no trend yet")
    if not (company and company.get("wage_range")) and not re.search(r"lohn|gehalt|wage|€\s?\d|\d\s?(€|euro)", text):
        gaps.append("wage unknown")
    if "public" not in by_kind:
        gaps.append("no public figures (population, students)")
    if "market" not in by_kind:
        gaps.append("no market signals")
    newest = max((s["at"] for s in sigs), default=0)
    if newest and (dt.datetime.now().timestamp() - newest) > 7 * 86400:
        gaps.append("newest signal older than 7 days")
    score = round(100 * (1 - len(gaps) / 9))
    return dict(region=region, role=role, signals=len(sigs), by_kind=by_kind, gaps=gaps, quality=max(0, score),
                text=f"{len(sigs)} signals for {role or 'all roles'} in {region}, quality {max(0, score)}/100"
                     + (f"; gaps: {', '.join(gaps)}" if gaps else "; no gaps"))


# ---------- 7. Alles ----------


SOURCE_TIMEOUT = float(os.environ.get("FEEDS_SOURCE_TIMEOUT_S", "25"))
RUNS: dict[str, dict] = {}  # run_id -> Fortschritt je Quelle (nur im Speicher)


async def refresh_all(store: Store, region: str, role: str = "", mission: dict | None = None, progress: dict | None = None) -> dict:
    """Alle Feeds nacheinander: Wetter, Events, Jobmarkt, Inbound (Markt, öffentliche Zahlen, OSM). Pro Quelle höchstens 25 s.
    progress (optional): wird je Quelle fortgeschrieben (status, signals, seconds, error) für GET /feeds/refresh/status."""
    if not role:
        needs = [n for n in store.all("needs") if n["region"].lower() == region.lower()]
        role = needs[-1]["role"] if needs else ""
    out: dict = {"region": region, "role": role}

    async def run_inbound(store_, region_, role_):
        r = await inbound.refresh(store_, region_, role_, mission)
        return r.get("new", 0) if isinstance(r, dict) else r

    sources = [("weather", weather), ("events", events), ("jobs", jobs), ("inbound", run_inbound)]  # schnelle (oft gecachte) zuerst, Inbound zuletzt
    rows = {name: dict(source=name, status="waiting", signals=None, seconds=None, error="") for name, _ in sources}
    if progress is not None:
        progress["sources"] = list(rows.values())
    for name, fn in sources:
        row = rows[name]
        row["status"] = "running"
        t0 = time.time()
        try:
            job = asyncio.ensure_future(fn(store, region, role))
            r = await asyncio.wait_for(asyncio.shield(job), SOURCE_TIMEOUT)  # nach 25 s weiter zur nächsten Quelle, die Arbeit läuft fertig
            n = len(r) if isinstance(r, list) else r
            out[name] = n
            row.update(status="done", signals=n if isinstance(n, int) else None)
        except asyncio.TimeoutError:
            out[name] = "timeout"
            row.update(status="timeout", error=f"no answer within {SOURCE_TIMEOUT:.0f} s; keeps running in the background and saves its signals later")
            store.running.add(job)
            job.add_done_callback(store.running.discard)
        except Exception as e:  # noqa: BLE001
            out[name] = f"error: {type(e).__name__}"
            row.update(status="error", error=f"{type(e).__name__}: {str(e)[:120]}")
        row["seconds"] = round(time.time() - t0, 1)
    out["coverage"] = coverage(store, region, role)
    return out


async def _run_in_background(store: Store, run_id: str) -> None:
    run = RUNS[run_id]
    try:
        run["result"] = await refresh_all(store, run["region"], run["role"], progress=run)
        run["status"] = "done"
        cov = run["result"].get("coverage") or {}
        await store.add("activities", dict(agent="suche", text=f"Data feeds refreshed for {run['region']}: quality {cov.get('quality', '?')}/100", cost_eur=0))
    except Exception as e:  # noqa: BLE001
        run.update(status="error", error=f"{type(e).__name__}: {str(e)[:160]}")
    finally:
        run["finished_at"] = time.time()


def start_refresh(store: Store, region: str, role: str = "") -> dict:
    """Startet den Refresh im Hintergrund (läuft schon einer für die Region: denselben zurückgeben)."""
    for rid, run in RUNS.items():
        if run["region"].lower() == region.lower() and run["status"] == "running":
            return {"started": False, "run_id": rid, "why": "A refresh for this region is already running."}
    rid = uuid.uuid4().hex[:8]
    RUNS[rid] = dict(run_id=rid, region=region, role=role, status="running", started_at=time.time(), finished_at=None, sources=[], error="")
    task = asyncio.create_task(_run_in_background(store, rid))
    store.running.add(task)
    task.add_done_callback(store.running.discard)
    return {"started": True, "run_id": rid}


# ---------- Router ----------


class FeedBody(BaseModel):
    region: str = "Singapore"
    role: str = ""


class ConnectBody(BaseModel):
    url: str
    region: str = ""
    role: str = ""


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.post("/feeds/refresh", operation_id="suche_feeds_refresh",
              description="Start all data feeds for a region and role in the background (weather, events, job market, market and public signals). "
                          "Answers at once with run_id; progress via GET /feeds/refresh/status.")
    async def post_refresh(body: FeedBody) -> dict:
        return start_refresh(store, body.region, body.role)

    @api.get("/feeds/refresh/status", operation_id="suche_feeds_refresh_status",
             description="Progress of a feeds refresh per source: status, signals, seconds, error. Without run_id: the latest run.")
    async def refresh_status(run_id: str = "") -> dict:
        run = RUNS.get(run_id) if run_id else (max(RUNS.values(), key=lambda r: r["started_at"]) if RUNS else None)
        if run is None:
            return {"status": "none", "sources": []}
        return {k: v for k, v in run.items() if k != "result"} | {"elapsed_s": round((run["finished_at"] or time.time()) - run["started_at"], 1),
                                                                  "coverage": (run.get("result") or {}).get("coverage")}

    @api.post("/feeds/weather", operation_id="suche_feed_weather", description="Open-Meteo 7-day forecast as demand spike signals.")
    async def post_weather(body: FeedBody) -> list[dict]:
        return await weather(store, body.region, body.role)

    @api.post("/feeds/events", operation_id="suche_feed_events", description="Events and holidays in the next 4 weeks as demand spike signals.")
    async def post_events(body: FeedBody) -> list[dict]:
        return await events(store, body.region, body.role)

    @api.post("/feeds/jobs", operation_id="suche_feed_jobs", description="Open positions per job board for role and region, saved as today's point of a time series.")
    async def post_jobs(body: FeedBody) -> list[dict]:
        return await jobs(store, body.region, body.role)

    @api.post("/feeds/connect", operation_id="suche_connect_source", description="Load company data from a URL (CSV, JSON list or public Google Sheet), same processing as /api/suche/import.")
    async def post_connect(body: ConnectBody) -> dict:
        try:
            return await connect_source(store, body.url, body.region, body.role)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @api.get("/feeds/coverage", operation_id="suche_feeds_coverage", description="Data quality for a case: signals per kind and source, newest date, gaps.")
    async def get_coverage(region: str = "Singapore", role: str = "") -> dict:
        return coverage(store, region, role)

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change
