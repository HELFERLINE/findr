"""Suche, Insights agent ("analyst"): reads the company's connected database and says what the data means for hiring.

Read-only through suche_connect.Database (single SELECTs). Python rules always run (trend, weather, peak hours, seasonality,
coverage gaps and overcapacity, early churn, source quality, partner gaps); Grok additionally proposes its own SELECTs, and
anything it finds that the rules did not becomes an extra insight. Every insight carries a suggested hiring goal, is written
as a signal (kind company, metric insight_<kind>), and source and churn findings become lessons.

API (under /api/suche):
    GET  /demo-business        Flinkbox demo company: {name, website_url, db_url, staff_csv_url, inbox_url, ...}
    POST /insights/run         {connection_id?, region?} runs in the background
    GET  /insights             [{id, kind, title, detail, numbers, region, place, confidence, suggested_goal, ...}]
    GET  /insights/status      {running, last_run, error, count}

Python:
    await suche_insights.run(store, connection_id="", region="")   # -> list of insights
"""

import asyncio
import json
import time
from datetime import date, timedelta
from pathlib import Path

from fastapi import APIRouter
from pydantic import BaseModel

from server import demo_assets
from server.store import Store

ROOT = Path(__file__).resolve().parents[2]
DEMO_DIR = demo_assets.DEMO
DEMO_DB = demo_assets.COMPANY_DB
DEMO_URL = demo_assets.db_url()
ROLE = "Food rider"
RIDER_HOURS_PER_WEEK = 20
ORDERS_PER_RIDER_HOUR = 2.2
AGENT = dict(key="analyst", name="Analyst", title="Reads the company database and turns patterns into hiring goals", budget=0.1)
state: dict = dict(running=False, last_run=None, error="", connection="")

GROK_TASK = """You are the analyst of a hiring team. You get the schema of a company database (read-only).
Propose up to 5 single SELECT statements (SQLite dialect) that find patterns relevant for hiring field staff:
growing districts, weather effects, peak hours, seasonal peaks, unfilled shifts, early churn by hiring source,
missing partners. Return JSON: {"queries": [{"kind": "trend|seasonality|weather|churn|coverage_gap|partner_gap|source_quality|peak_hours",
"purpose": "short English sentence", "sql": "SELECT ..."}]}"""


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


def _start() -> str:
    """Next Monday, as the start date for a suggested goal."""
    today = date.today()
    return (today + timedelta(days=7 - today.weekday())).isoformat()


def _goal(text: str, region: str, count: int, start: str = "") -> dict:
    return dict(text=text, role=ROLE, region=region, count=max(0, int(count)), start=start or _start())


def _riders_for(orders_per_week: float) -> int:
    return round(orders_per_week / (ORDERS_PER_RIDER_HOUR * RIDER_HOURS_PER_WEEK))


def _pct(x: float) -> int:
    return round(x * 100)


# ---------- Rules (pure SQL + Python, always run) ----------


def _has(schema: dict, table: str, *cols: str) -> bool:
    if table not in schema:
        return False
    names = {c[0] for c in schema[table]["columns"]}
    return all(c in names for c in cols)


def rule_insights(db, schema: dict) -> list[dict]:
    out: list[dict] = []
    q = lambda sql: db.query(sql, 20000)  # noqa: E731
    for fn in (_trend, _weather, _peak_hours, _seasonality, _coverage, _churn_and_sources, _partners):
        try:
            out += fn(q, schema)
        except Exception as e:  # noqa: BLE001
            print(f"[suche_insights] {fn.__name__}: {e!r}")
    return out


def _trend(q, schema) -> list[dict]:
    if not _has(schema, "orders", "day", "city", "district", "orders"):
        return []
    last = date.fromisoformat(q("select max(day) as d from orders")[0]["d"])
    cut, before = (last - timedelta(days=73)).isoformat(), (last - timedelta(days=73 + 56)).isoformat()
    rows = q(f"""select city, district,
                   sum(case when day >= '{cut}' then orders else 0 end) * 1.0 / count(distinct case when day >= '{cut}' then day end) as after,
                   sum(case when day < '{cut}' and day >= '{before}' then orders else 0 end) * 1.0
                     / count(distinct case when day < '{cut}' and day >= '{before}' then day end) as before
                 from orders group by city, district""")
    growth: dict = {}
    for r in rows:
        if r["before"]:
            growth.setdefault(r["city"], []).append(r["after"] / r["before"])
    out = []
    for r in rows:
        if not r["before"]:
            continue
        g = sorted(growth[r["city"]])
        rest_growth = g[len(g) // 2]  # median district of the city
        rel = (r["after"] / r["before"]) / rest_growth - 1
        if rel >= 0.08:
            extra_week = (r["after"] - r["before"] * rest_growth) * 7
            n = max(1, _riders_for(extra_week))
            out.append(dict(kind="trend", region=r["city"], place=r["district"], confidence=0.85,
                            title=f"{r['district']} is growing: +{_pct(rel)} % orders since {cut}",
                            detail=f"{r['district']} ({r['city']}) grew {_pct(rel)} % faster than the rest of {r['city']} since {cut}: "
                                   f"{r['after']:.0f} orders a day now vs {r['before']:.0f} before. That is about {extra_week:.0f} extra orders a week.",
                            numbers=dict(growth_pct=_pct(rel), orders_per_day_now=round(r["after"]), orders_per_day_before=round(r["before"]),
                                         extra_orders_per_week=round(extra_week), since=cut),
                            suggested_goal=_goal(f"Hire {n} food riders living in or near {r['district']} for evenings", r["city"], n)))
    return out


def _weather(q, schema) -> list[dict]:
    if not (_has(schema, "weather", "day", "city", "rain_mm") and _has(schema, "orders", "day", "city", "orders")):
        return []
    rows = q("""select o.city, o.day, o.n, w.rain_mm, cast(strftime('%W', o.day) as integer) as wk, cast(strftime('%w', o.day) as integer) as wd
                from (select city, day, sum(orders) as n from orders group by city, day) o join weather w on w.city = o.city and w.day = o.day""")
    by_wd: dict = {}
    for r in rows:
        by_wd.setdefault((r["city"], r["wd"]), []).append(r["n"])
    wd_mean = {k: sum(v) / len(v) for k, v in by_wd.items()}
    weeks: dict = {}
    for r in rows:
        weeks.setdefault((r["city"], r["wk"]), []).append((r["n"] / wd_mean[(r["city"], r["wd"])], r["rain_mm"] > 0))
    ratios = []
    for days in weeks.values():
        wet, dry = [x for x, rain in days if rain], [x for x, rain in days if not rain]
        if wet and dry:
            ratios.append((sum(wet) / len(wet)) / (sum(dry) / len(dry)))
    if not ratios:
        return []
    effect = sum(ratios) / len(ratios) - 1
    if effect < 0.02:
        return []
    rainy = sum(r["rain_mm"] > 0 for r in rows)
    return [dict(kind="weather", region="", place="", confidence=0.75,
                 title=f"Rain brings +{effect * 100:.1f} % orders",
                 detail=f"On rainy days ({rainy} of {len(rows)} city-days) orders are {effect * 100:.1f} % higher than on dry days in the same week. "
                        "Keep a few on-call riders for rainy evenings, especially from October when it rains more.",
                 numbers=dict(effect_pct=round(effect * 100, 1), rainy_days=rainy, days=len(rows)),
                 suggested_goal=_goal("Build an on-call pool of 4 riders per city for rainy evenings", "Singapore", 4))]


def _peak_hours(q, schema) -> list[dict]:
    if not _has(schema, "orders", "weekday", "hour", "orders"):
        return []
    rows = q("""select city, case when weekday in (4, 5) then 'Fri/Sat' else 'Sun-Thu' end as days, hour, avg(n) as n
                from (select day, weekday, hour, city, sum(orders) as n from orders group by day, hour, city) group by 1, 2, 3""")
    out = []
    for city in sorted({r["city"] for r in rows}):
        rs = [r for r in rows if r["city"] == city]
        top = max(rs, key=lambda r: r["n"])
        same = next((r for r in rs if r["hour"] == top["hour"] and r["days"] != top["days"]), None)
        lift = top["n"] / same["n"] - 1 if same else 0
        avg = sum(r["n"] for r in rs) / len(rs)
        if top["days"] != "Fri/Sat" or lift < 0.15:
            continue
        evening = [r for r in rs if r["days"] == "Fri/Sat" and 18 <= r["hour"] <= 21]
        extra = sum(r["n"] - next(x["n"] for x in rs if x["hour"] == r["hour"] and x["days"] == "Sun-Thu") for r in evening) * 2
        n = max(1, round(extra / (ORDERS_PER_RIDER_HOUR * 8)))  # two 4-hour peak shifts per weekend rider
        out.append(dict(kind="peak_hours", region=city, place="", confidence=0.9,
                        title=f"{city}: Friday and Saturday {top['hour']}:00 is the peak (+{_pct(lift)} % vs other days)",
                        detail=f"Busiest hour in {city} is {top['hour']}:00 on Fridays and Saturdays with {top['n']:.0f} orders an hour, "
                               f"{_pct(lift)} % more than the same hour on other days and {top['n'] / avg:.1f}x the average hour. "
                               "Weekend-evening riders (mini-jobs, students) cover this cheaper than full-time contracts.",
                        numbers=dict(peak_hour=top["hour"], orders_per_hour=round(top["n"]), lift_pct=_pct(lift), extra_orders_per_weekend=round(extra)),
                        suggested_goal=_goal(f"Hire {n} weekend-evening riders in {city} (Fri/Sat 18-22)", city, n)))
    return out


def _seasonality(q, schema) -> list[dict]:
    if not _has(schema, "orders", "day", "orders"):
        return []
    rows = q("select strftime('%Y-%W', day) as wk, min(day) as first, sum(orders) * 1.0 / count(distinct day) as n from orders group by 1 order by 1")
    if len(rows) < 8:
        return []
    recent = rows[-2:]
    base = rows[-9:-3]
    now, before = sum(r["n"] for r in recent) / 2, sum(r["n"] for r in base) / len(base)
    lift = now / before - 1
    if lift < 0.1:
        return []
    last = date.fromisoformat(rows[-1]["first"])
    xmas = last.month == 12 or last.month == 11
    n = max(1, _riders_for((now - before) * 7))
    return [dict(kind="seasonality", region="", place="", confidence=0.8,
                 title=("Christmas peak: " if xmas else "Seasonal peak: ") + f"orders +{_pct(lift)} % in the last two weeks",
                 detail=f"Orders per day rose from {before:.0f} to {now:.0f} ({_pct(lift)} %) since {base[-1]['first']}. "
                        + ("This is the Christmas peak; it ends in early January, so seasonal contracts beat permanent ones." if xmas else ""),
                 numbers=dict(lift_pct=_pct(lift), orders_per_day_now=round(now), orders_per_day_before=round(before)),
                 suggested_goal=_goal(f"Hire {n} seasonal riders across all cities until mid January", "Singapore", n))]


def _coverage(q, schema) -> list[dict]:
    if not _has(schema, "shifts", "day", "city", "needed", "filled"):
        return []
    has_district = _has(schema, "shifts", "district", "slot")
    last = date.fromisoformat(q("select max(day) as d from shifts")[0]["d"])
    since = (last - timedelta(days=56)).isoformat()
    out = []
    if has_district:
        rows = q(f"""select city, district, sum(needed) as needed, sum(filled) as filled from shifts
                     where day >= '{since}' and slot = 'evening' group by city, district""")
        for r in rows:
            gap = 1 - r["filled"] / r["needed"] if r["needed"] else 0
            if gap >= 0.15:
                per_week = (r["needed"] - r["filled"]) / 8
                n = max(1, round(per_week / 4))  # four evening shifts a rider a week
                out.append(dict(kind="coverage_gap", region=r["city"], place=r["district"], confidence=0.85,
                                title=f"{r['district']}: {_pct(gap)} % of evening shifts unfilled",
                                detail=f"In the last 8 weeks {r['needed'] - r['filled']} of {r['needed']} evening shifts in {r['district']} ({r['city']}) "
                                       f"stayed empty, about {per_week:.0f} a week. Deliveries there take longer and get more cancellations.",
                                numbers=dict(unfilled_pct=_pct(gap), unfilled_per_week=round(per_week), needed=r["needed"], filled=r["filled"]),
                                suggested_goal=_goal(f"Hire {n} evening riders for {r['district']}", r["city"], n)))
    cities = q(f"select city, sum(needed) as needed, sum(filled) as filled from shifts where day >= '{since}' group by city")
    for r in cities:
        over = r["filled"] / r["needed"] - 1 if r["needed"] else 0
        if over >= 0.08:
            out.append(dict(kind="coverage_gap", region=r["city"], place="", confidence=0.8,
                            title=f"{r['city']} is overstaffed: {_pct(over)} % more riders than shifts",
                            detail=f"{r['city']} filled {r['filled']} shifts for {r['needed']} needed in the last 8 weeks. Do not hire there; "
                                   "offer those riders extra shifts in the cities that are short.",
                            numbers=dict(overcapacity_pct=_pct(over), needed=r["needed"], filled=r["filled"]),
                            suggested_goal=_goal(f"No new hires in {r['city']}; offer {r['city']} riders shifts elsewhere", r["city"], 0)))
    return out


def _churn_and_sources(q, schema) -> list[dict]:
    if not _has(schema, "riders", "source", "hired_at", "left_at"):
        return []
    rows = q("""select source, count(*) as hires,
                       sum(case when left_at is not null and julianday(left_at) - julianday(hired_at) <= 30 then 1 else 0 end) as early
                from riders group by source order by hires desc""")
    total, early = sum(r["hires"] for r in rows), sum(r["early"] for r in rows)
    if not total:
        return []
    out = []
    reasons = []
    if _has(schema, "riders", "left_reason"):
        reasons = q("""select left_reason, count(*) as n from riders where left_at is not null and julianday(left_at) - julianday(hired_at) <= 30
                       group by 1 order by n desc""")[:3]
    rate = early / total
    out.append(dict(kind="churn", region="", place="", confidence=0.85,
                    title=f"{_pct(rate)} % of new riders leave within 30 days",
                    detail=f"{early} of {total} riders hired in the last six months left within 30 days. "
                           + (f"Top reasons: {', '.join(r['left_reason'] for r in reasons if r['left_reason'])}. " if reasons else "")
                           + "Plan about one extra hire for every five you need, and check pay expectations in the interview.",
                    numbers=dict(early_churn_pct=_pct(rate), early_leavers=early, hires=total),
                    suggested_goal=_goal(f"Add {max(1, round(rate * 10))} extra hires per 10 needed to cover early churn", "Singapore", max(1, round(rate * 10)))))
    rated = [dict(r, rate=r["early"] / r["hires"]) for r in rows if r["hires"] >= 8]
    if len(rated) >= 2:
        worst, best = max(rated, key=lambda r: r["rate"]), min(rated, key=lambda r: r["rate"])
        if worst["rate"] - best["rate"] >= 0.1:
            out.append(dict(kind="source_quality", region="", place="", confidence=0.85,
                            title=f"\"{worst['source']}\" hires leave early: {_pct(worst['rate'])} % vs {_pct(best['rate'])} % from \"{best['source']}\"",
                            detail=f"Of {worst['hires']} riders from {worst['source']}, {worst['early']} left within 30 days ({_pct(worst['rate'])} %). "
                                   f"From {best['source']} only {best['early']} of {best['hires']} ({_pct(best['rate'])} %). "
                                   f"Shift budget from {worst['source']} to {best['source']}.",
                            numbers={"worst_source": worst["source"], "worst_pct": _pct(worst["rate"]), "best_source": best["source"],
                                     "best_pct": _pct(best["rate"]), **{f"{r['source']}_pct": _pct(r["rate"]) for r in rated}},
                            suggested_goal=_goal(f"Recruit the next riders through {best['source']}, pause {worst['source']}", "Singapore", 0)))
    return out


def _partners(q, schema) -> list[dict]:
    if not _has(schema, "restaurants", "city", "district", "status"):
        return []
    rows = q("""select city, district, count(*) as n, sum(case when status = 'partner' then 1 else 0 end) as partners
                from restaurants group by city, district""")
    deliv = {}
    if _has(schema, "orders", "avg_delivery_min", "district"):
        deliv = {(r["city"], r["district"]): r["m"] for r in q("select city, district, avg(avg_delivery_min) as m from orders group by city, district")}
    out = []
    for r in rows:
        share = r["partners"] / r["n"]
        if r["n"] >= 8 and share < 0.3:
            city_avg = [m for (c, _), m in deliv.items() if c == r["city"]]
            m, avg = deliv.get((r["city"], r["district"])), (sum(city_avg) / len(city_avg) if city_avg else None)
            extra = f" Deliveries there take {m:.0f} min vs {avg:.0f} min on average in {r['city']}, because food comes from other districts." if m and avg else ""
            out.append(dict(kind="partner_gap", region=r["city"], place=r["district"], confidence=0.8,
                            title=f"{r['district']}: only {r['partners']} of {r['n']} restaurants are partners",
                            detail=f"{r['district']} ({r['city']}) has {r['n']} restaurants but only {r['partners']} deliver with us ({_pct(share)} %).{extra} "
                                   "Sign partners there before hiring riders for it.",
                            numbers=dict(restaurants=r["n"], partners=r["partners"], partner_pct=_pct(share),
                                         delivery_min=round(m) if m else None, city_delivery_min=round(avg) if avg else None),
                            suggested_goal=_goal(f"Sign 5 partner restaurants in {r['district']}, then hire 2 riders there", r["city"], 2)))
    return out


# ---------- Grok: own SELECTs ----------


async def grok_insights(store: Store, db, schema: dict, region: str, known: set[str]) -> list[dict]:
    brain, connect = _mod("suche_brain"), _mod("suche_connect")
    if brain is None or connect is None:
        return []
    try:
        data, cost = await asyncio.wait_for(brain.grok_json(store, GROK_TASK, connect._schema_text(schema, db.flavor), label="analyst: queries"), 40)
    except Exception as e:  # noqa: BLE001
        print(f"[suche_insights] grok: {e!r}")
        return []
    if cost:
        await connect._activity(store, "Analyst asked Grok which SELECTs to run on the company data", cost, region)
    out = []
    for item in (data or {}).get("queries", [])[:5]:
        if not isinstance(item, dict) or not item.get("sql"):
            continue
        try:
            rows = await asyncio.to_thread(db.query, item["sql"], 50)
        except Exception as e:  # noqa: BLE001
            await store.add("activities", dict(agent="suche", text=f"Analyst query rejected or failed: {type(e).__name__}: {str(e)[:80]}", cost_eur=0))
            continue
        await store.add("activities", dict(agent="suche", text=f"Analyst ran Grok query ({item.get('purpose', '')[:80]}): {connect.describe(rows)}", cost_eur=0))
        kind = item.get("kind")
        if rows and kind in KIND_NAMES and kind not in known:
            out.append(dict(kind=kind, region=region, place="", confidence=0.5, how="grok", title=str(item.get("purpose", kind))[:120],
                            detail=f"Grok query result: {json.dumps(rows[:3], default=str)[:400]}", numbers=dict(rows=len(rows)), suggested_goal=None))
            known.add(kind)
    return out


KIND_NAMES = {"trend", "seasonality", "weather", "churn", "coverage_gap", "partner_gap", "source_quality", "peak_hours"}


# ---------- Run ----------


def _connection(store: Store, connection_id: str) -> tuple[str, str, str]:
    """(connection_id, name, url) of the database to analyse: the given one, else a Flinkbox connection, else the newest database, else the demo DB."""
    dbs = [c for c in store.all("connections") if c["kind"] == "database" and c["status"] in ("ok", "testing")]
    c = next((c for c in dbs if c["id"] == connection_id), None) if connection_id else None
    c = c or next((c for c in reversed(dbs) if any(k in str(c["config"].get("url", "")).lower() for k in ("flinkbox", "demo/company.sqlite"))), None) or (dbs[-1] if dbs else None)
    if c is None:
        return "", "Flinkbox database", DEMO_URL
    connect = _mod("suche_connect")
    return c["id"], c["name"], connect._full_url(store, c) if connect else c["config"].get("url", "")


async def run(store: Store, connection_id: str = "", region: str = "") -> list[dict]:
    connect = _mod("suche_connect")
    if connect is None:
        raise RuntimeError("suche_connect missing")
    cid, name, url = _connection(store, connection_id)
    if url == DEMO_URL and not DEMO_DB.exists():
        await asyncio.to_thread(_make_demo)
    state.update(running=True, error="", connection=name)
    try:
        db = await asyncio.to_thread(connect.Database, url)
        try:
            schema = await asyncio.to_thread(db.schema)
            await store.add("activities", dict(agent="suche", text=f"Analyst read {name}: {len(schema)} tables ({', '.join(list(schema)[:7])})", cost_eur=0))
            found = await asyncio.to_thread(rule_insights, db, schema)
            found += await grok_insights(store, db, schema, region or "Singapore", {f["kind"] for f in found})
        finally:
            db.close()
        if region:
            found = [f for f in found if not f["region"] or f["region"].lower() == region.lower()]
        store.db.execute("delete from items where kind = 'insights'")
        store.db.commit()
        for queue in store.streams:
            queue.put_nowait("insights")
        saved = [await store.add("insights", {"how": "rules", **f, "connection_id": cid}) for f in found]
        await _write_back(store, name, saved)
        kinds = sorted({s["kind"] for s in saved})
        await store.add("activities", dict(agent="suche", text=f"Analyst found {len(saved)} insights in {name}: {', '.join(kinds)}", cost_eur=0))
        return saved
    except Exception as e:
        state["error"] = f"{type(e).__name__}: {e}"[:200]
        raise
    finally:
        state.update(running=False, last_run=time.time())


async def _write_back(store: Store, name: str, insights: list[dict]) -> None:
    """Insights as signals (kind company) and the people-related ones as lessons."""
    rules = {lesson["rule"] for lesson in store.all("lessons")}
    for i in insights:
        value = next((v for v in i["numbers"].values() if isinstance(v, (int, float))), None)
        await store.add("signals", dict(source=f"insights:{name}", kind="company", region=i["region"], role=ROLE, metric=f"insight_{i['kind']}",
                                        value=value, period=str(i["numbers"].get("since", "")), note=f"{i['title']}. {i['suggested_goal']['text'] if i['suggested_goal'] else ''}"[:300]))
        if i["kind"] in ("source_quality", "churn", "weather", "partner_gap") and i["title"] not in rules:
            await store.add("lessons", dict(source="analyst", rule=i["title"], evidence=i["detail"][:400], weight=i["confidence"]))


def _make_demo() -> None:
    import runpy

    runpy.run_path(str(DEMO_DIR / "make.py"), run_name="__main__")


# ---------- Search Lead plugin ----------


async def run_mission(store: Store, mission: dict) -> str:
    found = await run(store, region=mission.get("region", ""))
    return f"{len(found)} insights from the company data: " + "; ".join(f["title"] for f in found[:4])


def briefing_part(store: Store, region: str, role: str) -> dict | None:
    items = [i for i in store.all("insights") if not i["region"] or i["region"].lower() == (region or "").lower()]
    if not items:
        return None
    items.sort(key=lambda i: -i["confidence"])
    return dict(count=len(items), top=[dict(kind=i["kind"], title=i["title"], goal=(i["suggested_goal"] or {}).get("text", "")) for i in items[:6]])


def briefing_markdown(part: dict) -> str:
    lines = ["\n## What the company data says (Analyst)"]
    lines += [f"- {t['title']}" + (f" → {t['goal']}" if t["goal"] else "") for t in part["top"]]
    return "\n".join(lines)


# ---------- API ----------


class RunBody(BaseModel):
    connection_id: str = ""
    region: str = ""


def demo_business() -> dict:
    return dict(name="Flinkbox", legal_name="Flinkbox Delivery", industry="Food delivery", cities=["Vienna", "Berlin", "London", "New York", "Singapore"],
                website_url="/demo-company/", db_url=DEMO_URL, staff_csv_url="/demo/staff.csv", inbox_url="/demo/inbox.json",
                description="Made-up international food delivery company in Vienna, Berlin, London, New York and Singapore with 26 weeks of orders, shifts, riders, ratings, applications, restaurants and weather.")


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/demo-business", operation_id="demo_business", description="The Flinkbox demo company: website, read-only database URL, staff CSV and inbox.")
    async def demo() -> dict:
        return demo_business()

    @api.post("/insights/run", operation_id="run_insights", description="Analyst reads the connected company database (read-only) in the background and writes insights with suggested hiring goals.")
    async def start(body: RunBody | None = None) -> dict:
        body = body or RunBody()
        if state["running"]:
            return {"started": False, "running": True}

        async def job() -> None:
            try:
                await run(store, body.connection_id, body.region)
            except Exception as e:  # noqa: BLE001
                print(f"[suche_insights] run: {e!r}")

        task = asyncio.create_task(job())
        store.running.add(task)
        task.add_done_callback(store.running.discard)
        return {"started": True, "running": True}

    @api.get("/insights", operation_id="suche_insights", description="What the company data says: insights with kind, numbers and a suggested hiring goal.")
    async def insights() -> list[dict]:
        return store.all("insights")

    @api.get("/insights/status", operation_id="insights_status", description="Is the analyst running, when did it last run, any error.")
    async def status() -> dict:
        return {k: v for k, v in state.items()} | {"count": len(store.all("insights"))}

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change
