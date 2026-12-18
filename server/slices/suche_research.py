"""Researcher: context-driven demand drivers (weather, holidays, events, university calendar) for a role in a region.

Complements the forecast (damped linear trend in auswertung_rechnen), does not replace it:
1. Hypotheses per profile (Grok if XAI_API_KEY, else data/research/hypotheses.json).
2. External evidence via Olostep search (source, quote, effect size if the snippet names one).
3. Check against company data first (signals kind=company): weekly orders vs historical weather (Open-Meteo archive),
   Austrian holidays, school holidays, university calendar, events. Effect = OLS of orders on trend + feature.
4. Guard against chance: confirmed only with mechanism, effect left after removing the trend, >= 6 weeks per group.
5. For the forecast: changes(store, region, role) -> list of Change dicts (demand_factor), only confirmed/plausible.
Writes drivers (models.Driver).
"""

import json
import math
import re
from datetime import date, timedelta
from pathlib import Path

import httpx
from fastapi import APIRouter
from pydantic import BaseModel

from server.store import Store

NAME = "suche"
DATA = Path(__file__).resolve().parents[2] / "data" / "research"
CACHE = DATA / "cache"
HYPOTHESES = json.loads((DATA / "hypotheses.json").read_text())
CAL = json.loads((DATA / "calendar.json").read_text())
MIN_GROUP = 6
T_SIGNIFICANT = 2.0
TREND_ALIGNED = 0.4
MAX_EUR = 0.5
SHARE_OF_WEEKS = {"rain": 0.5, "payday": 0.25}  # flag only hits part of the weeks; the forecast's demand_factor applies to all
METEO = "https://archive-api.open-meteo.com/v1/archive"


# ---------- Calendar and weather features ----------


def _easter(y: int) -> date:
    a, b, c = y % 19, y // 100, y % 100
    d, e = b // 4, b % 4
    g = (8 * b + 13) // 25
    h = (19 * a + b - d - g + 15) % 30
    i, k = c // 4, c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = (h + l - 7 * m + 114) % 31 + 1
    return date(y, month, day)


def holidays(y: int, region: str = "") -> set[date]:
    if own := CAL["public_holidays"].get(region):
        return {date.fromisoformat(d) for d in own if d.startswith(str(y))}
    e = _easter(y)
    fixed = {date(y, int(md[:2]), int(md[3:])) for md in CAL["fixed_holidays"]}
    return fixed | {e + timedelta(days=d) for d in (1, 39, 50, 60)}


def _ranges(pairs) -> list[tuple[date, date]]:
    return [(date.fromisoformat(a), date.fromisoformat(b)) for a, b, *_ in pairs]


def _state(region: str) -> str:
    return CAL["state_of_region"].get(region, "Steiermark")


def _days(week: date) -> list[date]:
    return [week + timedelta(days=i) for i in range(7)]


def _overlaps(week: date, ranges: list[tuple[date, date]], min_days: int = 3) -> bool:
    return sum(any(a <= d <= b for a, b in ranges) for d in _days(week)) >= min_days


def calendar_feature(test: str, week: date, region: str) -> bool | None:
    """True if the week (Monday) has the property. None if the test needs weather or has no calendar."""
    days = _days(week)
    if test == "holiday":
        return any(d in holidays(d.year, region) for d in days)
    if test == "school_holiday":
        return _overlaps(week, _ranges(([] if region in CAL["public_holidays"] else CAL["school_holidays"]["all"]) + CAL["school_holidays"].get(_state(region), [])))
    if test == "semester_break":
        university = CAL["university_by_region"].get(region, CAL["university"])
        exams = [(date(d.year, int(a[:2]), int(a[3:])), date(d.year, int(b[:2]), int(b[3:]))) for d in days[:1] for a, b in university["exam_ranges"]]
        return sum(d.month in university["break_months"] for d in days) >= 4 or _overlaps(week, exams, 4)
    if test == "payday":
        return any(d.day <= 3 for d in days)
    if test == "events":
        return _overlaps(week, _ranges(CAL["events"].get(region, [])), 1)
    if test == "christmas_peak":
        bf = max(d for d in (date(week.year, 11, x) for x in range(22, 29)) if d.weekday() == 4)
        return _overlaps(week, [(bf - timedelta(days=3), date(week.year, 12, 24))], 3)
    if test == "dark":
        return any(d.month in (11, 12, 1) for d in days)
    if test == "flu":
        return week.month in (12, 1, 2, 3)
    return None


WEATHER_TESTS = {  # test -> (label, rule on weekly weather, threshold text)
    "rain": "rainier half of weeks (weekly rain above the median)",
    "cold": "weekly mean temperature below 8 °C",
    "heat": "at least two days of 30 °C or more",
    "warm": "weekly mean temperature above 10 °C",
}


async def weather(region: str, start: date, end: date) -> dict[date, dict]:
    """Daily weather from the Open-Meteo archive (free, no key), cached per region and range."""
    lat, lon = CAL["coords"].get(region, CAL["coords"]["Singapore"])
    end = min(end, date.today() - timedelta(days=6))
    path = CACHE / f"weather_{region}_{start}_{end}.json"
    if path.exists():
        rows = json.loads(path.read_text())
    else:
        params = dict(latitude=lat, longitude=lon, start_date=str(start), end_date=str(end), timezone="auto",
                      daily="precipitation_sum,temperature_2m_mean,temperature_2m_max")
        try:
            async with httpx.AsyncClient(timeout=20) as http:
                r = await http.get(METEO, params=params)
                r.raise_for_status()
                d = r.json()["daily"]
        except Exception as e:  # noqa: BLE001
            print(f"[suche_research] open-meteo: {e!r}")
            return {}
        rows = [dict(day=t, rain=p, tmean=m, tmax=x) for t, p, m, x in zip(d["time"], d["precipitation_sum"], d["temperature_2m_mean"], d["temperature_2m_max"])]
        CACHE.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(rows))
    return {date.fromisoformat(r["day"]): r for r in rows if r["tmean"] is not None}


def weather_features(weeks: list[date], days: dict[date, dict]) -> dict[str, list[bool | None]]:
    per_week = []
    for w in weeks:
        ds = [days[d] for d in _days(w) if d in days]
        per_week.append(None if len(ds) < 4 else dict(rain=sum(x["rain"] or 0 for x in ds), tmean=sum(x["tmean"] for x in ds) / len(ds),
                                                     hot=sum((x["tmax"] or 0) >= 30 for x in ds)))
    rains = sorted(p["rain"] for p in per_week if p)
    median = rains[len(rains) // 2] if rains else 0
    return {
        "rain": [None if p is None else p["rain"] > median for p in per_week],
        "cold": [None if p is None else p["tmean"] < 8 for p in per_week],
        "heat": [None if p is None else p["hot"] >= 2 for p in per_week],
        "warm": [None if p is None else p["tmean"] > 10 for p in per_week],
    }


# ---------- Company data ----------


def company_series(store: Store, region: str, role: str, metric: str) -> list[tuple[date, float]]:
    rows = {}
    for s in store.all("signals"):
        if s["kind"] == "company" and s["metric"] == metric and s["region"].lower() == region.lower() and s["role"].lower() in (role.lower(), "") and s["value"] is not None:  # no role: read before anyone said who is needed
            try:
                rows[date.fromisoformat(s["period"][:10])] = s["value"]
            except ValueError:
                continue
    return sorted(rows.items())


def _ols(y: list[float], xs: list[list[float]]) -> tuple[list[float], list[float]]:
    """OLS with intercept. Returns coefficients and standard errors (intercept first). Tiny, so no numpy."""
    n, k = len(y), len(xs) + 1
    X = [[1.0, *(x[i] for x in xs)] for i in range(n)]
    xtx = [[sum(X[r][a] * X[r][b] for r in range(n)) for b in range(k)] for a in range(k)]
    xty = [sum(X[r][a] * y[r] for r in range(n)) for a in range(k)]
    inv = _inverse(xtx)
    beta = [sum(inv[a][b] * xty[b] for b in range(k)) for a in range(k)]
    resid = [y[r] - sum(beta[a] * X[r][a] for a in range(k)) for r in range(n)]
    s2 = sum(e * e for e in resid) / max(1, n - k)
    return beta, [math.sqrt(max(0.0, s2 * inv[a][a])) for a in range(k)]


def _inverse(m: list[list[float]]) -> list[list[float]]:
    n = len(m)
    a = [row[:] + [float(i == j) for j in range(n)] for i, row in enumerate(m)]
    for c in range(n):
        p = max(range(c, n), key=lambda r: abs(a[r][c]))
        if abs(a[p][c]) < 1e-12:
            raise ValueError("singular")
        a[c], a[p] = a[p], a[c]
        a[c] = [v / a[c][c] for v in a[c]]
        for r in range(n):
            if r != c:
                a[r] = [v - a[r][c] * w for v, w in zip(a[r], a[c])]
    return [row[n:] for row in a]


def _corr(a: list[float], b: list[float]) -> float:
    ma, mb = sum(a) / len(a), sum(b) / len(b)
    sa = math.sqrt(sum((x - ma) ** 2 for x in a)) or 1
    sb = math.sqrt(sum((x - mb) ** 2 for x in b)) or 1
    return sum((x - ma) * (y - mb) for x, y in zip(a, b)) / (sa * sb)


def test_effect(series: list[tuple[date, float]], flags: list[bool | None]) -> dict:
    """Effect of a weekly flag on the series, raw and after removing the linear trend."""
    pts = [(i, v, f) for i, ((_, v), f) in enumerate(zip(series, flags)) if f is not None]
    on, off = sum(1 for p in pts if p[2]), sum(1 for p in pts if not p[2])
    out = dict(n_on=on, n_off=off, enough=on >= MIN_GROUP and off >= MIN_GROUP)
    if on < 2 or off < 2:
        return out
    t = [float(p[0]) for p in pts]
    y = [p[1] for p in pts]
    f = [float(p[2]) for p in pts]
    mean = sum(y) / len(y)
    (_, raw), (_, raw_se) = _ols(y, [f])
    try:
        (_, _, eff), (_, _, eff_se) = _ols(y, [t, f])
    except ValueError:
        eff, eff_se = 0.0, float("inf")
    out.update(raw_pct=round(raw / mean * 100, 1), raw_t=round(raw / raw_se, 2) if raw_se else 0.0,
               pct=round(eff / mean * 100, 1), t=round(eff / eff_se, 2) if eff_se and eff_se != float("inf") else 0.0,
               se_pct=round(eff_se / mean * 100, 1) if eff_se != float("inf") else None,
               trend_corr=round(_corr(t, f), 2))
    slope = _ols(y, [t])[0][1]
    first_on = next((series[p[0]][0] for p in pts if p[2]), None)
    if out["trend_corr"] > 0 and slope > 0 and first_on:
        out["aligned"] = f"both rise since {first_on.strftime('%B')}; aligned by trend, not by cause."
    else:
        out["aligned"] = "the flag lines up with the trend over the same weeks; aligned by trend, not by cause."
    return out


def judge(h: dict, ext: list[dict], c: dict | None) -> tuple[str, float, float, str]:
    """Status, confidence, effect in %, explanation. Company data wins over external evidence."""
    sign = h["direction"]
    ext_effects = [e["effect_pct"] for e in ext if e.get("effect_pct") is not None]
    prior = (sum(ext_effects) / len(ext_effects)) if ext_effects else sign * h["prior_pct"]
    src = "external evidence" if ext_effects else "prior (no number in sources)"
    against = ext_effects and prior * sign < 0
    if against:
        src += ", which points the other way than the hypothesis"
    if not h.get("mechanism"):
        why = "No mechanism: found by scanning, not by cause."
        if c and "raw_pct" in c:
            why += f" Raw difference {c['raw_pct']:+}% but {c['pct']:+}% after removing the trend (overlap with trend {c['trend_corr']:+})."
            if abs(c["trend_corr"]) >= TREND_ALIGNED:
                why += f" {c['aligned'][0].upper()}{c['aligned'][1:]}"
        return "spurious", 0.8, 0.0, why
    if not c or "pct" not in c:
        return "plausible", 0.4 if ext else 0.2, prior, f"No company weeks to test. Effect from {src}."
    company = f"Company data: {c['pct']:+}% after trend (t={c['t']}, {c['n_on']} vs {c['n_off']} weeks; raw {c['raw_pct']:+}%)."
    by_trend = abs(c["raw_t"]) >= T_SIGNIFICANT and abs(c["t"]) < T_SIGNIFICANT and abs(c["trend_corr"]) >= TREND_ALIGNED
    if by_trend and c["enough"]:
        return "spurious", 0.7, 0.0, f"{company} The raw link disappears once the trend is removed: {c['aligned']}"
    if not c["enough"]:
        extra = " The raw link is mostly the trend." if by_trend else ""
        return "plausible", 0.2 if against or not ext else 0.35, prior, f"{company}{extra} Too few weeks per group (need {MIN_GROUP}); effect from {src}."
    if abs(c["t"]) >= T_SIGNIFICANT and c["pct"] * sign > 0:
        return "confirmed", min(0.9, 0.6 + 0.1 * (abs(c["t"]) - 2) + (0.05 if ext else 0)), c["pct"], company
    if c["pct"] * sign < 0 and abs(c["t"]) >= 1.5:
        return "contradicted", 0.7, c["pct"], f"{company} Opposite of the {src}; company data wins."
    se = c.get("se_pct") or 99
    if abs(prior) > abs(c["pct"]) + 2 * se:
        return "contradicted", 0.6, c["pct"], f"{company} Too small for the {src} ({prior:+.0f}%); company data wins."
    return "plausible", 0.2 if against else 0.3, round((c["pct"] + prior) / 2, 1) if c["pct"] * sign > 0 else prior, f"{company} Not clear enough to confirm; effect from {src}."


MAX_PLAUSIBLE = 30  # |Effekt| ohne starke Firmenbelege höchstens so viel Prozent


def calibrate(status: str, conf: float, eff: float, h: dict, ext: list[dict], c: dict | None) -> tuple[float, float, str]:
    """Confidence aus Belegen statt pauschal: t-Wert und Wochenzahl der Firmendaten, externe Quelle mit Zahl im Zitat ja/nein.
    Effekt ohne starke Firmenbelege auf ±MAX_PLAUSIBLE % begrenzt; externe Zahlen gegen den Mechanismus werden nicht übernommen."""
    strong = bool(c and c.get("enough") and abs(c.get("t", 0)) >= T_SIGNIFICANT)
    sign = h.get("direction", 1)
    nums = [e["effect_pct"] for e in ext if e.get("effect_pct") is not None]
    notes = []
    if not strong and status != "spurious":
        if nums and (sum(nums) / len(nums)) * sign < 0:
            eff = sign * h.get("prior_pct", 0)
            notes.append("external number points against the mechanism, prior used")
        if abs(eff) > MAX_PLAUSIBLE:
            notes.append(f"capped from {eff:+.0f}% to ±{MAX_PLAUSIBLE}% (no strong company evidence)")
            eff = max(-MAX_PLAUSIBLE, min(MAX_PLAUSIBLE, eff))
    if status != "spurious":
        t = abs(c.get("t", 0)) if c else 0.0
        n = (c.get("n_on", 0) + c.get("n_off", 0)) if c else 0
        company = min(0.6, 0.12 * t) * min(1.0, n / 16)
        external = 0.15 if nums else 0.05 if ext else 0.0
        new = 0.1 + company + external
        if status == "confirmed":
            new = max(new, 0.6)
        elif status == "contradicted":
            new = max(new, conf)
        conf = round(max(0.05, min(0.95, new)), 2)
        notes.append(f"confidence from t={t:.1f} over {n} weeks, external number {'yes' if nums else 'no'}")
    return conf, eff, "; ".join(notes)


# ---------- External evidence ----------


PCT = re.compile(r"([+-]?\d{1,3}(?:[.,]\d)?)\s?(?:%|prozent|percent)", re.I)
DOWN = re.compile(r"\b(less|fewer|drop|drops|fall|falls|decline|declines|lower|weniger|rückgang|sinkt|sank|minus)\b", re.I)
UP = re.compile(r"(more|increase|rise|rises|boost|grow|higher|surge|jump|steig|mehr|zunahme|anstieg|plus|wächst|höher|zuwachs)", re.I)
SHARE = re.compile(r"\d\s?(?:%|prozent|percent)\s+(?:of|der|aller|bestellen|want|say|sagen|nutzen|use)\b", re.I)
MAX_EFFECT = 60


def _quote(text: str, keywords: list[str]) -> tuple[str, float | None]:
    """Best sentence for the driver, and an effect size only if the sentence says something changes by x %."""
    text = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", text)
    sentences = [s.strip(" -#*>|") for s in re.split(r"(?<=[.!?])\s+|\n+", text)]
    hits = [s for s in sentences if 25 < len(s) < 400 and any(k in s.lower() for k in keywords) and "http" not in s]
    effects = [s for s in hits if PCT.search(s) and not SHARE.search(s) and (UP.search(s) or DOWN.search(s))]
    best = (effects or hits or [""])[0]
    m = PCT.search(best) if effects else None
    if not m:
        return best[:300], None
    v = abs(float(m.group(1).replace(",", ".")))
    if v > MAX_EFFECT:
        return best[:300], None
    return best[:300], -v if DOWN.search(best) and not UP.search(best) else v


async def evidence(store: Store, region: str, h: dict, budget: list[float]) -> list[dict]:
    """Up to 3 sources per driver: search, and one scrape if no snippet names an effect size."""
    if not h.get("query") or budget[0] <= 0:
        return []
    from server.slices import suche_sourcing

    if not suche_sourcing._env("OLOSTEP_API_KEY"):
        return []
    try:
        links, cost = await suche_sourcing.web_search_cost(h["query"])
    except Exception as e:  # noqa: BLE001
        print(f"[suche_research] search: {e!r}")
        return []
    budget[0] -= cost
    if cost:
        await suche_sourcing.spend(store, region, cost, f"Researcher: searched evidence for '{h['name']}'")
    keys = [k.lower() for k in h.get("keywords", [])]
    out = []
    for link in links[:6]:
        if not link.get("url") or any(s in link["url"] for s in suche_sourcing.SKIP):
            continue
        quote, eff = _quote(f"{link.get('title', '')}. {link.get('description', '')}", keys)
        if quote:
            out.append(dict(source=suche_sourcing._domain(link["url"]), url=link["url"], quote=quote, effect_pct=eff))
        if len(out) >= 3:
            break
    if out and all(e["effect_pct"] is None for e in out) and budget[0] > 0.01 and not out[0]["url"].lower().endswith(".pdf"):
        try:
            page, cost = await suche_sourcing.scrape_cost(out[0]["url"])
            budget[0] -= cost
            if cost:
                await suche_sourcing.spend(store, region, cost, f"Researcher: read {out[0]['source']} for '{h['name']}'")
            quote, eff = _quote(page, keys)
            if eff is not None:
                out[0].update(quote=quote, effect_pct=eff)
        except Exception as e:  # noqa: BLE001
            print(f"[suche_research] scrape: {e!r}")
    return out


# ---------- Hypotheses ----------


def profile_key(role: str) -> str:
    r = role.lower()
    if any(w in r for w in ("rider", "kurier", "liefer", "food")):
        return "food-rider"
    if any(w in r for w in ("zustell", "paket", "fahrer", "courier", "driver")):
        return "zustellung"
    if any(w in r for w in ("sanit", "rettung", "paramedic", "ambulan")):
        return "rettung"
    if any(w in r for w in ("pv", "solar", "photovolt", "monteur")):
        return "pv-monteur"
    return "food-rider"


def hypotheses(role: str) -> list[dict]:
    """Rule fallback. (Grok proposals would land here; without XAI_API_KEY the table is the source.)"""
    return HYPOTHESES.get(profile_key(role), [])


def next_period(h: dict, region: str, today: date | None = None) -> tuple[str, str]:
    """Next time the driver applies, from today: season months, or the next run of calendar weeks."""
    today = today or date.today()
    if h.get("season"):
        a, b = h["season"]
        months = {(a + i - 1) % 12 + 1 for i in range((b - a) % 12 + 1)}
        if len(months) == 12:
            return str(today), str(today + timedelta(days=364))
        y, m = today.year, today.month
        while m not in months:
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        start = today if (y, m) == (today.year, today.month) else date(y, m, 1)
        while m in months:
            y, m = (y + 1, 1) if m == 12 else (y, m + 1)
        return str(start), str(date(y, m, 1) - timedelta(days=1))
    week = today - timedelta(days=today.weekday())
    first = last = None
    for i in range(60):
        w = week + timedelta(weeks=i)
        if calendar_feature(h["test"], w, region):
            first = first or w
            last = w
        elif first:
            break
    return (str(first), str(last + timedelta(days=6))) if first else ("", "")


# ---------- Run ----------


async def research(store: Store, region: str = "Singapore", role: str = "Food-Rider", max_eur: float = MAX_EUR) -> list[dict]:
    """All drivers for a role in a region: hypotheses, evidence, company check, verdict. Replaces earlier drivers of the same key."""
    budget = [max_eur]
    jobs = company_series(store, region, role, "jobs_per_week")
    staff = company_series(store, region, role, "available_staff")
    weeks = [w for w, _ in jobs]
    wfeat = weather_features(weeks, await weather(region, weeks[0], weeks[-1] + timedelta(days=6))) if weeks else {}
    existing = {d["key"]: d for d in store.all("drivers") if d["region"] == region and d["role"] == role}
    out = []
    for h in hypotheses(role):
        series = staff if h.get("metric") == "available_staff" else jobs
        ws = [w for w, _ in series]
        if h["test"] in WEATHER_TESTS:
            flags = wfeat.get(h["test"], []) if ws == weeks else []
            rule = WEATHER_TESTS[h["test"]]
        else:
            flags = [calendar_feature(h["test"], w, region) for w in ws]
            rule = h["test"].replace("_", " ") + " weeks"
        c = test_effect(series, flags) if series and flags and any(f is not None for f in flags) else None
        ext = await evidence(store, region, h, budget)
        known = [e["effect_pct"] for e in ext if e.get("effect_pct") is not None]
        status, conf, eff, why = judge(h, ext, c)
        conf, eff, cal = calibrate(status, conf, eff, h, ext, c)
        why = f"{why} ({cal})" if cal else why
        pf, pt = next_period(h, region)
        body = dict(region=region, role=role, name=h["name"], key=h["key"], mechanism=h.get("mechanism", ""), metric=h.get("metric", "jobs_per_week"),
                    effect_pct=round(eff, 1), period_from=pf, period_to=pt, confidence=round(conf, 2), status=status,
                    raw_pct=(c or {}).get("raw_pct"), detrended_pct=(c or {}).get("pct"), expected_pct=round(sum(known) / len(known), 1) if known else h["direction"] * h["prior_pct"],
                    evidence_external=ext, evidence_company=(f"{rule}: {why}" if c else why), note=why)
        old = existing.get(h["key"])
        out.append(await store.update("drivers", old["id"], body) if old else await store.add("drivers", body))
    spent = round(max_eur - budget[0], 3)
    counts = {s: sum(d["status"] == s for d in out) for s in ("confirmed", "plausible", "contradicted", "spurious")}
    await store.add("activities", dict(agent="suche", cost_eur=0, text=f"Researcher: {len(out)} demand drivers for {role} {region} "
                                       f"({', '.join(f'{v} {k}' for k, v in counts.items() if v)}), €{spent:.2f} on sources"))
    return out


async def refresh(store: Store, region: str, role: str = "", mission: dict | None = None) -> dict:
    """For the Search Lead (suche_hirn.execute): research and a one-line summary."""
    budget = min(MAX_EUR, float((mission or {}).get("budget_eur") or MAX_EUR))
    found = await research(store, region, role or "Food-Rider", budget)
    text = "; ".join(f"{d['name']} {d['status']} {d['effect_pct']:+}%" for d in found if d["status"] in ("confirmed", "contradicted")) or f"{len(found)} drivers, none confirmed"
    return dict(drivers=len(found), text=text)


def drivers(store: Store, region: str = "", role: str = "") -> list[dict]:
    return [d for d in store.all("drivers") if (not region or d["region"].lower() == region.lower()) and (not role or d["role"].lower() == role.lower())]


def changes(store: Store, region: str, role: str, at: str | None = None) -> list[dict]:
    """For the forecast: Change dicts (what=demand_factor, value, why) from confirmed and plausible demand drivers active at `at`
    (default: start of the need for region and role, else today). Plausible ones count with their confidence."""
    if at is None:
        need = next((n for n in store.all("needs") if n["region"].lower() == region.lower() and n["role"].lower() == role.lower()), None)
        at = (need or {}).get("start") or str(date.today())
    out = []
    for d in drivers(store, region, role):
        if d["status"] not in ("confirmed", "plausible") or d["metric"] != "jobs_per_week" or not d["effect_pct"]:
            continue
        if not (d["period_from"] and d["period_from"] <= at <= d["period_to"]):
            continue
        weight = 1.0 if d["status"] == "confirmed" else d["confidence"]
        share = SHARE_OF_WEEKS.get(d["key"], 1.0)
        avg = d["effect_pct"] * weight * share
        factor = round(1 + avg / 100, 3)
        part = f", in about {share:.0%} of weeks" if share < 1 else ""
        out.append(dict(what="demand_factor", value=factor, why=f"{d['name']}: {d['effect_pct']:+}% ({d['status']}, confidence {d['confidence']:.0%}{part}), so {avg:+.1f}% on average from {d['period_from']} to {d['period_to']}"))
    return out


# ---------- API ----------


class RunBody(BaseModel):
    region: str = "Singapore"
    role: str = "Food-Rider"
    max_eur: float = MAX_EUR


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/research/drivers")
    async def get_drivers(region: str = "", role: str = "", refresh: bool = False) -> dict:
        """Demand drivers with status and evidence. refresh=true researches again (costs a few cents)."""
        found = drivers(store, region, role)
        if refresh or (not found and region and role):
            found = await research(store, region, role)
        return dict(drivers=found, changes=changes(store, region, role) if region and role else [])

    @api.post("/research/run")
    async def run(body: RunBody) -> dict:
        found = await research(store, body.region, body.role, min(body.max_eur, 1.0))
        return dict(drivers=found, changes=changes(store, body.region, body.role))

    @api.get("/research/changes")
    async def get_changes(region: str, role: str, at: str | None = None) -> list[dict]:
        return changes(store, region, role, at)

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change
