"""Cold start from one sentence, and a feasibility check with pay data.

"Delivery service in Singapore needs 20 riders from January" → profile → company → need → signals → feasibility → search or question → check.
Every step is an activity and is kept in the `kaltstart` object, so that the page can show the steps.
"""

import asyncio
import json
import math
import re
import time

from fastapi import APIRouter, HTTPException

from server.slices import suche_brain as brain
from server.slices import suche_inbound as inbound
from server.store import Store

NAME = "suche"
STEPS = [
    ("verstehen", "Understand the request"), ("profil", "Pick a role profile"), ("firma", "Understand the company"), ("bedarf", "Set up the need"),
    ("signale", "Check market and job market"), ("machbar", "Check feasibility"), ("suche", "Start the search"), ("bewerten", "Check candidates"),
]
MONTHS = {"january": 1, "february": 2, "march": 3, "may": 5, "june": 6, "july": 7, "october": 10, "december": 12, "jän": 1, "jan": 1, "feb": 2, "mär": 3, "mar": 3, "apr": 4, "mai": 5, "jun": 6, "jul": 7, "aug": 8, "sep": 9, "okt": 10, "oct": 10, "nov": 11, "dez": 12, "dec": 12}
# Anteil der Bevölkerung, der den Beruf kann, und davon wechselbereit
SHARE = {"pv-monteur": 0.004, "food-rider": 0.006, "sanitaeter": 0.003, "zusteller": 0.005}
OPEN_TO_MOVE = 0.06
WAGE = {"pv-monteur": 2900, "food-rider": 2000, "sanitaeter": 2600, "zusteller": 2250}
OUTREACH_EUR, AD_EUR = 150, 450
NEXT_EN = {"einladen": "to invite", "anreichern": "to look into", "pruefen": "to review", "verwerfen": "to drop"}
VERDICT_EN = {"realistisch": "realistic", "knapp": "tight", "unrealistisch": "unrealistic"}


def de(n: float) -> str:
    return f"{n:,.0f}"


def long_day(iso: str) -> str:
    t = time.strptime(iso[:10], "%Y-%m-%d")
    return f"{t.tm_mday} {time.strftime('%B %Y', t)}"


async def _say(store: Store, text: str, cost: float = 0) -> None:
    await store.add("activities", dict(agent="suche", text=text, cost_eur=cost))


# ---------- Satz verstehen ----------

PARSE_SYSTEM = (
    "Read a sentence (German or English) in which a company is looking for staff. Answer only JSON, role in German as used in Austria (e.g. Food-Rider, Sanitäter): "
    '{"company": "Name oder leer", "industry": "Branche", "role": "Berufsbezeichnung Einzahl", "region": "Stadt oder Region", '
    '"required": Zahl, "start": "YYYY-MM-01", "reason": "ein kurzer Satz, warum"}. Heute ist ' + time.strftime("%Y-%m-%d") + ".")


def parse_rules(text: str) -> dict:
    t = text.lower()
    n = re.search(r"\b(\d{1,4})\b", text)
    month = next((m for k, m in MONTHS.items() if re.search(rf"\b{k}", t)), None)
    year, now_m = int(time.strftime("%Y")), int(time.strftime("%m"))
    start = f"{year + (month <= now_m)}-{month:02d}-01" if month else f"{year + (now_m >= 11)}-{(now_m + 2 - 1) % 12 + 1:02d}-01"
    company = next((text.split(w)[0].strip() for w in (" sucht", " needs", " is looking", " seeks", " wants") if w in text), "")
    return {"company": company, "region": brain.region_in(text), "required": int(n[1]) if n else 3, "start": start, "reason": text.strip(),
            "explicit_required": bool(n), "explicit_start": bool(month)}


async def understand(store: Store, text: str) -> tuple[dict, float]:
    rules = parse_rules(text)
    data, cost = await brain.grok_json(store, PARSE_SYSTEM, text)
    if not data:
        return rules, 0.0
    out = {**rules, **{k: v for k, v in data.items() if v not in ("", None, 0) and not k.startswith("explicit")}}
    try:
        out["required"] = int(out["required"])
    except (TypeError, ValueError):
        out["required"] = rules["required"]
    if not re.match(r"\d{4}-\d{2}-\d{2}$", str(out.get("start", ""))):
        out["start"] = rules["start"]
    elif out["start"] < time.strftime("%Y-%m-%d"):  # Grok kennt das heutige Datum nicht: "ab März" liegt in der Zukunft
        out["start"] = rules["start"] if rules.get("explicit_start") else f"{int(out['start'][:4]) + 1}{out['start'][4:]}"
    return out, cost


# ---------- Machbarkeit ----------


def _wages(texts: list[str]) -> list[int]:
    out = []
    for t in texts:
        for a in re.findall(r"(\d[\d.]{2,5})\s*(?:bis|-|–)?\s*(?:\d[\d.]{2,5})?\s*(?:€|euro|eur)", t.lower()):
            v = int(a.replace(".", ""))
            if 1200 <= v <= 6000:
                out.append(v)
        for a, unit in re.findall(r"€\s?(\d[\d,.]*)\s*(?:gross\s*)?(?:per\s*(hour|month))?", t.lower()):
            v = float(a.replace(",", "")) if re.search(r",\d{3}", a) else float(a.replace(",", "."))
            if unit == "hour" and 8 <= v <= 40:
                out.append(int(v * 167))
            elif 1200 <= v <= 6000:
                out.append(int(v))
        hourly = re.findall(r"(\d{1,2}(?:,\d{1,2})?)\s*(?:€|euro)\s*(?:brutto\s*)?(?:pro|die|/)\s*stunde", t.lower())
        if "stundenlohn" in t.lower():
            hourly += re.findall(r"\b(\d{1,2}(?:,\d{1,2})?)\b", t.lower().split("stundenlohn", 1)[1])[:2]
        for a in hourly:
            v = float(a.replace(",", "."))
            if 8 <= v <= 40:
                out.append(int(v * 167))
    return out


def facts(store: Store, need: dict) -> dict:
    region, role = need["region"], need["role"]
    profile = brain.profile_for(store, role) or {}
    company = brain.company_for(store, profile or None) or {}
    mode, limit = profile.get("catchment_mode", "car"), profile.get("catchment_min", 45)
    places = [p for p in brain.PLACES.get(region, {}) if not p.startswith("_") and (brain.travel_min(region, p, mode) or 999) <= limit]
    r = region.lower()
    sigs = [s for s in store.all("signals") if r in s["region"].lower() or s["region"] in places]
    population = sum(s["value"] or 0 for s in sigs if s["kind"] == "public" and s["metric"] == "einwohner"
                     and (brain.travel_min(region, s["region"], mode) or 999) <= limit)
    sigs = [s for s in sigs if s["kind"] in ("public", "market") or not s["role"] or s["role"].lower() == role.lower() or s["source"] == "Machbarkeit" and s["role"] == role]
    sigs = [s for s in sigs if s["source"] != "Machbarkeit"]
    open_jobs = sum(s["value"] or 0 for s in sigs if s["kind"] == "jobs" and s["metric"] == "offene_stellen") + \
        sum(1 for s in sigs if s["kind"] == "jobs" and s["metric"] == "stellenanzeige")
    comps = [c for c in store.all("competitors") if r in c["region"].lower() or c["region"] in places]
    market_wages = _wages([c["note"] for c in comps] + [s["note"] for s in sigs if s["kind"] == "jobs"])
    own = _wages([company.get("wage_range", "")])
    key = profile.get("key", "")
    pool = int(population * SHARE.get(key, 0.004) * OPEN_TO_MOVE) if population else 0
    gap = max(1, need["required"] - need["available"])
    budget = next((b for b in store.all("budgets") if b["region"].lower() == r), None)
    return dict(
        gap=gap, population=int(population), pool=pool, open_jobs=int(open_jobs), competitors=len(comps),
        market_wage=int(sorted(market_wages)[len(market_wages) // 2]) if market_wages else WAGE.get(key, 2500),
        wage_min=min(market_wages) if market_wages else int(WAGE.get(key, 2500) * 0.9),
        wage_max=max(market_wages) if market_wages else int(WAGE.get(key, 2500) * 1.1),
        own_wage=min(own) if own else WAGE.get(key, 2500), wage_known=bool(market_wages),
        weeks_to_start=_weeks_until(need.get("start", "")),
        budget_left=round(budget["monthly_eur"] - budget["spent_eur"], 2) if budget else 0, key=key,
        catchment=f"{profile.get('catchment_min', 45)} min by {profile.get('catchment_mode', 'car')}",
    )


def _weeks_until(start: str) -> int | None:
    try:
        return max(0, int((time.mktime(time.strptime(start[:10], "%Y-%m-%d")) - time.time()) // (7 * 86400)))
    except (ValueError, OverflowError):
        return None


def judge(f: dict) -> dict:
    """Regeln: Pool gegen Konkurrenz und Bedarf, Lohn gegen Markt."""
    demand = f["gap"] + f["open_jobs"]
    ratio = f["pool"] / demand if demand else 0
    wage_gap = (f["own_wage"] - f["market_wage"]) / f["market_wage"] if f["market_wage"] else 0
    reasons = []
    if f["population"]:
        reasons.append(f"About {de(f['population'])} people live within the catchment ({f['catchment']}); an estimated {de(f['pool'])} can do the job and are open to a move")
    else:
        reasons.append("No population figure for the catchment, pool estimated")
        ratio = 1.5
    reasons.append(f"You need {f['gap']}, others are hiring {f['open_jobs']} right now" + (f" ({f['competitors']} known competitors)" if f['competitors'] else ""))
    reasons.append(f"Your wage about €{de(f['own_wage'])}, market about €{de(f['market_wage'])} ({wage_gap:+.0%})" + ("" if f["wage_known"] else ", market wage estimated"))
    score = ratio * (1 + 2 * wage_gap)
    weeks = max(3, min(26, math.ceil(3 + 0.4 * f["gap"] + 12 * f["gap"] / max(1, f["pool"]) * (1 + f["open_jobs"] / max(1, f["pool"])) - 10 * wage_gap)))
    if f.get("weeks_to_start") is not None and weeks > f["weeks_to_start"]:
        score = min(score, 2.4 if score >= 2.5 else 0.9)
        reasons.append(f"Only {f['weeks_to_start']} {'week' if f['weeks_to_start'] == 1 else 'weeks'} until the start, direct outreach needs about {weeks}")
    verdict = "realistisch" if score >= 2.5 else "knapp" if score >= 1 else "unrealistisch"
    summary = {
        "realistisch": f"Direct outreach alone finds {f['gap']} people in about {weeks} weeks.",
        "knapp": f"Direct outreach alone is tight: about {weeks} weeks for {f['gap']} people.",
        "unrealistisch": f"Direct outreach alone takes about {weeks} weeks for {f['gap']} people.",
    }[verdict]
    return dict(verdict=verdict, summary=summary, reasons=reasons, weeks=weeks)


FEAS_SYSTEM = (
    "You are an honest recruiting advisor for field service and shift work. Judge whether direct outreach alone, without paid channels, can fill the need. "
    "Use only the given numbers, no cost options. Answer only JSON, texts in English: "
    '{"verdict":"realistisch|knapp|unrealistisch","summary":"one sentence with numbers","reasons":["2-4 short reasons with numbers"]}')


async def feasibility(store: Store, need: dict, mission: dict | None = None) -> dict:
    """Markt-Realität für einen need: Pool im Einzugsgebiet, offene Konkurrenz-Stellen, Lohnspanne, Ampel mit Begründung.

    Speichert ein feasibility-Objekt und signals (kind market/jobs, source "Machbarkeit"), die die Auswertung nutzen kann. Keine decision.
    """
    f = facts(store, need)
    result = judge(f)
    data, cost = await brain.grok_json(store, FEAS_SYSTEM, json.dumps({"need": {k: need[k] for k in ("region", "role", "required", "available", "start")},
                                                                      "facts": f, "rules_suggestion": result, "mission": mission}, ensure_ascii=False, default=str))
    how = "rules"
    if data and data.get("verdict") in ("realistisch", "knapp", "unrealistisch"):
        result = {**result, "verdict": data["verdict"], "summary": str(data.get("summary") or result["summary"]),
                  "reasons": [str(r) for r in data.get("reasons", [])][:4] or result["reasons"]}
        how = "Grok"
    if cost:
        await inbound.spend(store, need["region"], cost, f"Feasibility for {need['role']} in {need['region']} checked (Grok)")
    numbers = {k: v for k, v in f.items() if k in ("gap", "population", "pool", "open_jobs", "competitors", "market_wage", "own_wage", "wage_min", "wage_max", "budget_left", "catchment")}
    prev = next((x for x in store.all("feasibility") if x["need_id"] == need["id"]), None)
    body = dict(need_id=need["id"], verdict=result["verdict"], summary=result["summary"], numbers=numbers, reasons=result["reasons"])
    saved = await store.update("feasibility", prev["id"], body) if prev else await store.add("feasibility", body)
    period, region, role = time.strftime("%Y-%m"), need["region"], need["role"]
    have = {(s["metric"], s["region"], s["role"], s["period"]) for s in store.all("signals") if s["source"] == "Machbarkeit"}
    for kind, metric, value, note in [
        ("market", "pool_wechselbereit", f["pool"], f"An estimated {de(f['pool'])} people in the catchment ({f['catchment']}) can do the job and are open to a move."),
        ("jobs", "konkurrenz_offene_stellen", f["open_jobs"], f"{f['open_jobs']} openings for the same role elsewhere."),
        ("jobs", "lohn_markt_median", f["market_wage"], f"Competitor wages about €{de(f['wage_min'])} to €{de(f['wage_max'])} gross per month, your wage €{de(f['own_wage'])}."),
        ("market", "machbarkeit", {"realistisch": 2, "knapp": 1, "unrealistisch": 0}[result["verdict"]], f"Traffic light {VERDICT_EN[result['verdict']]}: {result['summary']}"),
    ]:
        if (metric, region, role, period) not in have:
            await store.add("signals", dict(source="Machbarkeit", kind=kind, region=region, role=role, metric=metric, value=float(value), period=period, url="", note=note))
    await _say(store, f"Feasibility {role} {region}: {VERDICT_EN[result['verdict']]}. {result['summary']}")
    return saved


# ---------- Kaltstart ----------


SITE_SYSTEM = (
    "Lies die Website einer Firma, die Außendienst- oder Schichtpersonal sucht. Antwort nur JSON: "
    '{"name":"","industry":"","locations":["Orte"],"offer":"was sie anbieten, 1 Satz","tone":"wie sie schreiben, 3-5 Wörter",'
    '"benefits":["für Mitarbeitende"],"wage_range":"Lohnhinweise oder leer","must_haves":["was sie von Leuten verlangen"],"culture":"1 Satz"}. '
    "Nur was auf der Seite steht, nichts erfinden.")


async def company_from_site(store: Store, url: str, region: str) -> tuple[dict | None, str]:
    """Website scrapen (Olostep) und mit Grok in ein Company-Objekt übersetzen. (None, Grund) ohne Keys oder bei Fehler."""
    import httpx

    key = inbound._env("OLOSTEP_API_KEY")
    if not key:
        return None, "website reading is off"
    if not await inbound.spend(store, region, inbound.EUR_PER_OLOSTEP_CALL, f"Read website: {url}"):
        return None, "standing budget too low"
    try:
        async with httpx.AsyncClient(timeout=inbound.TIMEOUT) as http:
            r = await http.post(f"{inbound.OLOSTEP}/scrapes", headers={"Authorization": f"Bearer {key}"},
                                json={"url_to_scrape": url, "formats": ["markdown"]})
            r.raise_for_status()
            text = (r.json().get("result") or {}).get("markdown_content") or ""
    except Exception as e:  # noqa: BLE001
        return None, "website could not be read"
    brain.save_raw(store, "scrape", url, text)
    data, cost = await brain.grok_json(store, SITE_SYSTEM, text[:15000])
    if cost:
        await inbound.spend(store, region, cost, f"Understood the website {url}")
    if not data or not data.get("name"):
        title = next((line.strip("# ").strip() for line in text.splitlines() if line.strip()), "")
        return ({"name": title[:80], "website": url, "notes": text[:300]} if title else None), "read the title only"
    out = {k: data[k] for k in ("name", "industry", "locations", "offer", "tone", "benefits", "wage_range", "must_haves", "culture") if data.get(k)}
    return {**out, "website": url}, "read the website"


async def _company(store: Store, parsed: dict, profile: dict, url: str = "") -> tuple[dict, str]:
    await brain.seed(store)
    if url:
        site, why = await company_from_site(store, url, parsed["region"])
        if site:
            existing = next((c for c in store.all("companies") if c["name"].lower() == site["name"].lower() or c.get("website") == url), None)
            body = {"industry": profile.get("industry", ""), "locations": [parsed["region"]], **site}
            if existing:
                return await store.update("companies", existing["id"], body), f"{why}, company updated"
            return await store.add("companies", body), why
        fallback = next((c for c in store.all("companies") if c["industry"].lower() == profile["industry"].lower()), None)
        if fallback:
            return fallback, f"{why}, using the demo company"
    return await _pick_company(store, parsed, profile), "from memory"


async def _pick_company(store: Store, parsed: dict, profile: dict) -> dict:
    name = parsed.get("company") or ""
    for c in store.all("companies"):
        same_trade = c["industry"].lower() == profile["industry"].lower()
        if (name and name.lower() in c["name"].lower()) or (same_trade and (not name or parsed["region"] in c["locations"])):
            return c
    places = [p for p, m in brain.PLACES.get(parsed["region"], {}).items() if not p.startswith("_") and isinstance(m, int) and m <= profile["catchment_min"]]
    wage = WAGE.get(profile["key"], 2500)
    return await store.add("companies", dict(
        name=name or f"{profile['industry']} {parsed['region']}", industry=profile.get("industry", ""), locations=places or [parsed["region"]],
        wage_range=f"about €{de(wage)} gross per month (assumed, please check)", must_haves=profile.get("requirements", [])[:2],
        no_gos=[], culture="", notes=f"Created by the agent from: {parsed['reason']}"))


async def apply_request(store: Store, need: dict, parsed: dict, who: str) -> tuple[dict, str]:
    """Nennt der Satz eine Anzahl oder einen Start, gilt das für den need der Auswertung (einmal per update); sonst bleibt ihr Wert."""
    changes, said = {}, []
    if parsed.get("explicit_required") and need["required"] - need["available"] != parsed["required"]:
        changes["required"] = need["available"] + parsed["required"]
        said.append(f"{parsed['required']} {need['role']}")
    if parsed.get("explicit_start") and need["start"][:7] != parsed["start"][:7]:
        changes["start"] = parsed["start"]
        said.append(f"from {time.strftime('%B %Y', time.strptime(parsed['start'][:10], '%Y-%m-%d'))}")
    if not changes:
        return need, who
    note = f"set by request: {' '.join(said)}"
    reason = need.get("reason", "")
    changes["reason"] = f"{reason.split('; set by request:')[0].rstrip('. ')}; {note}" if reason else note
    old = f"{need['required'] - need['available']} from {need['start']}"
    need = await store.update("needs", need["id"], changes)
    await _say(store, f"Cold start: the request says {' '.join(said)}, so the need for {need['region']} is now {need['required'] - need['available']} "
                      f"from {need['start']} (the forecast had {old})")
    return need, f"{who}, {note}"


async def kickoff(store: Store, text: str, url: str = "", mission: dict | None = None) -> dict:
    """Startet den Kaltstart im Hintergrund. mission (goal, instructions, budget_eur) vom Chef-Agent geht an die Grok-Schritte."""
    ks = await store.add("kaltstarts", dict(text=text, url=url, steps=[dict(key=k, label=label) for k, label in STEPS]))
    task = asyncio.create_task(run(store, ks["id"], mission))
    store.running.add(task)
    task.add_done_callback(store.running.discard)
    return ks


async def run(store: Store, ks_id: str, mission: dict | None = None) -> None:
    ks = store.get("kaltstarts", ks_id)
    steps = {s["key"]: s for s in ks["steps"]}

    async def step(key: str, status: str, detail: str = "", **extra) -> None:
        steps[key].update(status=status, detail=detail)
        await store.update("kaltstarts", ks_id, dict(steps=list(steps.values()), **extra))
        if status in ("fertig", "fehler", "uebersprungen") and detail:
            await _say(store, f"Cold start, {steps[key]['label']}: {detail}")

    current = "verstehen"
    try:
        await step("verstehen", "laeuft")
        parsed, cost = await understand(store, ks["text"] + (f"\nAuftrag: {mission.get('instructions', '')}" if mission else ""))
        profile = await brain.ensure_profile(store, ks["text"])
        parsed["region"] = brain.region_in(parsed.get("region") or "") or parsed.get("region") or "Singapore"
        region = parsed["region"]
        if not any(b["region"].lower() == region.lower() for b in store.all("budgets")):
            await store.add("budgets", dict(region=region, monthly_eur=300, month=time.strftime("%Y-%m"), note="Created for a new search"))
        if cost:
            await inbound.spend(store, region, cost, "Cold start: request understood with Grok")
        await step("verstehen", "fertig", f"{parsed['required']} × {parsed.get('role') or profile['role']} in {region} from {long_day(parsed['start']) if not parsed.get("explicit_start") else time.strftime("%B %Y", time.strptime(parsed["start"], "%Y-%m-%d"))}")

        current = "profil"
        await step("profil", "fertig", f"Profile {profile['role']} ({profile['industry']}): {', '.join(profile['requirements'][:3])}", profile_key=profile["key"])

        current = "firma"
        await step("firma", "laeuft", f"Reading {ks['url']}" if ks.get("url") else "")
        company, how = await _company(store, parsed, profile, ks.get("url", ""))
        extra = f"; offer: {company['offer']}" if company.get("offer") else ""
        await step("firma", "fertig", f"{company['name']} ({how}), places {', '.join(company['locations'][:4])}, wage {company.get('wage_range') or '?'}{extra}", company=company["name"])

        current = "bedarf"
        await step("bedarf", "laeuft", "Plan added, waiting for the forecast")
        before = {n["id"]: n for n in store.all("needs")}
        await store.add("plans", dict(text=ks["text"], region=region, role=profile["role"], start=parsed["start"]))
        need, who = None, "from the forecast"
        for _ in range(40):  # die Auswertung legt einen need an oder aktualisiert den vorhandenen
            need = next((n for n in reversed(store.all("needs")) if n["region"].lower() == region.lower() and before.get(n["id"]) != n), None)
            if need:
                break
            await asyncio.sleep(0.5)
            same = next((n for n in reversed(store.all("needs")) if n["region"].lower() == region.lower()
                         and (brain.profile_for(store, n["role"]) or {}).get("key") == profile["key"]), None)
            if same and _ >= 8:  # Auswertung rechnet schon für diese Region und Rolle und hat nichts geändert
                need, who = same, "from the forecast, already there"
                break
        if need is None:
            who = "set up by search, the forecast did not answer"
            need = await store.add("needs", dict(region=region, role=profile["role"], required=parsed["required"], available=0, start=parsed["start"],
                                                 reason=f"From “{ks['text']}”"))
        need, who = await apply_request(store, need, parsed, who)
        from server.slices import suche_channels
        if not suche_channels._latest(store, need["id"]):  # vor der Budgetfrage, damit sie mit den echten Kanälen rechnet
            await suche_channels.plan_channels(store, need)
        await step("bedarf", "fertig", f"{need['required'] - need['available']} × {need['role']} in {region} from {long_day(need['start'])} ({who})", need_id=need["id"])

        current = "signale"
        await step("signale", "laeuft")
        r = await inbound.refresh(store, region, profile["role"])
        have = [s for s in store.all("signals") if s["region"].lower() == region.lower() or s["kind"] == "public"]
        n = {k: sum(s["kind"] == k for s in have if k == "public" or s["role"] == profile["role"]) for k in ("market", "jobs")}
        await step("signale", "fertig", f"{r['new']} new signals ({r['how']}), {n['market']} market and {n['jobs']} job market in total for {profile['role']}")

        current = "machbar"
        await step("machbar", "laeuft")
        feas = await feasibility(store, need, mission)
        await step("machbar", "fertig", f"{VERDICT_EN[feas['verdict']]}: {feas['summary']}")

        current = "suche"
        left = feas["numbers"].get("budget_left", 0)
        from server.slices import suche_sourcing as sourcing
        has_demo = bool(__import__("server.slices.suche_llm", fromlist=["x"]).available() and inbound._env("OLOSTEP_API_KEY")) or _fixtures_for(profile, region)
        if isinstance(left, (int, float)) and left >= 5 and has_demo:
            await step("suche", "laeuft", f"€{left:.0f} of standing budget left, searching without approval")
            await sourcing.run(store, need["id"])
            found = sum(c.get("need_id") == need["id"] for c in store.all("candidates"))
            await step("suche", "fertig", f"{found} people found, standing budget {region}")
        elif not has_demo:
            await step("suche", "uebersprungen", "No API keys and no demo candidates for this role yet")
        else:
            await step("suche", "uebersprungen", f"Standing budget {region} too low (€{left} left), waiting for a budget decision")

        current = "bewerten"
        await step("bewerten", "laeuft")
        await asyncio.sleep(2)  # die Bewertung im Listener sammelt 1,5 s
        await brain.next_action(store, region, mission)
        acts = [a for a in store.all("assessments") if a["target_kind"] == "candidates"
                and (store.get("candidates", a["target_id"]) or {}).get("need_id") == need["id"]]
        counts = {x: sum(a["next_action"] == x for a in acts) for x in ("einladen", "anreichern", "pruefen", "verwerfen")}
        await step("bewerten", "fertig", f"{len(acts)} checked: " + ", ".join(f"{n} {NEXT_EN[k]}" for k, n in counts.items() if n) if acts else "No candidates to check yet")
        await store.update("kaltstarts", ks_id, dict(status="fertig"))
    except Exception as e:  # noqa: BLE001
        print(f"[suche_kaltstart] {current}: {e!r}")
        await step(current, "fehler", f"{type(e).__name__}: {e}"[:160])
        await store.update("kaltstarts", ks_id, dict(status="fehler"))


def _fixtures_for(profile: dict, region: str) -> bool:
    """Gibt es Demo-Kandidaten für diese Rolle und Region (ohne Keys)?"""
    try:
        from server.slices import suche_fixtures  # vom Demo-Daten-Teil, falls da

        pick = getattr(suche_fixtures, "pick", None)
        if pick is not None:
            case = pick(region, profile["role"])
            r, c = profile["role"].lower(), case["role"].lower()
            return case["region"].lower() == region.lower() and (r[:4] in c or c[:4] in r) and bool(case["candidates"])
    except ImportError:
        pass
    return profile["key"] == "pv-monteur" and region.lower() == "singapore"


async def startup(store: Store) -> None:
    """Nach einem Neustart: was als laufend gespeichert ist, läuft nicht mehr (Task ist weg). Auf Fehler setzen, damit nichts den Knopf sperrt."""
    n = 0
    for ks in store.all("kaltstarts"):
        if ks["status"] == "laeuft":
            steps = [{**s, "status": "fehler", "detail": "Interrupted by a server restart"} if s["status"] == "laeuft" else s for s in ks["steps"]]
            await store.update("kaltstarts", ks["id"], dict(status="fehler", steps=steps))
            n += 1
    for m in store.all("missions") if "missions" in __import__("server.models", fromlist=["KINDS"]).KINDS else []:
        if m["status"] in ("running", "queued"):
            await store.update("missions", m["id"], dict(status="failed", result="Interrupted by a server restart"))
            n += 1
    if n:
        await _say(store, f"Server restarted: {n} interrupted runs marked as stopped, you can start again")


# ---------- Router ----------


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.post("/kaltstart", operation_id="kaltstart", description="Set everything up from a sentence like 'Delivery service in Singapore needs 20 riders for evenings and weekends from January', optionally with the url of the company website. Runs in the background, progress in the kaltstart object.")
    async def start(body: dict) -> dict:
        text = str(body.get("text", "")).strip()
        if len(text) < 5:
            raise HTTPException(400, "Please write a sentence, e.g. 'Food delivery in Singapore needs 20 riders from March'")
        url = str(body.get("url", "")).strip()
        if url and not url.startswith("http"):
            url = "https://" + url
        from server.slices import suche_demo

        return await suche_demo.without_search_key(store, text, url) or await kickoff(store, text, url)

    @api.post("/feasibility", operation_id="feasibility", description="Check whether a need can be filled, given pay, pool, competition and budget.")
    async def check(body: dict) -> dict:
        need = store.get("needs", str(body.get("need_id", "")))
        if need is None:
            raise HTTPException(404, "need gibt es nicht")
        return await feasibility(store, need)

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change
