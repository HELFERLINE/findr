"""Value, health and the 3-case run for the Data page.

GET  /api/suche/value      what the search cost so far and what it produced, against classic hiring (assumptions marked)
GET  /api/suche/health     per agent: last activity, Grok live or rule fallback, last error
POST /api/suche/cases/run  three cold starts in parallel across industries (Food-Rider Singapore, paramedics Vienna, parcel delivery Waldviertel)
"""

import time

from fastapi import APIRouter

from server.store import Store

NAME = "suche"
CASES = [
    ("Food-Rider Singapore", "Food delivery service in Singapore needs 20 riders for evenings and weekends from January"),
    ("Sanitäter Wien", "Ambulance service Vienna needs 15 paramedics from March"),
    ("Zusteller Waldviertel", "Parcel service in Waldviertel needs 6 delivery drivers from February"),
]
# Annahmen für den Vergleich, sichtbar als Annahmen
AGENCY_SHARE = (0.15, 0.25)  # Personaldienstleister: 15-25 % eines Jahresgehalts pro Einstellung
RECRUITER_HOURS_PER_HIRE, RECRUITER_EUR_PER_HOUR = 8, 45
MONTHLY_WAGE = {"food-rider": 2000, "sanitaeter": 2600, "zusteller": 2250, "pv-monteur": 2900}
EUR_PER_USD = 0.92


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


def value(store: Store) -> dict:
    acts = store.all("activities")
    cost_eur = round(sum(a.get("cost_eur") or 0 for a in acts if a.get("agent") == "suche"), 2)
    llm = _mod("suche_llm")
    grok_usd = round((llm.stats.get("usd", 0) if llm else 0), 3)
    pools = store.all("pools")
    cands = store.all("candidates")
    invited = [c for c in cands if c["stage"] in ("invited", "interviewed", "hired")]
    hired = [c for c in cands if c["stage"] == "hired"]
    brain = _mod("suche_brain")
    roles = {(brain.profile_for(store, c["role"]) or {}).get("key", "") if brain else "" for c in hired or cands}
    wage = max([MONTHLY_WAGE.get(r, 0) for r in roles] or [0]) or 2200
    yearly = wage * 14  # Österreich: 14 Gehälter
    per_hire_agency = (round(yearly * AGENCY_SHARE[0]), round(yearly * AGENCY_SHARE[1]))
    per_hire_recruiter = RECRUITER_HOURS_PER_HIRE * RECRUITER_EUR_PER_HOUR
    total = max(cost_eur, round(grok_usd * EUR_PER_USD, 2))
    n_hired = len(hired)
    return dict(
        cost_eur=total, cost_activities_eur=cost_eur, grok_usd_this_run=grok_usd,
        pools=len(pools), reach=sum(p.get("reach_estimate") or 0 for p in pools),
        candidates=len(cands), invited=len(invited), hired=n_hired,
        cost_per_invite=round(total / len(invited), 2) if invited else None,
        cost_per_hire=round(total / n_hired, 2) if n_hired else None,
        classic=dict(agency_per_hire=per_hire_agency, recruiter_per_hire=per_hire_recruiter,
                     agency_for_our_hires=(per_hire_agency[0] * n_hired, per_hire_agency[1] * n_hired),
                     recruiter_for_our_hires=per_hire_recruiter * n_hired),
        assumptions=[f"Agency fee {int(AGENCY_SHARE[0] * 100)}-{int(AGENCY_SHARE[1] * 100)} % of a yearly salary per hire (assumption)",
                     f"Yearly salary = €{wage:,} × 14 (assumption from the role profile)".replace(",", "."),
                     f"Recruiter: {RECRUITER_HOURS_PER_HIRE} h per hire at €{RECRUITER_EUR_PER_HOUR}/h (assumption)",
                     "Our cost = costs booked by the search agents (xAI, Olostep, estimates) since the start"],
    )


def health(store: Store) -> list[dict]:
    hirn = _mod("suche_hirn")
    agents = dict(getattr(hirn, "AGENTS", {}) or {}) if hirn else {}
    missions = store.all("missions")
    acts = [a for a in store.all("activities") if a.get("agent") == "suche"]
    llm = _mod("suche_llm")
    backend = llm.backend() if llm else None
    now = time.time()
    out = []
    for key, (name, role) in agents.items():
        ms = [m for m in missions if m.get("agent") == key]
        last = ms[-1] if ms else None
        words = name.lower().split()[0]
        mine = [a for a in acts if words in a["text"].lower()]
        last_act = (mine[-1]["at"] if mine else None) or (last["at"] if last else None)
        failed = [m for m in ms if m["status"] == "failed"]
        fallback = any(("rules" in a["text"].lower() or "fallback" in a["text"].lower()) for a in mine[-5:])
        if last and last["status"] == "failed":
            light, why = "red", f"Last mission failed: {last['result'][:120]}"
        elif last_act is None:
            light, why = "grey", "Not active yet"
        elif fallback or backend is None:
            light, why = "yellow", "Works, but on rules (no Grok answer)"
        else:
            light, why = "green", "Working with Grok" if backend else "Working"
        out.append(dict(agent=key, name=name, role=role, light=light, why=why, last_activity_at=last_act,
                        idle_min=round((now - last_act) / 60) if last_act else None,
                        missions=len(ms), failed=len(failed), last_error=failed[-1]["result"][:200] if failed else ""))
    out.insert(0, dict(agent="grok", name="Grok", role="Language model for all agents", light="green" if backend == "api" else "yellow" if backend else "red",
                       why={"api": "xAI API", "cli": "Grok Build CLI (subscription)", None: "No Grok: every agent uses rules"}[backend],
                       last_activity_at=(llm.stats.get("last") or {}).get("at") if llm else None, idle_min=None, missions=0,
                       failed=llm.stats.get("errors", 0) if llm else 0, last_error=""))
    return out


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/value", operation_id="suche_value", description="Cost so far and results (pools, reach, candidates, invites, hires) against classic hiring, assumptions marked.")
    async def get_value() -> dict:
        return value(store)

    @api.get("/health", operation_id="suche_health", description="Per agent: traffic light, last activity, Grok live or rule fallback, last error.")
    async def get_health() -> list[dict]:
        return health(store)

    @api.post("/cases/run", operation_id="suche_cases_run", description="Three cold starts in parallel: Food-Rider Singapore, paramedics Vienna, parcel delivery Waldviertel.")
    async def run_cases() -> list[dict]:
        ks = _mod("suche_kaltstart")
        out = []
        for label, text in CASES:
            k = await ks.kickoff(store, text, mission={"goal": f"Show the case {label}", "instructions": "Keep it short and cheap.", "budget_eur": 0.5})
            out.append(dict(case=label, kaltstart_id=k["id"]))
        return out

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change
