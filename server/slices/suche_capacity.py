"""Suche, Capacity: which KIND of people a need calls for. Base load vs peaks, and the employment mix.

The forecast (auswertung) computes how many people are missing (needs). This part splits the demand per week into a base load
and peaks (acute: rain, events, holidays, paydays; seasonal: winter, flu, PV season; structural: expansion, trend),
then recommends a mix that fits the company's employment model (employees | freelance | order_based | mixed):
no permanent hire for a rain peak. Rough costs per variant, and a channel hint (acute -> pools, talent memory,
follow-up; long-term -> ads, schools, referral programme).

    from server.slices import suche_capacity
    cp = await suche_capacity.plan(store, need)            # stores and returns a capacity_plans item
GET /api/suche/capacity?region=&role=  (refresh=true recomputes; research=true also re-researches drivers, costs cents)
"""

import math
import re
from datetime import date, timedelta

from fastapi import APIRouter, HTTPException

from server.store import Store

AGENT = dict(key="capacity", name="Capacity Planner", title="Splits demand into base load and peaks and recommends the employment mix", budget=0.3)
HORIZON_WEEKS = 12
EMPLOYER_COST = 1.3  # wage -> employer cost for employees (social security etc.), estimate
FREELANCE_COST = 1.15  # freier Dienstvertrag: lower side costs, estimate
KIND = {  # driver key -> peak kind
    "rain": "acute", "payday": "acute", "events": "acute", "holiday": "acute", "heat": "acute",
    "cold": "seasonal", "daylight": "seasonal", "school_holiday": "seasonal", "semester_break": "seasonal",
    "flu": "seasonal", "season": "seasonal", "black_friday": "seasonal", "subsidy": "structural",
}
HOURS = {"food-rider": 20, "zustellung": 30, "rettung": 38, "pv-monteur": 38}  # typical contract hours per week, estimate
HOURLY = {"food-rider": 12.5, "zustellung": 14.0, "rettung": 17.0, "pv-monteur": 18.0}  # fallback gross hourly wage, estimate
MODEL_WORDS = {"freelance": ["freier dienst", "freelance", "free contract", "selbständig", "selbstständig"],
               "order_based": ["pro auftrag", "per order", "per delivery", "per job", "auftragsbasiert"],
               "employees": ["angestellt", "employee", "anstellung", "kv-lohn", "collective agreement"]}


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


def _pkey(role: str) -> str:
    research = _mod("suche_research")
    if research is not None:
        return research.profile_key(role)
    r = role.lower()
    return "food-rider" if "rider" in r else "zustellung" if "zustell" in r else "rettung" if "sanit" in r else "pv-monteur" if "monteur" in r else "food-rider"


def _monday(d: date) -> date:
    return d - timedelta(days=d.weekday())


def _start(need: dict) -> date:
    try:
        return max(_monday(date.fromisoformat(need.get("start", "")[:10])), _monday(date.today()))
    except ValueError:
        return _monday(date.today())


# ---------- inputs ----------


def company_for(store: Store, role: str) -> dict | None:
    brain = _mod("suche_brain")
    if brain is not None:
        try:
            p = brain.profile_for(store, role)
            c = brain.company_for(store, p)
            if c and (not p or c["industry"].lower() == p["industry"].lower()):
                return c
        except Exception:  # noqa: BLE001
            pass
    return None


def employment_model(company: dict | None) -> tuple[str, str]:
    """(model, why). Explicit field wins; else guessed from the company texts."""
    if not company:
        return "mixed", "no company profile, assuming a mix"
    if company.get("employment_model"):
        return company["employment_model"], "set in the company profile"
    text = " ".join(str(company.get(k, "")) for k in ("wage_range", "notes", "culture", "offer")).lower()
    for model, words in MODEL_WORDS.items():
        if any(w in text for w in words):
            return model, f"guessed from the company profile ({next(w for w in words if w in text)})"
    return "mixed", "not stated in the company profile, assuming a mix"


def hourly_wage(store: Store, company: dict | None, key: str, region: str) -> tuple[float, str]:
    text = (company or {}).get("wage_range", "")
    if m := re.search(r"(\d{1,2}[.,]\d{1,2}|\d{1,2})\s*(?:€|eur)?\s*(?:gross\s*|brutto\s*)?(?:per|pro|/)\s*(?:hour|stunde|h)\b", text.lower()):
        return float(m.group(1).replace(",", ".")), "company wage"
    if m := re.search(r"(?:€|eur)\s*(\d{1,2}[.,]\d{1,2})", text.lower()):
        return float(m.group(1).replace(",", ".")), "company wage"
    if m := re.search(r"(\d[.\d]{3,})\s*(?:bis|-|to)?.*?(?:€|eur).*?(?:monat|month)", text.lower()):
        return round(float(m.group(1).replace(".", "")) / 173, 2), "company monthly wage / 173 h"
    for c in store.all("competitors"):
        if region.lower() in (c.get("region") or "").lower():
            if m := re.search(r"(\d{1,2}[.,]\d{1,2})\s*(?:€|eur)?\s*(?:/|per|pro)\s*(?:h|hour|stunde)", c.get("note", "").lower()):
                return float(m.group(1).replace(",", ".")), f"competitor wage ({c['name']})"
    return HOURLY.get(key, 14.0), "typical wage for the role (estimate)"


def base_jobs(store: Store, need: dict) -> tuple[float, float, str]:
    """(jobs per week at start, jobs one person handles per week, source)."""
    region, role = need["region"], need["role"]
    fc = [f for f in store.all("forecasts") if f["region"].lower() == region.lower() and f["role"].lower() == role.lower()]
    research = _mod("suche_research")
    series = research.company_series(store, region, role, "jobs_per_week") if research else []
    if fc:
        jobs, src = float(fc[-1]["jobs_per_week"]), "forecast (Auswertung)"
    elif series:
        recent = sorted(v for _, v in series[-8:])
        jobs, src = recent[len(recent) // 2], "company data, median of the last 8 weeks"
    else:
        jobs, src = float(max(1, need["required"]) * 7), "need x 7 jobs per person (no forecast)"
    per_person = jobs / need["required"] if need.get("required") else 7.0
    if m := re.search(r"(?:one person|eine person)\s*(?:handles|schafft)\s*(\d+(?:[.,]\d+)?)", need.get("reason", "").lower()):
        per_person = float(m.group(1).replace(",", "."))
    return jobs, max(0.5, per_person), src


def active_drivers(store: Store, need: dict) -> list[dict]:
    research = _mod("suche_research")
    if research is None:
        return []
    out = []
    for d in research.drivers(store, need["region"], need["role"]):
        if d["status"] not in ("confirmed", "plausible") or not d["effect_pct"] or d.get("metric", "jobs_per_week") != "jobs_per_week":
            continue
        weight = 1.0 if d["status"] == "confirmed" else d["confidence"]
        share = research.SHARE_OF_WEEKS.get(d["key"], 1.0)
        kind = KIND.get(d["key"])
        if kind is None:
            try:
                days = (date.fromisoformat(d["period_to"]) - date.fromisoformat(d["period_from"])).days
            except ValueError:
                days = 365
            kind = "acute" if days <= 21 or share < 1 else "seasonal" if days <= 150 else "structural"
        out.append({**d, "weight": weight, "share": share, "kind": kind})
    return out


# ---------- plan ----------


def split_weeks(need: dict, jobs: float, per_person: float, drivers: list[dict], weeks: int = HORIZON_WEEKS) -> list[dict]:
    start = _start(need)
    if (start - _monday(date.today())).days <= 7 * 6:  # include the run-up to the start (e.g. the Christmas spike before a January start)
        start = _monday(date.today())
    out = []
    for i in range(weeks):
        w = start + timedelta(weeks=i)
        we = str(w + timedelta(days=6))
        extra = {"acute": 0.0, "seasonal": 0.0, "structural": 0.0}
        names = []
        for d in drivers:
            if d["period_from"] and d["period_from"] <= we and str(w) <= d["period_to"]:
                # acute drivers hit a share of weeks; plan the peak at full strength, the share goes into duration
                extra[d["kind"]] += d["effect_pct"] * d["weight"] / 100
                names.append(d["name"])
        base_people = math.ceil(jobs * (1 + max(0.0, extra["structural"])) / per_person - 1e-9)
        peak_jobs = jobs * (1 + extra["structural"]) * (extra["acute"] + extra["seasonal"])
        peak_people = max(0, math.ceil(peak_jobs / per_person - 0.25))
        kind = max(("acute", "seasonal"), key=lambda k: extra[k]) if peak_people else ""
        out.append(dict(week=str(w), base_people=base_people, peak_people=peak_people, kind=kind, drivers=names))
    # duration of each peak: consecutive weeks of the same kind
    i = 0
    while i < len(out):
        j = i
        while j < len(out) and out[j]["kind"] and out[j]["kind"] == out[i]["kind"]:
            j += 1
        for k in range(i, max(j, i + 1)):
            out[k]["peak_weeks"] = (j - i) if out[i]["kind"] else 0
        i = max(j, i + 1)
    return out


def recommend(need: dict, weeks: list[dict], model: str, wage: float, hours: float, per_person: float, drivers: list[dict]) -> tuple[list[dict], dict, list[str]]:
    base = max(w["base_people"] for w in weeks)
    gap_base = max(0, base - need.get("available", 0))
    seasonal = [w for w in weeks if w["kind"] == "seasonal"]
    acute = [w for w in weeks if w["kind"] == "acute"]
    peak_seasonal = max((w["peak_people"] for w in seasonal), default=0)
    peak_acute = max((w["peak_people"] for w in acute), default=0)
    season_len = max((w["peak_weeks"] for w in seasonal), default=0)
    seen = {n for w in weeks for n in w["drivers"]}
    acute_names = sorted({d["name"] for d in drivers if d["kind"] == "acute" and d["name"] in seen})
    season_names = sorted({d["name"] for d in drivers if d["kind"] == "seasonal" and d["name"] in seen})
    acute_share = sum(d["share"] for d in drivers if d["kind"] == "acute") / max(1, sum(d["kind"] == "acute" for d in drivers)) if acute else 0
    acute_weeks = round(len(acute) * (acute_share or 1))
    n = len(weeks)
    week_cost = wage * hours

    mix, why = [], []
    base_form = {"employees": "fixed part-time employees", "freelance": "regular freelancers (freier Dienstvertrag)",
                 "order_based": "contractors paid per order", "mixed": "fixed part-time employees"}[model]
    if gap_base:
        mix.append(dict(count=gap_base, form=base_form, covers="base load", weeks=n, hours_per_week=hours))
        why.append(f"Base load needs {base} people, {need.get('available', 0)} are there, so {gap_base} for the base.")
    if peak_seasonal:
        if season_len >= 6:
            form = "fixed-term contracts for the season" if model in ("employees", "mixed") else "seasonal freelancers"
            mix.append(dict(count=peak_seasonal, form=form, covers=f"seasonal peak ({', '.join(season_names)})", weeks=season_len, hours_per_week=hours))
            why.append(f"Seasonal peak of {peak_seasonal} for {season_len} weeks: worth contracts that end with the season, not permanent hires.")
        else:
            mix.append(dict(count=0, form="flex pool + overtime, no hires", covers=f"short seasonal spike ({', '.join(season_names)})", weeks=season_len, hours_per_week=0))
            why.append(f"Seasonal spike of only {season_len} weeks: no hires, use the flex pool and overtime.")
    if peak_acute:
        form = "freelance on-call pool" if model != "employees" else "on-call pool (marginal employment, geringfügig)"
        if model == "order_based":
            form = "contractors per order, on call"
        mix.append(dict(count=peak_acute, form=form, covers=f"acute peaks ({', '.join(acute_names)})", weeks=acute_weeks, hours_per_week=round(hours / 2)))
        why.append(f"Acute peaks ({', '.join(acute_names)}) need up to {peak_acute} more people, but only in about {acute_weeks} of {n} weeks: never a permanent hire for that.")

    # costs over the horizon
    all_fixed = (base + peak_seasonal + peak_acute) * week_cost * EMPLOYER_COST * n
    mixed = 0.0
    for m in mix:
        if not m["count"]:
            mixed += 0.0
        elif "employee" in m["form"] or "contracts" in m["form"]:
            mixed += m["count"] * m["hours_per_week"] * wage * EMPLOYER_COST * m["weeks"]
        else:
            mixed += m["count"] * m["hours_per_week"] * wage * FREELANCE_COST * m["weeks"]
    mixed += need.get("available", 0) * week_cost * EMPLOYER_COST * n if model in ("employees", "mixed") else 0
    jobs_total = sum((w["base_people"] + w["peak_people"]) * per_person for w in weeks)
    per_order = jobs_total * (wage * hours / per_person) * FREELANCE_COST
    costs = dict(horizon_weeks=n, hourly_wage=wage, all_fixed_eur=round(all_fixed), recommended_mix_eur=round(mixed), order_based_eur=round(per_order),
                 note="Rough estimate: employees cost in weak weeks too (wage x 1.3), freelancers only for hours worked (x 1.15), "
                      "order-based only for orders. Overtime for short spikes not priced.")
    if all_fixed > mixed:
        why.append(f"Hiring everyone permanently for the peak would cost about €{all_fixed:,.0f} over {n} weeks; the mix about €{mixed:,.0f}.")
    return mix, costs, why


def channel_hint(need: dict, weeks: list[dict]) -> tuple[str, str]:
    start = _start(need)
    to_start = (start - _monday(date.today())).days // 7
    acute = any(w["kind"] == "acute" for w in weeks[:4]) or to_start <= 3
    if acute:
        return "acute", ("Acute: start in " + (f"{to_start} weeks" if to_start > 0 else "now") + " or short peaks. Use talent pools, the talent memory "
                         "(people we already know), follow-ups and referrals from the team; ads are too slow.")
    return "long-term", (f"Long-term: start in {to_start} weeks. Use job ads, schools and universities, and a referral programme; "
                         "pools and follow-ups for the on-call part.")


async def plan(store: Store, need: dict, mission: dict | None = None, research: bool = False) -> dict:
    """Capacity plan for a need: weeks (base/peak), mix, reasoning, costs. Stores a capacity_plans item (replaces the last one)."""
    region, role = need["region"], need["role"]
    key = _pkey(role)
    res = _mod("suche_research")
    if res is not None and (research or not res.drivers(store, region, role)):
        budget = min(1.0, float((mission or {}).get("budget_eur") or res.MAX_EUR))
        await res.research(store, region, role, budget)
    company = company_for(store, role)
    model, model_why = employment_model(company)
    jobs, per_person, src = base_jobs(store, need)
    drivers = active_drivers(store, need)
    weeks = split_weeks(need, jobs, per_person, drivers)
    wage, wage_src = hourly_wage(store, company, key, region)
    hours = HOURS.get(key, 30)
    mix, costs, why = recommend(need, weeks, model, wage, hours, per_person, drivers)
    urgency, hint = channel_hint(need, weeks)
    summary = "; ".join(f"{m['count']} {m['form']} for {m['covers']}" if m["count"] else f"{m['form']} for {m['covers']}" for m in mix) or "no extra people needed"
    reasoning = " ".join([f"Employment model: {model} ({model_why}).", f"Demand: {jobs:g} jobs/week ({src}), one person handles {per_person:g}.",
                          f"Wage €{wage:g}/h ({wage_src}), {hours} h/week."] + why + [hint])
    body = dict(region=region, role=role, need_id=need["id"], employment_model=model, weeks=weeks, mix=mix, summary=summary,
                reasoning=reasoning, costs=costs, urgency=urgency, channel_hint=hint)
    old = next((c for c in reversed(store.all("capacity_plans")) if c.get("need_id") == need["id"]), None)
    cp = await store.update("capacity_plans", old["id"], body) if old else await store.add("capacity_plans", body)
    await store.add("activities", dict(agent="suche", cost_eur=0, text=f"Capacity Planner {role} {region}: {summary}. "
                                       f"Mix about €{costs['recommended_mix_eur']:,} vs all permanent €{costs['all_fixed_eur']:,} over {costs['horizon_weeks']} weeks"))
    return cp


def _need(store: Store, region: str, role: str) -> dict | None:
    needs = [n for n in store.all("needs") if (not region or n["region"].lower() == region.lower()) and (not role or role.lower() in n["role"].lower())]
    open_ = [n for n in needs if n["required"] > n["available"]]
    return (open_ or needs or [None])[-1]


# ---------- Search Lead plugin ----------


async def run_mission(store: Store, mission: dict) -> str:
    need = store.get("needs", mission.get("need_id") or "") or _need(store, mission["region"], mission.get("role", ""))
    if need is None:
        return "No need for this region yet."
    cp = await plan(store, need, mission)
    return f"{cp['summary']} ({cp['urgency']})."


def briefing_part(store: Store, region: str, role: str) -> dict | None:
    cp = next((c for c in reversed(store.all("capacity_plans")) if c["region"].lower() == region.lower() and (not role or role.lower() in c["role"].lower())), None)
    if cp is None:
        return None
    return dict(summary=cp["summary"], model=cp["employment_model"], urgency=cp["urgency"], channel_hint=cp["channel_hint"],
                costs={k: cp["costs"].get(k) for k in ("all_fixed_eur", "recommended_mix_eur", "horizon_weeks")})


def briefing_markdown(part: dict) -> str:
    c = part["costs"]
    return (f"\n## Capacity (what kind of people)\n- Mix: {part['summary']} (model {part['model']}).\n"
            f"- Cost over {c['horizon_weeks']} weeks: mix €{c['recommended_mix_eur']:,} vs all permanent €{c['all_fixed_eur']:,}.\n- {part['channel_hint']}")


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/capacity", operation_id="suche_capacity",
             description="Base load vs peaks per week and the recommended employment mix (permanent, seasonal, on-call freelance, flex pool) with rough costs and a channel hint.")
    async def capacity(region: str = "Singapore", role: str = "", refresh: bool = False, research: bool = False) -> dict:
        need = _need(store, region, role)
        if need is None:
            raise HTTPException(404, "no need for this region and role")
        cp = next((c for c in reversed(store.all("capacity_plans")) if c.get("need_id") == need["id"]), None)
        if cp is None or refresh or research:
            cp = await plan(store, need, research=research)
        return cp

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change
