"""Channels: how to reach people in this trade and region, what it costs and brings.

plan_channels(store, need) picks 3-5 channels from data/channels/catalog.json (with Grok, else by rule) and saves them as
channels: recommendation, reason, expected applications, cost, ad text. Free ones are "organisch" and run on the standing
budget, paid ones are "empfohlen" (recommended). The budget question itself comes from the forecast. While it is open the
paid ones are "wartet" (waiting); the chosen ones become "aktiv". No real ad is bought.

assumptions(store, need_id) hands the channels to the arithmetic in auswertung_rechnen.py.
"""

import json
from datetime import date
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.store import Store

CATALOG = Path(__file__).resolve().parents[2] / "data" / "channels" / "catalog.json"
APPLICATIONS_PER_HIRE = 5  # Schätzung: von fünf Bewerbungen wird eine eingestellt
running: set[str] = set()

ROLE_WORDS = {
    "rider": ["rider", "food", "liefer", "fahrrad", "kurier", "essen", "wolt", "foodora", "grab"],
    "zusteller": ["zustell", "paket", "post", "dpd", "gls", "fahrer"],
    "monteur": ["monteur", "pv", "photovoltaik", "elektr", "install", "solar", "montage", "techniker"],
    "sanitaeter": ["sanit", "rettung", "notfall", "rotes kreuz", "pflege"],
}


def catalog() -> list[dict]:
    return json.loads(CATALOG.read_text())["channels"]


def role_key(text: str) -> str:
    t = text.lower()
    scores = {k: sum(w in t for w in words) for k, words in ROLE_WORDS.items()}
    best = max(scores, key=scores.get)
    return best if scores[best] else "zusteller"


def _rules():
    try:
        from server.slices import suche_sources
        return suche_sources
    except ImportError:
        return None


def _apply_rules(store: Store, rows: list[dict], need: dict, cat: dict, role: str) -> list[dict]:
    """Management's source rules: blocked channels out, preferred ones (also if not picked) first, cost_factor on cost, deal in the reasoning."""
    rules = _rules()
    if rules is None or not rules.active_rules(store):
        return rows
    keys = {r["key"] for r in rows}
    for c in catalog():
        probe = dict(key=c["key"], name=c["name"], group=c["group"], region=need["region"], role=need["role"])
        if c["key"] not in keys and rules.apply(store, "channels", probe)["preferred"]:
            rows.append(dict(need_id=need["id"], plan_id=rows[0]["plan_id"] if rows else "", key=c["key"], name=c["name"], region=need["region"],
                             role=need["role"], paid=c["paid"], status="empfohlen" if c["paid"] else "organisch", group=c["group"],
                             cost_eur=c["cost_eur"] if c["paid"] else 0, cost_per_application_eur=c["cost_per_application_eur"],
                             expected_applications=_expected(c, role, 4), weeks=c["weeks"] or 4, why=_why_rule(c, role, "", need["role"]),
                             ad_text=ad_text(c, need, _company(store, need)) if c["paid"] else "", source=c["source"]))
    out = []
    for r in rows:
        a = rules.apply(store, "channels", r)
        if a["blocked"]:
            continue
        if a["cost_factor"] != 1 and r["paid"]:
            r["cost_eur"] = int(round(r["cost_eur"] * a["cost_factor"]))
            r["cost_per_application_eur"] = round(r["cost_eur"] / max(1, r["expected_applications"]), 2)
        if a["preferred"]:
            deal = a["deal"] or a["rule"].get("reason", "")
            r["why"] = (f"Preferred by management{': ' + deal if deal else ''}"
                        + (f" (cost ×{a['cost_factor']:g})" if a["cost_factor"] != 1 else "") + ". " + r["why"])[:400]
        r["_pref"] = a["preferred"]
        out.append(r)
    out.sort(key=lambda r: not r.pop("_pref"))
    return out


def _brain():
    try:
        from server.slices import suche_brain
        return suche_brain
    except ImportError:
        return None


async def _book(store: Store, region: str, eur: float, text: str) -> None:
    brain = _brain()
    if brain is not None:
        try:
            await brain.book(store, region, eur, text)
            return
        except Exception as e:  # noqa: BLE001
            print(f"[suche_channels] book: {e}")
    await store.add("activities", dict(agent="suche", text=text, cost_eur=round(eur, 4)))


def _weeks_until(start: str) -> int:
    try:
        return max(1, (date.fromisoformat(start[:10]) - date.today()).days // 7)
    except ValueError:
        return 4


def _competitor_names(store: Store, region: str) -> list[str]:
    out = []
    for c in store.all("competitors"):
        if not region or region.lower() in (c.get("region") or "").lower() or not c.get("region"):
            out.append(f"{c['name']}: {c.get('note', '')}"[:160])
    return out[:8]


def _company(store: Store, need: dict) -> dict | None:
    brain = _brain()
    if brain is not None:
        try:
            profile = brain.profile_for(store, need["role"])
            company = brain.company_for(store, profile)
            if company and profile and company["industry"].lower() == profile["industry"].lower():
                return company
            return None
        except Exception:  # noqa: BLE001
            pass
    return None


def _signals(store: Store, need: dict) -> list[str]:
    out = []
    for s in store.all("signals")[-40:]:
        if s.get("region") and s["region"].lower() != need["region"].lower():
            continue
        out.append(f"{s['source']}: {s.get('metric', '')} {s.get('value') if s.get('value') is not None else ''} {s.get('note', '')}"[:160])
    return out[-10:]


# ---------- Regel ----------


def _score(ch: dict, role: str, weeks_left: int, competitors: str) -> float:
    fit = ch["fit"].get(role, 0.3)
    bonus = 0.1 if any(name.lower() in competitors for name in ch.get("competitors_use", [])) else 0
    slow = 0.15 if ch["lead_days"] > weeks_left * 7 / 2 else 0
    return fit + bonus - slow


def _expected(ch: dict, role: str, weeks: int) -> int:
    fit = ch["fit"].get(role, 0.3)
    if ch["paid"] and ch["cost_per_application_eur"]:
        return max(1, round(ch["cost_eur"] / ch["cost_per_application_eur"] * fit))
    return max(1, round(ch["applications_per_week"] * fit * weeks))


def _why_rule(ch: dict, role: str, competitors: str, label: str = "") -> str:
    used = [n for n in ch.get("competitors_use", []) if n.lower() in competitors]
    parts = [f"Fits {label or role} ({round(ch['fit'].get(role, 0.3) * 100)} out of 100)", ch["reach"]]
    if used:
        parts.append(f"{', '.join(used)} also {'hires' if len(used) == 1 else 'hire'} here")
    parts = [p[0].upper() + p[1:] for p in parts + [ch["source"]]]
    return ". ".join(parts) + "."


def rule_plan(need: dict, competitors: list[str]) -> list[dict]:
    """Ohne Grok: 2 organische und bis zu 3 bezahlte Kanäle nach Fit, Konkurrenz und Vorlaufzeit."""
    role = role_key(need["role"])
    comp = " ".join(competitors).lower()
    left = _weeks_until(need.get("start", ""))
    ranked = sorted(catalog(), key=lambda c: _score(c, role, left, comp), reverse=True)
    organic = [c for c in ranked if not c["paid"]][:2]
    paid = [c for c in ranked if c["paid"] and c["fit"].get(role, 0) >= 0.5][:3]
    return [dict(key=c["key"], why=_why_rule(c, role, comp, need["role"]), expected_applications=_expected(c, role, 4),
                 cost_eur=c["cost_eur"], weeks=c["weeks"] or 4) for c in organic + paid]


# ---------- Grok ----------

SYSTEM = (
    "You are a recruiting media planner for field service and shift work. You get a need, the company, "
    "competitors in the area, signals and a channel catalogue with estimated prices. Pick 3 to 5 channels (at least one organic, "
    "at most three paid) that bring the most applications per euro for the role, region and period. Use the competitors: where they "
    "advertise, the people are. Answer only with JSON: {\"channels\": [{\"key\": catalogue key, \"why\": one or two short English sentences, "
    "\"expected_applications\": number, \"cost_eur\": number (paid: budget for the period, organic 0), \"weeks\": number}], "
    "\"ads\": {catalogue key of a paid channel: ad text in the language of the place (English in Singapore, German in Austria), informal, at most 280 characters, with company, place, wage, no emojis}}."
)


async def grok_plan(store: Store, need: dict, company: dict | None, competitors: list[str], signals: list[str],
                    mission: dict | None = None) -> tuple[dict | None, float]:
    brain = _brain()
    if brain is None:
        return None, 0.0
    short = [{k: c[k] for k in ("key", "name", "paid", "cost_eur", "cpc_eur", "cost_per_application_eur", "weeks", "lead_days", "reach", "fit", "competitors_use")} for c in catalog()]
    user = json.dumps(dict(
        need={k: need.get(k) for k in ("role", "region", "required", "available", "start", "reason")},
        company={k: company.get(k) for k in ("name", "industry", "wage_range", "culture", "must_haves")} if company else None,
        competitors=competitors, signals=signals, catalog=short, today=date.today().isoformat(),
        mission=mission or None,
    ), ensure_ascii=False)
    from server.slices.suche_hirn import system_prompt
    return await brain.grok_json(store, SYSTEM + "\n\n" + system_prompt("kanal", store, need.get("region", ""), need.get("role", "")), user)


def ad_text(ch: dict, need: dict, company: dict | None) -> str:
    name = f"{company['name']} sucht" if company else "Wir suchen"
    wage = f" {company['wage_range']}." if company and company.get("wage_range") else ""
    return (f"{name} {need['role']} in {need['region']}. Flexible Schichten, Start ab {need.get('start', '')[:7] or 'sofort'}.{wage} "
            f"Bewirb dich in 2 Minuten, ohne Lebenslauf. Wir melden uns innerhalb von 48 Stunden.")[:300]


# ---------- Plan ----------


async def plan_channels(store: Store, need: dict, mission: dict | None = None) -> dict:
    """Empfiehlt 3-5 Kanäle für den need und legt sie als channels an. Legt keine decision an.

    Gibt {"plan_id", "channels", "decision_id", "source"} zurück (decision_id: offene Budget-Frage der Auswertung, falls schon da).
    Kann aus Kaltstart, Autopilot und Chef-Agent aufgerufen werden. mission (optional): {goal, instructions, budget_eur};
    goal und instructions gehen an Grok, budget_eur begrenzt die Summe der bezahlten Kanäle (teuerste fallen zuerst raus).
    """
    if need["id"] in running:
        return {"plan_id": "", "channels": [], "decision_id": None, "source": "already running"}
    running.add(need["id"])
    try:
        return await _plan(store, need, mission)
    finally:
        running.discard(need["id"])


async def _plan(store: Store, need: dict, mission: dict | None) -> dict:
    cat = {c["key"]: c for c in catalog()}
    company = _company(store, need)
    competitors = _competitor_names(store, need["region"])
    signals = _signals(store, need)
    data, cost = await grok_plan(store, need, company, competitors, signals, mission)
    picks, ads, source = [], {}, "rules"
    if data and isinstance(data.get("channels"), list):
        picks = [p for p in data["channels"] if isinstance(p, dict) and p.get("key") in cat][:5]
        ads = data.get("ads") if isinstance(data.get("ads"), dict) else {}
        source = "grok"
    if len(picks) < 3:
        picks, source = rule_plan(need, competitors), "rules"
    if not any(cat[p["key"]]["paid"] for p in picks) or not any(not cat[p["key"]]["paid"] for p in picks):
        extra = [p for p in rule_plan(need, competitors) if p["key"] not in {q["key"] for q in picks}]
        picks += [p for p in extra if cat[p["key"]]["paid"] != all(cat[q["key"]]["paid"] for q in picks)][:1]

    plan_id = f"{need['id']}-{len(store.all('channels'))}"
    role = role_key(need["role"])
    rows = []
    for p in picks:
        ch = cat[p["key"]]
        try:
            expected = int(p.get("expected_applications") or 0) or _expected(ch, role, 4)
            eur = int(p.get("cost_eur") or 0) if ch["paid"] else 0
            weeks = int(p.get("weeks") or 0) or ch["weeks"] or 4
        except (TypeError, ValueError):
            expected, eur, weeks = _expected(ch, role, 4), ch["cost_eur"] if ch["paid"] else 0, ch["weeks"] or 4
        if ch["paid"] and eur <= 0:
            eur = ch["cost_eur"]
        rows.append(dict(
            need_id=need["id"], plan_id=plan_id, key=ch["key"], name=ch["name"], region=need["region"], role=need["role"],
            paid=ch["paid"], status="empfohlen" if ch["paid"] else "organisch", group=ch["group"], cost_eur=eur,
            cost_per_application_eur=round(eur / expected, 2) if ch["paid"] else ch["cost_per_application_eur"],
            expected_applications=expected, weeks=weeks, why=str(p.get("why") or "")[:400] or _why_rule(ch, role, " ".join(competitors).lower(), need["role"]),
            ad_text=(str(ads.get(ch["key"]) or "")[:400] or ad_text(ch, need, company)) if ch["paid"] else "",
            source=ch["source"],
        ))

    rows = _apply_rules(store, rows, need, cat, role)
    cap = (mission or {}).get("budget_eur")
    if isinstance(cap, (int, float)):
        for r in sorted([r for r in rows if r["paid"]], key=lambda r: r["cost_eur"], reverse=True):
            if sum(x["cost_eur"] for x in rows if x["paid"]) <= cap:
                break
            rows.remove(r)
    paid = [r for r in rows if r["paid"]]
    open_decision = next((d for d in store.all("decisions") if d["kind"] == "budget" and d.get("need_id") == need["id"] and d.get("chosen") is None), None)
    for r in paid:
        r["status"], r["decision_id"] = ("wartet", open_decision["id"]) if open_decision else ("empfohlen", None)
    decision_id = open_decision["id"] if open_decision else None
    saved = [await store.add("channels", r) for r in rows]
    organic = [r["name"] for r in rows if not r["paid"]]
    await _book(store, need["region"], cost,
                f"Channel plan {need['role']} in {need['region']}: {len(rows)} channels. Running organically: {', '.join(organic) or 'nothing'}."
                + (f" {len(paid)} paid ones recommended (€{sum(r['cost_eur'] for r in paid):,}), approval through the budget question." if paid else ""))
    return {"plan_id": plan_id, "channels": saved, "decision_id": decision_id, "source": source}


def _latest(store: Store, need_id: str) -> list[dict]:
    rows = [c for c in store.all("channels") if c.get("need_id") == need_id]
    last = rows[-1]["plan_id"] if rows else None
    return [c for c in rows if c["plan_id"] == last]


GROUP_WORDS = {
    "jobboerse": ["jobbörse", "jobboerse", "inserat", "karriere", "willhaben", "jobstreet", "fastjobs", "mycareersfuture", "job board", "indeed", "stepstone", "ams"],
    "social": ["social", "meta", "instagram", "facebook", "tiktok", "google", "plakat", "flyer", "anzeige"],
    "empfehlung": ["empfehlung"],
    "ansprache": ["ansprache"],
}


def _in_option(c: dict, option: dict) -> bool:
    text = f"{option.get('label', '')} {option.get('detail', '')}".lower()
    return c["name"].lower().split(" (")[0] in text or any(w in text for w in GROUP_WORDS.get(c.get("group", ""), []))


async def on_decision(store: Store, decision: dict) -> int:
    """Budget-decision zum need: offen -> bezahlte Kanäle "wartet"; gewählt -> passende "aktiv", übrige "abgelehnt". Schaltet nichts echt."""
    if not decision.get("need_id"):
        return 0
    paid = [c for c in _latest(store, decision["need_id"]) if c["paid"] and c["status"] in ("empfohlen", "wartet")]
    if not paid:
        return 0
    if decision.get("chosen") is None:
        for c in paid:
            if c["status"] == "empfohlen":
                await store.update("channels", c["id"], {"status": "wartet", "decision_id": decision["id"]})
        return 0
    options = decision.get("options") or []
    option = options[decision["chosen"]] if 0 <= decision["chosen"] < len(options) else {"label": "?", "cost_eur": 0}
    hits = [c for c in paid if _in_option(c, option)]
    if not hits and option.get("cost_eur", 0) > 0 and not any(_in_option(c, o) for o in options for c in paid):
        hits = paid  # Optionen nennen keine Kanäle: Budget freigegeben heißt alle empfohlenen
    on = []
    for c in paid:
        active = c in hits
        await store.update("channels", c["id"], {"status": "aktiv" if active else "abgelehnt", "decision_id": decision["id"]})
        if active:
            on.append(c["name"])
    await store.add("activities", dict(
        agent="suche", cost_eur=0,
        text=(f"Channels active ({option['label']}): {', '.join(on)}. Ad texts are ready, nothing is published automatically."
              if on else f"Management: {option['label']}. Paid channels stay off, organic ones keep running.")))
    return len(on)


def assumptions(store: Store, need_id: str) -> list[dict]:
    """Kanäle des letzten Plans im Format von auswertung_rechnen.Channel, pro group zusammengefasst (Summe Kosten und Tempo)."""
    cat = {c["key"]: c for c in catalog()}
    out: dict[str, dict] = {}
    for c in _latest(store, need_id):
        if c["status"] == "abgelehnt" or c["key"] not in cat:
            continue
        k, factor = cat[c["key"]], 1.0
        if (rules := _rules()) is not None:  # management's source rules: blocked out, deals lower the cost per talk
            a = rules.apply(store, "channels", c)
            if a["blocked"]:
                continue
            factor = a["cost_factor"]
        g = out.setdefault(k["group"], dict(key=k["group"], name="", fixed_eur=0, eur_per_talk=0, talks_per_week=0, lead_weeks=99, pass_rate=0, channels=[]))
        g["channels"].append(c["name"])
        g["fixed_eur"] += c["cost_eur"]
        g["talks_per_week"] = round(g["talks_per_week"] + k["talks_per_week"], 1)
        g["lead_weeks"] = min(g["lead_weeks"], k["lead_weeks"])
        n = len(g["channels"])
        g["eur_per_talk"] = round((g["eur_per_talk"] * (n - 1) + k["eur_per_talk"] * factor) / n, 1)
        g["pass_rate"] = round((g["pass_rate"] * (n - 1) + k["pass_rate"]) / n, 2)
        g["name"] = ", ".join(g["channels"])
    return list(out.values())


class PlanBody(BaseModel):
    need_id: str


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.post("/channels/plan", operation_id="suche_channels_plan",
              description="Recommends 3-5 channels (organic and paid) for a need, with cost, expected applications, reasoning and ad text.")
    async def plan(body: PlanBody) -> dict:
        need = store.get("needs", body.need_id)
        if need is None:
            raise HTTPException(404, "need not found")
        return await plan_channels(store, need)

    @api.get("/channels/assumptions", operation_id="suche_channels_assumptions",
             description="Recommended channels of a need in the format of the forecast channel assumptions (per group).")
    async def get_assumptions(need_id: str) -> list[dict]:
        return assumptions(store, need_id)

    @api.get("/channels/catalog", operation_id="suche_channels_catalog", description="Channel catalogue with estimated prices.")
    async def get_catalog() -> list[dict]:
        return catalog()

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        if kind == "decisions" and item.get("kind") == "budget":
            await on_decision(store, item)

    return on_change

