"""The search team's shared knowledge, charters and missions.

- briefing(store, region, role): everything the system knows about a case, as dict and Markdown
- system_prompt(agent, store, region, role): charter (data/agents/<agent>.md) + current mission + briefing, for every search agent
- Search Lead: reads the briefing and hands out 1-3 missions per round (Grok, without a key a rule)
- running a mission: calls the search functions and writes result and cost into the mission

Endpoints under /api/suche: GET /briefing, GET /agents, GET /agents/{agent}/prompt, POST /hirn/runde.
"""

import asyncio
import json
import os
import time
from collections import Counter
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.store import Store

NAME = "suche"
CHARTERS = Path(__file__).resolve().parents[2] / "data" / "agents"
AGENTS = {  # key -> (Name, Rolle), englisch für die UI
    "chef": ("Search Lead", "Plans each round and hands out missions; reports to the Chief Agent"),
    "scout": ("Scout", "Market and job signals: demand, wages, who is hiring"),
    "sourcer": ("Sourcer", "Finds real people in the catchment area"),
    "pruefer": ("Checker", "Scores and enriches every lead like a recruiter"),
    "kanal": ("Channels", "Channels, job ads and competitors"),
    "researcher": ("Data Researcher", "Demand drivers (weather, events, season) checked against company data"),
}
WORKERS = ("scout", "sourcer", "pruefer", "kanal", "researcher")
MISSION_BUDGET = {"scout": 0.2, "sourcer": 0.5, "pruefer": 0.1, "kanal": 0.2, "researcher": 0.2}
PLUGINS: dict = {}  # weitere Agents registrieren sich per try-Import: Modul mit AGENT = {key, name, title, budget} und run_mission(store, mission)
FALLBACK_AGENTS = {  # Module ohne eigenes AGENT/run_mission: (key, Name, Rolle, Budget, Funktion für eine Runde)
    "suche_followup": ("followup", "Follow-up", "Stays on it: nudges, slot proposals, reminders, no-shows; drafts only", 0.1, "round_"),
    "suche_partner": ("partner", "Partnerships", "Partner organisations and referral deals for the pipeline", 0.2, "round_"),
    "suche_capacity": ("capacity", "Capacity", "Interview and onboarding capacity: who can take how many new people", 0.1, "round_"),
}


class _Adapter:
    """Macht aus einem Modul mit einer Runden-Funktion einen Missions-Agent."""

    def __init__(self, mod, key: str, name: str, title: str, budget: float, fn: str):
        self.mod, self.fn = mod, fn
        self.AGENT = dict(key=key, name=name, title=title, budget=budget)

    async def run_mission(self, store: Store, mission: dict) -> str:
        import inspect

        fn = next((getattr(self.mod, n) for n in (self.fn, "run_mission", "round_", "run", "refresh") if callable(getattr(self.mod, n, None))), None)
        if fn is None:
            raise ValueError(f"{self.AGENT['name']} has no entry point yet")
        params = inspect.signature(fn).parameters
        args = [store] + [mission[k] for k in ("region", "role") if k in params]
        r = fn(*args, **({"mission": mission} if "mission" in params else {}))
        r = await r if inspect.isawaitable(r) else r
        if isinstance(r, dict):
            return ", ".join(f"{k}: {v}" for k, v in r.items() if not isinstance(v, (dict, list)))[:200] or "done"
        return str(r)[:200] if r else "done"


for _name in ("suche_email", "suche_followup", "suche_partner", "suche_capacity", "suche_onboarding", "suche_automations", "suche_insights"):
    try:
        _plug = __import__(f"server.slices.{_name}", fromlist=[_name])
        if not (hasattr(_plug, "AGENT") and hasattr(_plug, "run_mission")) and _name in FALLBACK_AGENTS:
            _plug = _Adapter(_plug, *FALLBACK_AGENTS[_name])
        AGENTS[_plug.AGENT["key"]] = (_plug.AGENT["name"], _plug.AGENT["title"])
        WORKERS = (*WORKERS, _plug.AGENT["key"])
        MISSION_BUDGET[_plug.AGENT["key"]] = _plug.AGENT["budget"]
        PLUGINS[_plug.AGENT["key"]] = _plug
    except (ImportError, AttributeError, KeyError):
        pass
MAX_MISSIONS = 3
MAX_MISSION_EUR = 2.0
SIGNALS_STALE_MIN = 10
_busy: set[str] = set()


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


# ---------- Wissen ----------


def _places(region: str) -> list[str]:
    sourcing = _mod("suche_sourcing")
    places = sourcing.catchment(region, "") if sourcing else [region]
    return [p.lower() for p in places] + [region.lower()]


def _in_region(text: str, region: str) -> bool:
    t = (text or "").lower()
    return any(p and p in t for p in _places(region))


def default_role(store: Store, region: str) -> str:
    r = region.lower()
    needs = [n for n in store.all("needs") if n["region"].lower() == r]
    open_ = [n for n in needs if n["required"] > n["available"]]
    return (open_ or needs or [{"role": ""}])[-1]["role"]


def directives(store: Store, region: str, role: str) -> list[str]:
    """Aktive Vorgaben des Managements (Chief Agent) für diesen Fall. Haben Vorrang vor allem anderen."""
    items: list[dict] = []
    try:
        from server.slices import management

        items = management.Own(store).all("directives")
    except Exception:  # noqa: BLE001
        from server.models import KINDS

        items = store.all("directives") if "directives" in KINDS else []
    r, ro = region.lower(), role.lower()
    return [d["text"] for d in items if d.get("active", True) and (not d.get("region") or d["region"].lower() in r or r in d["region"].lower())
            and (not d.get("role") or d["role"].lower() in ro or ro in d["role"].lower())]


def drivers_view(store: Store, region: str, role: str) -> list[str]:
    """Nachfrage-Treiber vom Data Researcher (suche_research, Objekt drivers), falls da. Generisch gelesen."""
    from server.models import KINDS

    if "drivers" not in KINDS:
        return []
    r = region.lower()
    out = []
    for d in store.all("drivers"):
        if d.get("region") and r not in str(d["region"]).lower():
            continue
        name = d.get("name") or d.get("driver") or d.get("label") or d.get("text") or ""
        extra = "; ".join(str(d[k]) for k in ("effect", "effect_pct", "confidence", "evidence", "note", "verdict") if d.get(k) not in (None, ""))
        out.append(f"{name}: {extra}"[:200])
    return out[-6:]


def pools_view(store: Store, region: str, need_ids: set) -> dict:
    """Talent-Pools (Uni, Verein, Gruppe ...) im Fall: Zahl je Status und Reichweite, die größten offenen zuerst."""
    from server.models import KINDS

    if "pools" not in KINDS:
        return dict(total=0, found=0, drafted=0, contacted=0, active=0, reach=0, top=[])
    pools = [p for p in store.all("pools") if p.get("need_id") in need_ids or (not p.get("need_id") and _in_region(p.get("region", "") + " " + p.get("place", ""), region))]
    top = sorted((p for p in pools if p["status"] == "found" and not p.get("draft_ready")), key=lambda p: -p["reach_estimate"])[:5]
    return dict(total=len(pools), **{st: sum(p["status"] == st for p in pools) for st in ("found", "contacted", "active")},
                drafted=sum(p["status"] == "found" and p.get("draft_ready", False) for p in pools),
                reach=sum(p["reach_estimate"] for p in pools), top=[dict(id=p["id"], name=p["name"], kind=p["kind"], reach=p["reach_estimate"]) for p in top])


def _ago(ts: float | None) -> int | None:
    return None if ts is None else round((time.time() - ts) / 60)


def memory_view(store: Store, region: str, role: str) -> dict:
    """Talent memory (suche_talentmemory), falls da: Größe und Treffer für den offenen need."""
    tm = _mod("suche_talentmemory")
    try:
        return tm.view(store, region, role) if tm else {}
    except Exception:  # noqa: BLE001
        return {}


def briefing(store: Store, region: str, role: str = "") -> dict:
    """Alles, was das System über diesen Fall weiß, kompakt. `markdown` ist dieselbe Lage als Text für Prompts."""
    region = region.strip() or "Singapore"
    role = role.strip() or default_role(store, region) or "Food-Rider"
    r, ro = region.lower(), role.lower()
    brain, inbound = _mod("suche_brain"), _mod("suche_inbound")

    needs = [n for n in store.all("needs") if n["region"].lower() == r and (not role or ro in n["role"].lower() or n["role"].lower() in ro)]
    need_ids = {n["id"] for n in needs}
    forecasts = [f for f in store.all("forecasts") if f["region"].lower() == r][-3:]

    profile = brain.profile_for(store, role) if brain else None
    company = brain.company_for(store, profile) if brain else None
    if company and profile and company["industry"].lower() != profile["industry"].lower():
        company = next((c for c in store.all("companies") if c["industry"].lower() == profile["industry"].lower()), None)

    sigs = [s for s in store.all("signals") if s.get("region", "").lower() == r]
    sig_summary = inbound.summary(store, region, role) if inbound else {}

    comps = [c for c in store.all("competitors") if _in_region(c["region"], region)]
    cands = [c for c in store.all("candidates") if c.get("need_id") in need_ids or (not c.get("need_id") and _in_region(c["region"], region))]
    cand_ids = {c["id"] for c in cands}
    funnel = Counter(c["stage"] for c in cands)

    assessments = [a for a in store.all("assessments") if a["target_id"] in cand_ids]
    actions = Counter(a["next_action"] for a in assessments)
    gaps = Counter(c["item"] for a in assessments for c in a.get("checklist", []) if c.get("must") and c.get("status") != "erfuellt")
    flags = Counter(f["flag"] for a in assessments for f in a.get("red_flags", []))
    unassessed = len(cand_ids - {a["target_id"] for a in assessments})
    to_enrich = sum(a["next_action"] == "anreichern" and not a.get("enriched") for a in assessments)

    table = brain.source_table(store) if brain else {}
    sources = sorted(({"source": k, "type": v["type"], "trust": v["learned"], "found": v["found"], "invited": v["invited"] + v["hired"],
                       "bad": v["rejected"] + v["dropped"]} for k, v in table.items()), key=lambda s: -s["trust"])
    pkey = profile["key"] if profile else ""
    lessons = [lesson["rule"] for lesson in store.all("lessons") if lesson.get("profile_key") in ("", pkey)][-8:]

    budget = None
    for b in store.all("budgets"):
        if b["region"].lower() == r:
            budget = b
    budget_view = None if budget is None else {"monthly_eur": budget["monthly_eur"], "spent_eur": round(budget["spent_eur"], 2),
                                                "left_eur": round(budget["monthly_eur"] - budget["spent_eur"], 2), "month": budget["month"]}

    def about(d):
        return r in d["question"].lower() or d.get("need_id") in need_ids

    decisions = [d for d in store.all("decisions") if about(d)]
    open_dec = [d["question"] for d in decisions if d["chosen"] is None]
    past_dec = [f"{d['question']} → {d['options'][d['chosen']]['label']}" for d in decisions if d["chosen"] is not None and d["chosen"] < len(d["options"])][-5:]

    all_missions = [m for m in store.all("missions") if m["region"].lower() == r]
    missions = all_missions[-6:]
    human = [m for m in all_missions if m.get("source", "chef") != "chef"][-5:]
    gap_total = sum(max(0, n["required"] - n["available"]) for n in needs)

    data = dict(
        region=region, role=role, directives=directives(store, region, role),
        needs=[dict(need_id=n["id"], role=n["role"], gap=n["required"] - n["available"], required=n["required"], start=n["start"], reason=n["reason"]) for n in needs],
        gap=gap_total,
        forecasts=[dict(jobs_per_week=f["jobs_per_week"], start=f["start"], trend=f["trend"]) for f in forecasts],
        company=None if not company else {k: company[k] for k in ("name", "industry", "locations", "wage_range", "must_haves", "no_gos", "culture")},
        profile=None if not profile else {k: profile[k] for k in ("key", "role", "requirements", "nice_to_have", "catchment_mode", "catchment_min", "source_types", "red_flags")},
        catchment=list(dict.fromkeys([region] + [p.title() for p in _places(region) if p != r])),
        signals=dict(count=len(sigs), age_min=_ago(max((s["at"] for s in sigs), default=None)), text=sig_summary.get("text", ""),
                     notes=[f"{n['source']}: {n['note'][:140]}" for n in sig_summary.get("notes", [])][:5]),
        competitors=[dict(name=c["name"], note=c["note"][:160], url=c["source_url"]) for c in comps][-6:],
        competitors_age_min=_ago(max((c["at"] for c in comps), default=None)),
        funnel=dict(total=len(cands), **{s: funnel.get(s, 0) for s in ("found", "invited", "interviewed", "hired", "rejected")}),
        pools=pools_view(store, region, need_ids),
        drivers=drivers_view(store, region, role),
        memory=memory_view(store, region, role),
        assessments=dict(total=len(assessments), unassessed=unassessed, to_enrich=to_enrich,
                         keep=actions.get("einladen", 0) + actions.get("behalten", 0), check=actions.get("pruefen", 0) + actions.get("anreichern", 0),
                         drop=actions.get("verwerfen", 0), top_gaps=[g for g, _ in gaps.most_common(4)], top_flags=[f for f, _ in flags.most_common(3)]),
        sources=dict(best=sources[:4], weak=[s for s in sources if s["bad"] > 0 or s["trust"] < 0.4][:4]),
        lessons=lessons,
        budget=budget_view,
        decisions=dict(open=open_dec[-4:], past=past_dec),
        missions=[dict(agent=m["agent"], goal=m["goal"], status=m["status"], result=m["result"][:160]) for m in missions],
        human=[dict(agent=m["agent"], goal=m["goal"], instructions=m["instructions"], status=m["status"], result=m["result"][:160]) for m in human],
        skills={a: [f"{s['name']} v{s['version']}" for s in _skills(store, a)] for a in AGENTS if _skills(store, a)},
        reviews=[m["text"][:240] for m in _reviews(store)][-3:],
    )
    if "mailroom" in PLUGINS:  # E-Mail: zugeordnete Mails, offene Entwürfe
        data["email"] = PLUGINS["mailroom"].summary(store)
    for _k, _plug in PLUGINS.items():  # weitere Teile des briefings aus Plugins (z. B. capacity)
        if hasattr(_plug, "briefing_part") and (_part := _plug.briefing_part(store, region, role)):
            data[_k] = _part
    try:  # management's source rules go first, they take precedence
        from server.slices import suche_sources
        rules_md = suche_sources.briefing_text(store)
    except ImportError:
        rules_md = ""
    data["source_rules"] = rules_md
    data["markdown"] = rules_md + to_markdown(data) + "".join(f"\n{data[k]['text']}" for k in PLUGINS if isinstance(data.get(k), dict) and data[k].get("text"))
    return data


def _list(xs) -> str:
    return ", ".join(str(x) for x in xs if x) or "–"


def to_markdown(b: dict) -> str:
    lines = [f"# Situation: {b['role']} in {b['region']}"]
    if b.get("directives"):
        lines.append("\n## Directives from management (Chief Agent, top priority, always follow)")
        lines += [f"- {d}" for d in b["directives"]]
    if b.get("human"):
        lines.append("\n## Instructions from humans (priority)")
        lines += [f"- to {m['agent']} ({m['status']}): {m['goal']}. {m['instructions']}" + (f" → {m['result']}" if m["result"] else "") for m in b["human"]]
    if b["needs"]:
        for n in b["needs"]:
            lines.append(f"- Need: {n['gap']} missing (of {n['required']}), start {n['start'][:10]}. {n['reason']}")
    else:
        lines.append("- Need: none recorded yet.")
    for f in b["forecasts"]:
        lines.append(f"- Forecast: {f['jobs_per_week']} jobs/week from {f['start'][:10]}, {f['trend']}")
    if c := b["company"]:
        lines.append(f"\n## Company\n{c['name']} ({c['industry']}), sites {_list(c['locations'])}, pay {c['wage_range'] or '?'}; "
                     f"must {_list(c['must_haves'])}; never {_list(c['no_gos'])}. {c['culture']}")
    if p := b["profile"]:
        lines.append(f"\n## Profile {p['role']}\nMust: {_list(p['requirements'])}. Nice: {_list(p['nice_to_have'])}. "
                     f"Catchment {p['catchment_min']} min ({p['catchment_mode']}): {_list(b['catchment'])}. "
                     f"Sources: {_list(p['source_types'])}. Red flags: {_list(p['red_flags'])}.")
    s = b["signals"]
    lines.append(f"\n## Market\nSignals: {s['count']}" + (f", newest {s['age_min']} min ago" if s["age_min"] is not None else "") + f". {s['text']}")
    lines += [f"- {n}" for n in s["notes"]]
    if b["competitors"]:
        lines.append("Competitors: " + "; ".join(f"{c['name']} ({c['note']})" for c in b["competitors"]))
    f, a = b["funnel"], b["assessments"]
    lines.append(f"\n## Candidates\n{f['total']} total: {f['found']} found, {f['invited']} invited, {f['interviewed']} interviewed, "
                 f"{f['hired']} hired, {f['rejected']} rejected. Assessed {a['total']} (keep {a['keep']}, check {a['check']}, "
                 f"drop {a['drop']}), unassessed {a['unassessed']}, to enrich {a['to_enrich']}.")
    if (me := b.get("memory")) and me.get("size"):
        lines.append(f"Talent memory: {me['size']} people from earlier cases, {me['hits']} match the open need" + (f" (best: {_list(me['top'])})." if me["top"] else "."))
        if me.get("on_hold") or me.get("recontact_due"):
            lines.append(f"On hold after a filled need: {me.get('on_hold', 0)}, recontact date reached: {me.get('recontact_due', 0)}.")
        if me.get("privacy"):
            lines.append(me["privacy"])
    if b.get("drivers"):
        lines.append("Demand drivers (Data Researcher): " + " | ".join(b["drivers"]))
    if (po := b.get("pools")) and po["total"]:
        lines.append(f"Talent pools: {po['total']} ({po['found']} found, {po['drafted']} of them with a draft waiting for a person to send it, {po['contacted']} contacted, {po['active']} active), reach ~{po['reach']} people. "
                     "Biggest open: " + ", ".join(f"{x['name']} ({x['kind']}, ~{x['reach']})" for x in po["top"][:3]) + ".")
    if a["top_gaps"]:
        lines.append(f"Most common gaps: {_list(a['top_gaps'])}." + (f" Red flags: {_list(a['top_flags'])}." if a["top_flags"] else ""))
    src = b["sources"]
    if src["best"]:
        lines.append("\n## Sources\nBest: " + ", ".join(f"{x['source']} {x['trust']:.2f}" for x in src["best"]))
        if src["weak"]:
            lines.append("Weak: " + ", ".join(f"{x['source']} {x['trust']:.2f} ({x['bad']} rejected/dropped)" for x in src["weak"]))
    if b["lessons"]:
        lines.append("\n## Learned\n" + "\n".join(f"- {x}" for x in b["lessons"]))
    if bu := b["budget"]:
        lines.append(f"\n## Budget\nStanding budget {bu['month']}: €{bu['monthly_eur']}, spent €{bu['spent_eur']:.2f}, left €{bu['left_eur']:.2f}. "
                     "Anything above needs approval (decision).")
    d = b["decisions"]
    if d["open"] or d["past"]:
        lines.append("\n## Management decisions")
        lines += [f"- open: {q}" for q in d["open"]] + [f"- decided: {q}" for q in d["past"]]
    if b.get("skills") or b.get("reviews"):
        lines.append("\n## Team skills and reviews")
        lines += [f"- {AGENTS.get(a, (a,))[0]}: {', '.join(v)}" for a, v in b.get("skills", {}).items()]
        lines += [f"- Review: {r}" for r in b.get("reviews", [])]
    if b["missions"]:
        lines.append("\n## Recent missions\n" + "\n".join(f"- {m['agent']} ({m['status']}): {m['goal']}" + (f" → {m['result']}" if m["result"] else "") for m in b["missions"]))
    if (em := b.get("email")) and em.get("total"):
        lines.append(f"\n## E-mail\n{em['total']} mails ({em['new']} new, {em['assigned']} linked, {em['spam']} spam), {em['drafts']} drafts waiting for approval.")
        lines += [f"- {x}" for x in em["recent"]]
    for _k, _plug in PLUGINS.items():
        if hasattr(_plug, "briefing_markdown") and b.get(_k):
            lines.append(_plug.briefing_markdown(b[_k]))
    return "\n".join(lines)


# ---------- Charters und Prompts ----------


def charter(agent: str) -> str:
    path, common = CHARTERS / f"{agent}.md", CHARTERS / "_gemeinsam.md"
    own = path.read_text() if path.exists() else f"Du bist der Agent {agent} der Suche von Findr."
    return own + ("\n\n" + common.read_text() if common.exists() else "")


def current_mission(store: Store, agent: str, region: str) -> dict | None:
    r = region.lower()
    return next((m for m in reversed(store.all("missions")) if m["agent"] == agent and m["region"].lower() == r and m["status"] == "running"), None)


def system_prompt(agent: str, store: Store, region: str, role: str = "") -> str:
    """Charter des Agents + seine laufende Mission + das gemeinsame briefing. Für jeden Suche-Agent als System-Prompt."""
    parts = [charter(agent).strip()]
    if m := current_mission(store, agent, region):
        parts.append(f"# Deine Mission vom Chef\nZiel: {m['goal']}\nAnweisungen: {m['instructions']}\nWarum: {m['why']}\nBudget: höchstens {m['budget_eur']:.2f} €.")
    if sp := skills_prompt(store, agent):
        parts.append(sp)
    try:
        parts.append(briefing(store, region, role)["markdown"])
    except Exception as e:  # noqa: BLE001
        print(f"[suche_hirn] briefing: {e!r}")
    return "\n\n".join(parts)


# ---------- Chef: Missionen planen ----------


def rule_plan(b: dict) -> list[dict]:
    """Ohne Grok: nachvollziehbare Reihenfolge aus dem briefing."""
    out: list[dict] = []
    region, role = b["region"], b["role"]
    p = b["profile"] or {}
    places = ", ".join(b["catchment"][:4])
    last = {m["agent"] for m in b["missions"][-3:]}
    s = b["signals"]
    if s["count"] == 0 or (s["age_min"] or 0) > SIGNALS_STALE_MIN and "scout" not in last:
        out.append(dict(agent="scout", goal=f"Refresh market and job signals for {role} in {region}",
                        instructions=f"Look for demand (orders, season, events) and open roles for {role} in {places}; note competitor pay.",
                        why="Signals are missing or older than 10 minutes; forecast and channel choice need fresh numbers."))
    need = next((n for n in b["needs"] if n["gap"] > 0), None)
    po = b.get("pools") or {"found": 0, "drafted": 0, "contacted": 0, "active": 0, "top": []}
    have = b["funnel"]["total"] - b["funnel"]["rejected"] - b["assessments"]["drop"] + po["drafted"] + po["contacted"] + po["active"]
    if po["found"] >= 2 and po["contacted"] + po["drafted"] == 0 and len(out) < MAX_MISSIONS:
        out.append(dict(agent="sourcer", need_id=need["need_id"] if (need := next((n for n in b["needs"] if n["gap"] > 0), None)) else None,
                        goal=f"Contact top {min(3, po['found'])} pools",
                        instructions="Prepare outreach to the biggest open pools: " + ", ".join(x["name"] for x in po["top"][:3]) + ". Drafts only, a human sends.",
                        why=f"{po['found']} pools found with reach ~{sum(x['reach'] for x in po['top'][:3])}, none contacted yet."))
    me = b.get("memory") or {}
    if need and me.get("hits") and me.get("need_id") == need["need_id"] and len(out) < MAX_MISSIONS:
        out.append(dict(agent="sourcer", need_id=need["need_id"], goal=f"Rediscover {min(5, me['hits'])} people from talent memory",
                        instructions="Reactivate the best matches from earlier campaigns before any new web search: " + _list(me["top"]) + ". Drafts only, a human sends.",
                        why=f"{me['hits']} people we already know fit this need; costs nothing and they answer faster than strangers."))
        have += min(5, me["hits"])
    if need and have < 2 * need["gap"]:
        weak = [x["source"] for x in b["sources"]["weak"]]
        best = [x["source"] for x in b["sources"]["best"] if x["source"] not in weak][:2]
        via = _list((p.get("source_types") or [])[:3] + best)
        n = min(8, 2 * need["gap"] - have)
        out.append(dict(agent="sourcer", need_id=need["need_id"],
                        goal=f"Find {n} {role} in {places}",
                        instructions=f"Find {n} matching people via {via}." + (f" Avoid {', '.join(weak)} (weak track record)." if weak else "")
                        + (f" Check for: {', '.join(b['assessments']['top_gaps'][:2])}." if b["assessments"]["top_gaps"] else ""),
                        why=f"{need['gap']} people missing, only {have} usable leads so far; target is twice the gap."))
    for _plug in PLUGINS.values():  # Plugins mit propose(briefing) schlagen eigene Missionen vor (z. B. partner scan)
        if hasattr(_plug, "propose") and len(out) < MAX_MISSIONS:
            try:
                out += _plug.propose(b)
            except Exception:  # noqa: BLE001
                pass
    if _mod("suche_research") is not None and not b.get("drivers") and "researcher" not in last and len(out) < MAX_MISSIONS:
        out.append(dict(agent="researcher", goal=f"Research demand drivers for {role} in {region}",
                        instructions="Weather, rain, cold, events, uni semester, holidays: which really move orders? Check each against company data, reject chance correlations.",
                        why="No checked demand drivers yet; forecast and shift planning need them."))
    fu = b.get("followup") or {}
    if "followup" in PLUGINS and fu.get("open") and "followup" not in last and len(out) < MAX_MISSIONS:
        out.append(dict(agent="followup", goal=f"Follow up on {fu['open']} open leads in {region}",
                        instructions="Nudge pools and people that did not answer, propose interview slots, remind before appointments. Drafts only; a human approves sending.",
                        why=f"{fu['open']} leads wait for a follow-up" + (f", reply rate after nudge {fu['reply_rate']:.0%}" if fu.get("reply_rate") is not None else "") + "."))
    a = b["assessments"]
    if a["unassessed"] or a["to_enrich"]:
        out.append(dict(agent="pruefer", goal=f"Review {a['unassessed']} new leads, enrich {min(3, a['to_enrich'])}",
                        instructions="Score new candidates against profile and company; search again where must-haves are unknown.",
                        why="Management should see the best first; unclear leads waste time."))
    comp_age = b["competitors_age_min"]
    if len(out) < MAX_MISSIONS and "kanal" not in last and (comp_age is None or comp_age > 15):
        out.append(dict(agent="kanal", need_id=need["need_id"] if need else None,
                        goal=f"Check competitors and channels for {role} in {region}",
                        instructions="Who is advertising the same role right now, where and at what pay? Which channels fit our budget?",
                        why=f"{len(b['competitors'])} competitors known; new ads change pay and speed."))
    return out[:MAX_MISSIONS]


CHEF_FORMAT = (
    "\n\n# Ausgabe\nAntworte nur als JSON: {\"missions\": [{\"agent\": \"" + "|".join(WORKERS) + "\", \"goal\": \"kurz\", "
    "\"instructions\": \"konkret: wo, wie viele, worauf achten\", \"budget_eur\": 0.5, \"need_id\": \"... oder null\", \"why\": \"ein Satz mit Bezug auf die Lage\"}]}. "
    "Talent-Pools anschreiben: agent sourcer mit goal, das mit 'Contact top N pools' beginnt. "
    "Bekannte Leute aus dem Talent-Gedächtnis reaktivieren (vor jeder neuen Websuche, wenn es Treffer gibt): agent sourcer mit goal, das mit 'Rediscover' beginnt. "
    f"1 bis {MAX_MISSIONS} Missionen, oder leere Liste, wenn gerade nichts sinnvoll ist. goal, instructions und why auf Englisch (die App ist englisch)."
)


async def plan(store: Store, region: str, role: str = "") -> tuple[list[dict], str, float]:
    """Chef liest das briefing und vergibt Missionen. Gibt (missionen, wie, kosten) zurück."""
    b = briefing(store, region, role)
    brain = _mod("suche_brain")
    if brain is not None:
        data, cost = await brain.grok_json(store, system_prompt("chef", store, region, b["role"]) + CHEF_FORMAT,
                                           json.dumps({k: v for k, v in b.items() if k != "markdown"}, ensure_ascii=False, default=str)[:20000])
        if data and isinstance(data.get("missions"), list):
            need_ids = [n["need_id"] for n in b["needs"]]
            out = []
            for m in data["missions"][:MAX_MISSIONS]:
                agent = m.get("agent")
                if agent not in WORKERS or not m.get("goal"):
                    continue
                need_id = m.get("need_id") if m.get("need_id") in need_ids else next((n["need_id"] for n in b["needs"] if n["gap"] > 0), None)
                try:
                    eur = min(MAX_MISSION_EUR, max(0.0, float(m.get("budget_eur") or MISSION_BUDGET[agent])))
                except (TypeError, ValueError):
                    eur = MISSION_BUDGET[agent]
                out.append(dict(agent=agent, goal=str(m["goal"])[:160], instructions=str(m.get("instructions", ""))[:600],
                                why=str(m.get("why", ""))[:300], budget_eur=eur, need_id=need_id))
            return out, "Grok", cost
    return rule_plan(b), "rules", 0.0


# ---------- Ausführen ----------


def _left(store: Store, region: str) -> float | None:
    b = next((b for b in reversed(store.all("budgets")) if b["region"].lower() == region.lower()), None)
    return None if b is None else b["monthly_eur"] - b["spent_eur"]


def _spent(store: Store, region: str) -> float:
    return sum(b["spent_eur"] for b in store.all("budgets") if b["region"].lower() == region.lower())


def _count(store: Store, kind: str) -> int:
    from server.models import KINDS

    return len(store.all(kind)) if kind in KINDS else 0


async def _activity(store: Store, text: str, cost: float = 0) -> None:
    await store.add("activities", dict(agent="suche", text=text, cost_eur=round(cost, 4)))


async def contact_pools(store: Store, region: str, need: dict | None, n: int = 3) -> str:
    """Top-Pools nach Reichweite: Anschreiben als Entwurf bereitlegen. Versendet nichts: contacted setzt erst ein Mensch."""
    b = pools_view(store, region, {need["id"]} if need else set())
    done = []
    for x in b["top"][:n]:
        pool = store.get("pools", x["id"])
        await store.update("pools", x["id"], dict(draft_ready=True))
        await _activity(store, f"Message to {pool['name']} drafted, a person has to send it")
        done.append(f"{pool['name']} (~{pool['reach_estimate']})")
    return f"Drafts ready for {len(done)} {'place' if len(done) == 1 else 'places'}: {', '.join(done)}. Nothing sent yet." if done else "No open pools to contact."


async def _call(fn, *args, mission: dict | None = None):
    """Bestehende Funktion aufrufen, mit mission=..., wenn sie das kann."""
    import inspect

    kw = {"mission": mission} if "mission" in inspect.signature(fn).parameters else {}
    return await fn(*args, **kw)


async def execute(store: Store, mission: dict) -> dict:
    """Eine Mission ausführen: bestehende Funktion aufrufen, Ergebnis und Kosten zurück in die Mission."""
    region, role, agent = mission["region"], mission["role"], mission["agent"]
    left = _left(store, region)
    if left is not None and left < mission["budget_eur"]:
        return await store.update("missions", mission["id"], dict(status="failed", result=f"Standing budget too low (€{left:.2f} left)."))
    mission = await store.update("missions", mission["id"], dict(status="running"))
    await _activity(store, f"{AGENTS[agent][0]} starts: {mission['goal']}")
    before_spent = _spent(store, region)
    before = {k: _count(store, k) for k in ("candidates", "competitors", "signals", "assessments", "pools")}
    try:
        need = store.get("needs", mission["need_id"]) if mission.get("need_id") else None
        if need is None:
            need = next((n for n in store.all("needs") if n["region"].lower() == region.lower() and n["required"] > n["available"]), None)
        if agent == "scout":
            inbound = _mod("suche_inbound")
            fresh = [s for s in store.all("signals") if s.get("region", "").lower() == region.lower() and time.time() - s["at"] < SIGNALS_STALE_MIN * 60]
            lock = getattr(inbound, "_locks", {}).get(region.lower()) if inbound else None
            if fresh or (lock is not None and lock.locked()):  # gerade erst geholt oder läuft schon: nicht doppelt bezahlen
                result = f"Signals are fresh ({len(fresh)} from the last {SIGNALS_STALE_MIN} min" + (", a refresh is running" if lock is not None and lock.locked() else "") + "), no new search."
            else:
                r = await _call(inbound.refresh, store, region, role, mission=mission) if inbound else {}
                result = f"{r.get('new', 0)} new signals ({r.get('market', 0)} market, {r.get('jobs', 0)} jobs)."
        elif agent == "sourcer" and mission["goal"].lower().startswith("rediscover"):
            tm = _mod("suche_talentmemory")
            if need is None or tm is None:
                raise ValueError("no open need or no talent memory")
            result = (await _call(tm.rediscover, store, need, mission=mission))["text"]
        elif agent == "sourcer" and mission["goal"].lower().startswith("contact"):
            result = await contact_pools(store, region, need)
        elif agent == "sourcer":
            sourcing = _mod("suche_sourcing")
            if need is None or sourcing is None:
                raise ValueError("no open need")
            await _call(sourcing.run, store, need["id"], mission=mission)
            result = f"{_count(store, 'pools') - before['pools']} new talent pools, {len(store.all('candidates')) - before['candidates']} new people, {len(store.all('competitors')) - before['competitors']} new competitors."
        elif agent == "pruefer":
            brain = _mod("suche_brain")
            r = await _call(brain.next_action, store, region, mission=mission) if brain else {}
            result = f"{r.get('assessed', 0)} reviewed, {r.get('enriched', 0)} enriched."
        elif agent == "researcher":
            research = _mod("suche_research")
            if research is None:
                raise ValueError("Data Researcher not available yet")
            r = await research.research(store, region, role)
            useful = [d["name"] for d in r if d["status"] in ("confirmed", "plausible")]
            result = f"{len(useful)} of {len(r)} demand drivers hold up" + (f": {', '.join(useful[:4])}." if useful else ".")
        elif agent == "kanal":
            channels, sourcing = _mod("suche_channels"), _mod("suche_sourcing")
            if need is None:
                raise ValueError("no open need")
            n = await _call(sourcing.update_competitors, store, need, mission=mission) if sourcing else 0
            result = f"{n} new competitors with live ads."
            if channels is not None and hasattr(channels, "plan_channels"):
                known = channels._latest(store, need["id"])  # ein neuer Plan würde die Zahlen der Budgetfrage ändern
                r = {"channels": known} if known else await _call(channels.plan_channels, store, need, mission=mission) or {}
                picked = [c.get("name") or c.get("key") for c in r.get("channels", []) if isinstance(c, dict)]
                result += f" Channels: {', '.join(p for p in picked if p) or r.get('source', 'none')}."
        elif agent in PLUGINS:
            result = await PLUGINS[agent].run_mission(store, mission)
        else:
            raise ValueError(agent)
        cost = max(0.0, _spent(store, region) - before_spent)
        out = await store.update("missions", mission["id"], dict(status="done", result=result, cost_eur=round(cost, 3)))
        await _activity(store, f"{AGENTS[agent][0]} done: {result}")
        return out
    except Exception as e:  # noqa: BLE001
        cost = max(0.0, _spent(store, region) - before_spent)
        await _activity(store, f"{AGENTS[agent][0]} stopped: {type(e).__name__}: {str(e)[:100]}")
        return await store.update("missions", mission["id"], dict(status="failed", result=f"{type(e).__name__}: {str(e)[:160]}", cost_eur=round(cost, 3)))


async def add_mission(store: Store, agent: str, region: str, role: str = "", goal: str = "", instructions: str = "",
                      budget_eur: float | None = None, source: str = "mensch", need_id: str | None = None, run: bool = True) -> dict:
    """Mission von außen anlegen (z. B. Mensch im Büro-Chat). Stabile Schnittstelle.

    run=True: läuft sofort im Hintergrund, wenn für die Region gerade keine Runde läuft; sonst nimmt die laufende
    oder nächste Runde sie zuerst. agent="chef" startet eine ganze Runde mit dieser Anweisung als Vorgabe.
    """
    if agent not in AGENTS:
        raise ValueError(f"Agent {agent} gibt es nicht")
    role = role or default_role(store, region)
    eur = MISSION_BUDGET.get(agent, 0.2) if budget_eur is None else min(MAX_MISSION_EUR, max(0.0, float(budget_eur)))
    m = await store.add("missions", dict(agent=agent, region=region, role=role, goal=goal or instructions[:120] or "Instruction",
                                         instructions=instructions, budget_eur=eur, source=source, need_id=need_id,
                                         why=f"Instruction from {'you' if source == 'mensch' else source}", status="queued"))
    await _activity(store, f"{'You' if source == 'mensch' else source} → {AGENTS[agent][0]}: {m['goal']}")
    if run and region.lower() not in _busy:
        task = asyncio.create_task(runde(store, region, role))
        store.running.add(task)
        task.add_done_callback(store.running.discard)
    return m


def _queued(store: Store, region: str) -> list[dict]:
    return [m for m in store.all("missions") if m["region"].lower() == region.lower() and m["status"] == "queued"]


async def runde(store: Store, region: str, role: str = "") -> dict:
    """Eine Runde: Chef plant, Missionen laufen nacheinander. Höchstens eine Runde gleichzeitig pro Region."""
    key = region.lower()
    if key in _busy:
        return dict(region=region, skipped=True, missions=[], why="A round is already running.")
    _busy.add(key)
    try:
        role = role or default_role(store, region)
        for m in store.all("missions"):  # nach Neustart hängengebliebene Missionen schließen
            if m["region"].lower() == key and m["status"] == "running":
                await store.update("missions", m["id"], dict(status="failed", result="Interrupted (server restart)."))
        done = []
        for m in _queued(store, region):  # Anweisungen vom Menschen zuerst
            if m["agent"] == "chef":
                await store.update("missions", m["id"], dict(status="done", result="Taken as guidance for planning."))
                continue
            done.append(await execute(store, m))
        planned, how, cost = await plan(store, region, role)
        summary = "; ".join(f"{AGENTS[m['agent']][0]}: {m['goal']}" for m in planned) or "nothing useful to do, budget kept for later"
        text = f"Search Lead hands out work. {summary}"
        sourcing = _mod("suche_sourcing")
        if cost and sourcing and await sourcing.spend(store, region, cost, text) is not None:
            pass
        else:
            await _activity(store, text, cost)
        for m in planned:
            mission = await store.add("missions", dict(region=region, role=role, status="queued",
                                                       budget_eur=m.get("budget_eur", MISSION_BUDGET[m["agent"]]), **{k: v for k, v in m.items() if k != "budget_eur"}))
            try:
                done.append(await execute(store, mission))
            except Exception as e:  # noqa: BLE001
                await _activity(store, f"Mission {m['agent']} error: {type(e).__name__}")
        try:  # Selbstverbesserung: Skill-Vorschlag bei Lücke, Review nach N Missionen
            await suggest_skill(store, briefing(store, region, role))
            await maybe_review(store, region)
        except Exception as e:  # noqa: BLE001
            print(f"[suche_hirn] self-improvement: {e!r}")
        return dict(region=region, how=how, cost_eur=cost, missions=done,
                    why=summary if planned else "Nothing useful to do right now; budget kept for later.")
    finally:
        _busy.discard(key)


# ---------- Router ----------


class MissionBody(BaseModel):
    agent: str
    region: str = "Singapore"
    role: str = ""
    goal: str = ""
    instructions: str = ""
    budget_eur: float | None = None
    source: str = "mensch"


class RundeBody(BaseModel):
    region: str
    role: str = ""


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/briefing", operation_id="suche_briefing",
             description="Everything the system knows about a case (company, profile, need, signals, competitors, funnel, assessments, sources, lessons, budget, decisions, missions); `markdown` for prompts.")
    async def get_briefing(region: str = "Singapore", role: str = "") -> dict:
        return briefing(store, region, role)

    @api.get("/agents", operation_id="suche_agents", description="The search team with role, charter and current or last mission per region.")
    async def agents(region: str = "Singapore") -> list[dict]:
        missions = [m for m in store.all("missions") if m["region"].lower() == region.lower()]
        out = []
        for key, (name, title) in AGENTS.items():
            mine = [m for m in missions if m["agent"] == key]
            current = next((m for m in reversed(mine) if m["status"] in ("running", "queued")), None)
            out.append(dict(agent=key, name=name, title=title, charter=charter(key), busy=region.lower() in _busy if key == "chef" else current is not None,
                            current=current, last=mine[-1] if mine else None))
        return out

    @api.get("/agents/{agent}/prompt", operation_id="suche_agent_prompt", description="System prompt of a search agent: charter + mission + briefing.")
    async def prompt(agent: str, region: str = "Singapore", role: str = "") -> dict:
        if agent not in AGENTS:
            raise HTTPException(404, "Agent gibt es nicht")
        return {"agent": agent, "prompt": system_prompt(agent, store, region, role)}

    @api.post("/hirn/mission", operation_id="suche_add_mission",
              description="Give a search agent (chef, scout, sourcer, pruefer, kanal) a mission; runs at once or first in the next round.")
    async def post_mission(body: MissionBody) -> dict:
        try:
            return await add_mission(store, **body.model_dump())
        except ValueError as e:
            raise HTTPException(404, str(e)) from e

    @api.post("/hirn/runde", operation_id="suche_chef_runde", description="Start a round of the Search Lead: plans 1-3 missions and runs them (in the background).")
    async def start_runde(body: RundeBody) -> dict:
        if body.region.lower() in _busy:
            return {"started": False, "why": "A round is already running."}
        task = asyncio.create_task(runde(store, body.region, body.role))
        store.running.add(task)
        task.add_done_callback(store.running.discard)
        return {"started": True}

    @api.get("/hirn/skills", operation_id="suche_skills", description="Skill library and installed skills (active, proposed, retired) per agent.")
    async def get_skills() -> dict:
        return dict(library=[{k: v for k, v in x.items() if k != "instructions"} for x in library()], skills=_skills(store, None, None))

    @api.post("/hirn/skills/install", operation_id="suche_skill_install", description="Install a skill from the library for an agent (active at once).")
    async def post_install(body: SkillBody) -> dict:
        try:
            return await install(store, body.agent, body.name)
        except ValueError as e:
            raise HTTPException(404, str(e)) from e

    @api.post("/hirn/skills/{skill_id}/rollback", operation_id="suche_skill_rollback", description="Take back the active version of a skill; the one before is active again.")
    async def post_rollback(skill_id: str) -> dict:
        try:
            return await rollback(store, skill_id)
        except ValueError as e:
            raise HTTPException(404, str(e)) from e

    @api.post("/hirn/review", operation_id="suche_agent_review",
              description="Performance review with a search agent: results, reflection, 1-3 improvements (skills) for a human to approve.")
    async def post_review(body: ReviewBody) -> dict:
        try:
            return await review(store, body.agent, body.feedback, body.region)
        except ValueError as e:
            raise HTTPException(404, str(e)) from e

    return api


class SkillBody(BaseModel):
    agent: str = ""
    name: str


class ReviewBody(BaseModel):
    agent: str
    feedback: str = ""
    region: str = ""


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        if kind == "decisions" and item.get("topic") == TOPIC_SKILL and item.get("chosen") is not None:
            await on_skill_decision(store, item)

    return on_change


# ---------- Selbstverbesserung: Skills und Mitarbeitergespräch ----------

SKILLS_DIR = CHARTERS / "skills"
REVIEW_EVERY = int(os.environ.get("HIRN_REVIEW_EVERY", "5"))  # nach so vielen erledigten Missionen schlägt der Search Lead ein Review vor
TOPIC_SKILL = "install skill"


def library() -> list[dict]:
    """Skill-Bibliothek aus data/agents/skills/*.md (Frontmatter agent, name, description, triggers)."""
    out = []
    for path in sorted(SKILLS_DIR.glob("*.md")):
        text = path.read_text()
        meta, body = {}, text
        if text.startswith("---"):
            head, _, body = text[3:].partition("\n---")
            for line in head.strip().splitlines():
                k, _, v = line.partition(":")
                meta[k.strip()] = v.strip()
        out.append(dict(key=path.stem, agent=meta.get("agent", ""), name=meta.get("name", path.stem), description=meta.get("description", ""),
                        triggers=[t.strip().lower() for t in meta.get("triggers", "").split(",") if t.strip()], instructions=body.strip()))
    return out


def _skills(store: Store, agent: str | None = None, status: str | None = "active") -> list[dict]:
    if "skills" not in _kinds_set():
        return []
    return [s for s in store.all("skills") if (agent is None or s["agent"] == agent) and (status is None or s["status"] == status)]


def _kinds_set() -> set:
    from server.models import KINDS

    return set(KINDS)


def skills_prompt(store: Store, agent: str) -> str:
    active = _skills(store, agent)
    if not active:
        return ""
    return "# Your skills (follow them)\n\n" + "\n\n".join(f"## {s['name']} (v{s['version']}, {s['source']})\n{s['instructions']}" for s in active)


def _next_version(store: Store, agent: str, name: str) -> int:
    return max((s["version"] for s in _skills(store, agent, None) if s["name"].lower() == name.lower()), default=0) + 1


async def activate(store: Store, skill: dict) -> dict:
    """Skill aktiv schalten; eine ältere aktive Version mit gleichem Namen wird retired (zurücknehmbar über rollback)."""
    for old in _skills(store, skill["agent"]):
        if old["name"].lower() == skill["name"].lower() and old["id"] != skill["id"]:
            await store.update("skills", old["id"], dict(status="retired"))
    out = await store.update("skills", skill["id"], dict(status="active"))
    await _activity(store, f"{AGENTS.get(skill['agent'], (skill['agent'],))[0]} learned skill '{skill['name']}' (v{skill['version']}, {skill['source']})")
    return out


async def rollback(store: Store, skill_id: str) -> dict:
    """Aktive Version zurücknehmen und die vorige wieder aktiv schalten, falls es eine gibt."""
    skill = store.get("skills", skill_id)
    if skill is None:
        raise ValueError("skill not found")
    await store.update("skills", skill_id, dict(status="retired"))
    prev = sorted((s for s in _skills(store, skill["agent"], "retired") if s["name"].lower() == skill["name"].lower() and s["version"] < skill["version"]),
                  key=lambda s: -s["version"])
    if prev:
        await store.update("skills", prev[0]["id"], dict(status="active"))
    await _activity(store, f"Skill '{skill['name']}' v{skill['version']} of {AGENTS.get(skill['agent'], (skill['agent'],))[0]} rolled back"
                    + (f", v{prev[0]['version']} active again" if prev else ""))
    return dict(retired=skill_id, active=prev[0]["id"] if prev else None)


async def install(store: Store, agent: str, name: str, source: str = "human") -> dict:
    """Skill aus der Bibliothek sofort installieren (Mensch hat es so gewollt)."""
    lib = next((x for x in library() if x["name"].lower() == name.lower() or x["key"] == name), None)
    if lib is None:
        raise ValueError(f"No skill '{name}' in the library")
    agent = agent or lib["agent"]
    if agent not in AGENTS:
        raise ValueError(f"Unknown agent {agent}")
    if any(s["name"].lower() == lib["name"].lower() for s in _skills(store, agent)):
        return next(s for s in _skills(store, agent) if s["name"].lower() == lib["name"].lower())
    skill = await store.add("skills", dict(agent=agent, name=lib["name"], description=lib["description"], instructions=lib["instructions"],
                                           source="library", status="proposed", version=_next_version(store, agent, lib["name"]),
                                           why=f"Installed by {source}"))
    return await activate(store, skill)


async def propose(store: Store, agent: str, name: str, description: str, instructions: str, source: str, why: str,
                  asked_by: str = "chef", topic: str = TOPIC_SKILL) -> dict:
    """Skill vorschlagen und die Freigabe beim Menschen holen (entscheiden, Mandat möglich). Wird nach Freigabe aktiv."""
    if any(s["name"].lower() == name.lower() and s["status"] == "proposed" for s in _skills(store, agent, None)):
        return next(s for s in _skills(store, agent, "proposed") if s["name"].lower() == name.lower())
    skill = await store.add("skills", dict(agent=agent, name=name, description=description, instructions=instructions, source=source,
                                           status="proposed", version=_next_version(store, agent, name), why=why))
    who = AGENTS.get(agent, (agent,))[0]
    replaces = any(s["name"].lower() == name.lower() for s in _skills(store, agent))
    d = dict(kind="other", asked_by=asked_by, topic=topic, recommended=0, reversible=True,
             question=f"{'Update' if replaces else 'Install'} skill '{name}' for {who}?",
             reason=f"{why} Skill: {description}"[:600],
             options=[dict(label="Approve skill", cost_eur=0, weeks=0, detail=f"{who} follows it from the next mission; can be rolled back"),
                      dict(label="Reject", cost_eur=0, weeks=0, detail="Nothing changes")])
    autopilot = _mod("suche_autopilot")
    decision = await autopilot.ask(store, d) if autopilot and hasattr(autopilot, "ask") else await store.add("decisions", d)
    skill = await store.update("skills", skill["id"], dict(decision_id=decision["id"]))
    if decision.get("chosen") is not None:  # Mandat hat schon entschieden
        await on_skill_decision(store, decision)
        skill = store.get("skills", skill["id"])
    return skill


async def on_skill_decision(store: Store, decision: dict) -> None:
    skill = next((s for s in _skills(store, None, "proposed") if s.get("decision_id") == decision["id"]), None)
    if skill is None:
        return
    if decision["chosen"] == 0:
        await activate(store, skill)
    else:
        await store.update("skills", skill["id"], dict(status="rejected"))
        await _activity(store, f"Skill '{skill['name']}' for {AGENTS.get(skill['agent'], (skill['agent'],))[0]} rejected")


def gap_text(b: dict) -> str:
    """Worauf Skills passen: Rolle, Profil, Warnzeichen, Lücken, Signale und gelernte Regeln des Falls (nicht das ganze briefing)."""
    a = b.get("assessments", {})
    f = b.get("funnel", {})
    bits = [b.get("role", ""), json.dumps(b.get("profile") or {}, ensure_ascii=False), " ".join(a.get("top_flags", [])), " ".join(a.get("top_gaps", [])),
            (b.get("signals") or {}).get("text", ""), " ".join(b.get("lessons", [])), " ".join(b.get("drivers", []))]
    if f.get("rejected"):
        bits.append("rejected")
    if f.get("invited") or f.get("interviewed"):
        bits.append("invited interview")
    if a.get("drop"):
        bits.append("verworfen")
    return " ".join(bits)


def _matching_library(store: Store, text: str, agent: str | None = None) -> list[dict]:
    have = {(s["agent"], s["name"].lower()) for s in _skills(store, None, None) if s["status"] in ("active", "proposed", "rejected")}
    t = text.lower()
    out = [(sum(tr in t for tr in x["triggers"]), x) for x in library() if (agent is None or x["agent"] == agent) and (x["agent"], x["name"].lower()) not in have]
    return [x for n, x in sorted(out, key=lambda p: -p[0]) if n >= 1]


async def suggest_skill(store: Store, b: dict) -> dict | None:
    """Search Lead: höchstens ein Skill-Vorschlag pro Runde, wenn das briefing eine passende Lücke zeigt."""
    if "skills" not in _kinds_set():
        return None
    open_ = [s for s in _skills(store, None, "proposed")]
    if open_:
        return None
    text = gap_text(b)
    hits = _matching_library(store, text)
    if not hits:
        return None
    x = hits[0]
    found = [t for t in x["triggers"] if t in text.lower()][:3]
    return await propose(store, x["agent"], x["name"], x["description"], x["instructions"], "library",
                         f"Search Lead sees a gap in {b['role']} {b['region']} (briefing mentions {', '.join(found)}) and no {AGENTS[x['agent']][0]} skill covers it.")


# --- Mitarbeitergespräch ---


def performance(store: Store, agent: str) -> dict:
    """Zahlen zur Leistung eines Agents: Missionen, Kosten, Ergebnisse, Fehler, Quellen, Lessons."""
    ms = [m for m in store.all("missions") if m["agent"] == agent]
    done, failed = [m for m in ms if m["status"] == "done"], [m for m in ms if m["status"] == "failed"]
    cost = round(sum(m.get("cost_eur", 0) for m in ms), 3)
    p = dict(agent=agent, name=AGENTS.get(agent, (agent,))[0], missions=len(ms), done=len(done), failed=len(failed), cost_eur=cost,
             errors=[m["result"][:100] for m in failed][-3:], lessons=len(store.all("lessons")),
             skills=[s["name"] for s in _skills(store, agent)])
    cands = store.all("candidates")
    invited = sum(c["stage"] in ("invited", "interviewed", "hired") for c in cands)
    if agent == "sourcer":
        brain = _mod("suche_brain")
        table = brain.source_table(store) if brain else {}
        dropped = [k for k, v in table.items() if v["rejected"] + v["dropped"] > 0 or v["learned"] < v["start"]]
        pools = store.all("pools") if "pools" in _kinds_set() else []
        p.update(found=len(cands), invited=invited, hired=sum(c["stage"] == "hired" for c in cands), rejected=sum(c["stage"] == "rejected" for c in cands),
                 cost_per_invite=round(cost / invited, 2) if invited else None, sources=len(table), sources_dropped=dropped,
                 best_sources=[k for k, v in sorted(table.items(), key=lambda kv: -kv[1]["learned"]) if k not in dropped][:3],
                 pools=len(pools), pools_contacted=sum(x["status"] != "found" for x in pools))
    elif agent == "pruefer":
        acts = Counter(a["next_action"] for a in store.all("assessments"))
        p.update(assessed=sum(acts.values()), by_action=dict(acts), enriched=sum(a.get("enriched", False) for a in store.all("assessments")))
    elif agent == "scout":
        p.update(signals=len(store.all("signals")))
    elif agent == "kanal":
        p.update(competitors=len(store.all("competitors")), channels=len(store.all("channels")) if "channels" in _kinds_set() else 0)
    elif agent == "researcher":
        p.update(drivers=len(store.all("drivers")) if "drivers" in _kinds_set() else 0)
    return p


def _headline(p: dict) -> str:
    bits = [f"{p['done']} of {p['missions']} missions done", f"€{p['cost_eur']:.2f} spent"]
    if p.get("cost_per_invite"):
        bits.append(f"cost per invite €{p['cost_per_invite']:.2f}")
    if "sources" in p:
        bits.append(f"{len(p['sources_dropped'])} of {p['sources']} sources dropped")
    if "assessed" in p:
        bits.append(f"{p['assessed']} leads assessed")
    if p["failed"]:
        bits.append(f"{p['failed']} failed")
    return ", ".join(bits)


def rule_review(store: Store, p: dict, feedback: str, b: dict | None) -> list[dict]:
    """Ohne Grok: Verbesserungen aus Zahlen, Bibliothek und Feedback."""
    agent, out = p["agent"], []
    if feedback:
        name = f"{p['name']} working rules"
        prev = next((s["instructions"] for s in _skills(store, agent) if s["name"].lower() == name.lower()), "")
        out.append(dict(kind="learned", name=name, description="Instructions from the manager's feedback in reviews",
                        instructions=(prev + "\n" if prev else "") + f"- {feedback.strip()}", why=f"Manager feedback in the review: “{feedback.strip()[:120]}”"))
    if agent == "sourcer" and p.get("sources_dropped"):
        best = p.get("best_sources") or []
        out.append(dict(kind="learned", name="Prefer proven sources",
                        description="Spend effort where invites came from, avoid sources with rejections",
                        instructions=f"- Avoid or double-check: {', '.join(p['sources_dropped'][:5])}.\n" + (f"- Start with: {', '.join(best)}.\n" if best else "")
                        + "- Prefer pools with real reach (uni, clubs, cycling communities) over single profiles.",
                        why=f"{len(p['sources_dropped'])} of {p['sources']} sources got rejections or drops."))
    if p["failed"]:
        out.append(dict(kind="learned", name="Fail safe", description="Avoid the errors seen in recent missions",
                        instructions="- Check budget and open need before starting.\n- If a tool fails, continue with the next step and report it.\n"
                                     + "".join(f"- Seen: {e}\n" for e in p["errors"]),
                        why=f"{p['failed']} missions failed."))
    if agent == "pruefer" and (p.get("by_action", {}).get("verwerfen", 0) > 2):
        out.append(dict(kind="library", name="Spotting fake applications", why=f"{p['by_action']['verwerfen']} leads dropped; a clear checklist saves time."))
    gt = gap_text(b or {})
    for x in _matching_library(store, gt, agent)[:1]:
        if not any(o["name"].lower() == x["name"].lower() for o in out):
            out.append(dict(kind="library", name=x["name"], why=f"Fits the current case ({', '.join([t for t in x['triggers'] if t in gt.lower()][:3])})."))
    return out[:3]


REVIEW_SYSTEM = (
    "You are the Search Lead holding a performance review (Mitarbeitergespräch) with one of your recruiting agents. "
    "Read its numbers, the manager's feedback and the case briefing. Reflect honestly in 2-3 sentences, then propose 1 to 3 concrete improvements. "
    "Each improvement is either kind=library (install one skill from the given library by exact name) or kind=learned (a new short skill: "
    "name, description, instructions as 3-6 Markdown bullets, specific to the numbers). Always give why with numbers. English. Respect the charter: only public professional information, never scrape member lists, "
    "private profiles or personal data, never send anything automatically. "
    'Answer only JSON: {"reflection": "...", "proposals": [{"kind": "library|learned", "name": "...", "description": "...", "instructions": "...", "why": "..."}]}'
)


async def review(store: Store, agent: str, feedback: str = "", region: str = "") -> dict:
    """Mitarbeitergespräch: Leistung berechnen, reflektieren (Grok, sonst Regeln), 1-3 Verbesserungen zur Freigabe vorschlagen."""
    if agent not in AGENTS:
        raise ValueError(f"Unknown agent {agent}")
    region = region or next((n["region"] for n in reversed(store.all("needs")) if n["required"] > n["available"]), "Singapore")
    p = performance(store, agent)
    b = briefing(store, region)
    lib = [dict(name=x["name"], agent=x["agent"], description=x["description"]) for x in library() if x["agent"] == agent]
    brain = _mod("suche_brain")
    data, cost = (await brain.grok_json(store, REVIEW_SYSTEM + "\n\n# Charter\n" + charter(agent)[:3000],
                                        json.dumps(dict(performance=p, feedback=feedback, library=lib, briefing=b["markdown"][:6000]), ensure_ascii=False, default=str))
                  if brain else (None, 0.0))
    how = "Grok"
    proposals = (data or {}).get("proposals") if isinstance(data, dict) else None
    if not isinstance(proposals, list) or not proposals:
        proposals, how = rule_review(store, p, feedback, b), "rules"
    reflection = str((data or {}).get("reflection", "")) if how == "Grok" else ""
    made = []
    for x in proposals[:3]:
        try:
            if x.get("kind") == "library":
                libx = next((y for y in library() if y["name"].lower() == str(x.get("name", "")).lower()), None)
                if libx is None or any(s["name"].lower() == libx["name"].lower() for s in _skills(store, agent)):
                    continue
                made.append(await propose(store, agent, libx["name"], libx["description"], libx["instructions"], "library", str(x.get("why", ""))[:300], topic=TOPIC_SKILL))
            elif x.get("name") and x.get("instructions") and not any(
                    s["name"].lower() == str(x["name"]).lower() and s["instructions"].strip() == str(x["instructions"]).strip() for s in _skills(store, agent)):
                made.append(await propose(store, agent, str(x["name"])[:80], str(x.get("description", ""))[:200], str(x["instructions"])[:2000],
                                          "human" if feedback and "feedback" in str(x.get("why", "")).lower() else "learned", str(x.get("why", ""))[:300], topic=TOPIC_SKILL))
        except Exception as e:  # noqa: BLE001
            print(f"[suche_hirn] review proposal: {e!r}")
    text = f"{p['name']} review: {_headline(p)}" + (f". {reflection}" if reflection else "") + (
        "; proposes " + ", ".join(f"skill '{s['name']}'" for s in made) if made else "; no change proposed")
    sourcing = _mod("suche_sourcing")
    if not (cost and sourcing and await sourcing.spend(store, region, cost, text) is not None):
        await _activity(store, text, cost)
    if "messages" in _kinds_set():
        await store.add("messages", dict(agent=agent, author="agent", text=text, region=region, kind="review"))
    return dict(agent=agent, how=how, performance=p, reflection=reflection, text=text, proposals=made, cost_eur=cost)


def _reviews(store: Store, agent: str | None = None) -> list[dict]:
    if "messages" not in _kinds_set():
        return []
    return [m for m in store.all("messages") if m.get("kind") == "review" and (agent is None or m["agent"] == agent)]


async def maybe_review(store: Store, region: str) -> dict | None:
    """Search Lead: nach REVIEW_EVERY erledigten Missionen seit dem letzten Review ein Mitarbeitergespräch führen (Vorschläge brauchen Freigabe)."""
    for agent in WORKERS:
        last = max((m["at"] for m in _reviews(store, agent)), default=0)
        n = sum(m["agent"] == agent and m["status"] in ("done", "failed") and m["at"] > last for m in store.all("missions"))
        if n >= REVIEW_EVERY:
            await _activity(store, f"Search Lead holds a review with {AGENTS[agent][0]} after {n} missions")
            return await review(store, agent, region=region)
    return None
