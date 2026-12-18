"""Talent memory: everyone we ever had in a case (rejected, interviewed, not hired), searchable, and reactivated for new needs.

- memory(store, role, region, q): talents (earlier campaigns, models.Talent) plus live candidates, with features
  (vehicle, licence, availability, district, languages, experience, last contact, outcome, reason).
- rediscover(store, need): matching people for a new need, also across roles (paramedic who did not fit -> rider,
  driver with licence -> delivery), respects reasons (no-show twice, do-not-contact -> never). New candidates with
  source "Talent memory (reactivated)", a personal German draft, scored by suche_brain. Cost about 0: own data.
Demo: demo/talents.json (20 invented people, initials, summer 2026), loaded with demo=true.
Nothing is sent: messages are drafts, a human decides.
"""

import json
from datetime import date
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server import demo_assets
from server.store import Store

NAME = "suche"
DEMO = demo_assets.TALENTS
SOURCE = "Talent memory (reactivated)"
MATCH_MIN = 50
MAX_REACTIVATE = 5
STALE_DAYS = 400
BLOCK_WORDS = ("do not contact", "aggressive", "rude", "kept vehicle", "theft", "fraud", "harass", "violent")
PRIVACY = ("Privacy: people from another company's case are only used with their consent (consent_other_employers), "
           "otherwise only within the same company.")
MONTHS_DE = ["Jänner", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"]
_seeded: set[int] = set()


# ---------- Memory ----------


def kind_of(role: str) -> str:
    r = role.lower()
    if any(w in r for w in ("rider", "kurier", "courier", "food", "lieferdienst", "liefer")):
        return "rider"
    if any(w in r for w in ("zustell", "delivery driver", "fahrer", "driver", "paket")):
        return "zustellung"
    if any(w in r for w in ("sanit", "rettung", "paramedic", "ambulan", "nfs")):
        return "rettung"
    if any(w in r for w in ("pv", "solar", "photovolt", "monteur", "installer", "elektr", "roof", "dach")):
        return "pv"
    return "other"


async def ensure_seed(store: Store) -> int:
    """Loads the 20 demo talents once (marked demo=true)."""
    if id(store) in _seeded or any(t.get("demo") for t in store.all("talents")):
        _seeded.add(id(store))
        return 0
    _seeded.add(id(store))
    data = json.loads(DEMO.read_text())
    for t in data["talents"]:
        await store.add("talents", {**t, "demo": True, "campaign": f"{t.get('campaign', '')} ({data['campaign_note']})"})
    await store.add("activities", dict(agent="suche", cost_eur=0, text=f"Talent memory: loaded {len(data['talents'])} people from earlier campaigns (summer 2026)"))
    return len(data["talents"])


VEHICLES = (("cargo bike", "lastenrad"), ("ebike", "e-bike", "pedelec"), ("scooter", "moped", "roller"), ("car", "auto", "licence", "führerschein", "van"), ("bike", "fahrrad", "rad"))


def _from_candidate(c: dict) -> dict:
    """A live candidate as a memory record; features read from role and why."""
    text = f"{c['role']} {c['why']}".lower()
    vehicle = next((v[0] for v in VEHICLES if any(w in text for w in v)), "")
    langs = [code for code, words in {"en": ("english", "englisch"), "bs": ("bosn",), "tr": ("türk", "turk"), "ar": ("arab",)}.items() if any(w in text for w in words)]
    stage = c["stage"]
    return dict(id=f"c:{c['id']}", key=f"c:{c['id']}", name=c["name"], role=c["role"], region=c["region"], district=c["region"], vehicle=vehicle,
                driving_license=any(w in text for w in ("licence", "license", "führerschein")), availability="evenings" if "evening" in text or "abend" in text else "",
                languages=["de", *langs], experience=c["why"][:160], last_contact=date.fromtimestamp(c["at"]).isoformat(), outcome=stage,
                reject_reason="", no_shows=0, interview_score=None, campaign=f"Live case ({c.get('need_id') or 'no need'})", candidate_id=c["id"],
                reactivated=[], demo=False, live=True)


def memory(store: Store, role: str = "", region: str = "", q: str = "") -> list[dict]:
    """All people in memory, newest first. role matches by kind (rider, zustellung, ...), q searches every text field."""
    talents = [{**t, "key": f"t:{t['id']}", "live": False} for t in store.all("talents")]
    linked = {t["candidate_id"] for t in talents if t.get("candidate_id")}
    live = [_from_candidate(c) for c in store.all("candidates") if c["id"] not in linked and not c["source"].startswith(SOURCE)]
    out = talents + live
    if role:
        k = kind_of(role)
        out = [t for t in out if kind_of(t["role"]) == k or role.lower() in t["role"].lower()]
    if region:
        out = [t for t in out if region.lower() in f"{t['region']} {t['district']}".lower()]
    if q:
        words = q.lower().split()
        out = [t for t in out if all(w in json.dumps(t, ensure_ascii=False).lower() for w in words)]
    return sorted(out, key=lambda t: t.get("last_contact", ""), reverse=True)


# ---------- Matching ----------


def blocked(t: dict) -> str:
    """Why this person must not be contacted again, or ''."""
    reason = (t.get("reject_reason") or "").lower()
    if t.get("no_shows", 0) >= 2 or "twice" in reason and ("miss" in reason or "no-show" in reason):
        return "no-show twice"
    if any(w in reason for w in BLOCK_WORDS):
        return f"earlier reason: {t['reject_reason']}"
    if t.get("interview_score") is not None and t["interview_score"] <= 3:
        return f"poor interview ({t['interview_score']}/10)"
    if t.get("outcome") == "hired":
        return "already hired"
    hard = [c for c in t.get("reason_codes") or [] if c in ("attitude", "no_work_permit")]
    if hard:
        return f"earlier outcome: {', '.join(hard)}"
    if (t.get("recontact_after") or "") > date.today().isoformat():
        return f"recontact only after {t['recontact_after']}"
    return ""


CROSS = {  # target kind -> {source kind: base fit}
    "rider": {"rider": 45, "zustellung": 35, "rettung": 30, "other": 25, "pv": 10},
    "zustellung": {"zustellung": 45, "rider": 30, "other": 20, "pv": 20, "rettung": 15},
    "rettung": {"rettung": 45},
    "pv": {"pv": 45, "other": 10, "zustellung": 10},
}


def fit(t: dict, need: dict) -> tuple[int, list[str]]:
    """Memory score 0-100 for this need and the reasons (English), before suche_brain scores the new candidate."""
    target, source = kind_of(need["role"]), kind_of(t["role"])
    base = CROSS.get(target, {target: 45}).get(source)
    if base is None:
        return 0, [f"{t['role']} does not lead to {need['role']}"]
    if need["region"].lower() not in f"{t['region']} {t['district']}".lower():
        return 0, [f"lives in {t['district'] or t['region']}, outside {need['region']}"]
    score, why = base, [f"was {t['role']} ({t.get('campaign') or 'earlier case'})" + ("" if source == target else f", crosses over to {need['role']}")]
    v, lic = (t.get("vehicle") or "").lower(), t.get("driving_license")
    if target == "rider":
        if any(x in v for x in ("bike", "scooter")):
            score, _ = score + 15, why.append(f"rides a {v}")
        elif v == "car":
            score += 5
    if target == "zustellung":
        if lic:
            score, _ = score + 15, why.append("has a driving licence")
        else:
            score -= 30
    if target == "pv" and lic:
        score += 5
    avail = (t.get("availability") or "").lower()
    if target == "rider" and any(w in avail for w in ("evening", "weekend")):
        score, _ = score + 10, why.append(f"available {avail}")
    if t.get("interview_score") is not None and t["interview_score"] >= 7:
        score, _ = score + 15, why.append(f"good interview ({t['interview_score']}/10)")
    elif t.get("outcome") == "interviewed":
        score += 5
    reason = (t.get("reject_reason") or "").lower()
    if reason:
        soft = any(w in reason for w in ("no open", "frozen", "budget", "too late", "season ended", "full-time only", "fewer hours", "night shift",
                                          "accepted another", "back in", "too far", "only wanted evenings", "more pay"))
        score += 5 if soft else 0
        why.append(f"last time: {t['reject_reason']}")
    better = [r for r in t.get("better_fit_roles") or [] if kind_of(r) == target]
    if better:
        score, _ = score + 20, why.append(f"interview noted a better fit for {better[0]}")
    if t.get("recontact_after") and t["recontact_after"] <= date.today().isoformat():
        score, _ = score + 10, why.append(f"recontact date {t['recontact_after']} reached ({t.get('outcome', '').replace('_', ' ')})")
    if t.get("no_shows", 0) == 1:
        score, _ = score - 15, why.append("one no-show before")
    try:
        days = (date.today() - date.fromisoformat(t.get("last_contact") or "2000-01-01")).days
    except ValueError:
        days = 999
    if days > STALE_DAYS:
        score -= 15
    if len(t.get("languages") or []) >= 2:
        score += 3
    return max(0, min(100, score)), why


def _own_company(store: Store, need: dict) -> str:
    try:
        from server.slices import suche_brain
        return (suche_brain.company_for(store, suche_brain.profile_for(store, need["role"])) or {}).get("name", "")
    except Exception:  # noqa: BLE001
        return ""


def _privacy(store: Store, t: dict, own: str) -> str:
    """GDPR: people from another company's case only with consent_other_employers."""
    if t.get("company") and own and t["company"] != own and not t.get("consent_other_employers"):
        return f"from another company's case ({t['company']}), no consent to share"
    return ""


def _employed(store: Store, t: dict) -> str:
    try:
        from server.slices import suche_outcomes
    except ImportError:
        return ""
    m = suche_outcomes.staff_match(store, dict(name=t["name"], region=t.get("district") or t.get("region", "")))
    if m and m["staff"]["status"] == "active" and m["confidence"] >= 0.6:
        return f"already works here ({m['staff']['name']}), internal transfer?"
    return ""


def matches(store: Store, need: dict) -> list[dict]:
    """People in memory for this need, best first, without the blocked ones and without those already reactivated for it."""
    done = {c["source_url"] for c in store.all("candidates") if c.get("need_id") == need["id"] and c["source"].startswith(SOURCE)}
    own = _own_company(store, need)
    out = []
    for t in memory(store):
        if t.get("candidate_id") and (c := store.get("candidates", t["candidate_id"])) and c.get("need_id") == need["id"]:
            continue  # already in this case
        if f"memory:{t['key']}" in done or need["id"] in (t.get("reactivated") or []):
            continue
        s, why = fit(t, need)
        stop = blocked(t) or _privacy(store, t, own) or _employed(store, t)
        if stop.startswith("recontact only after") and any(kind_of(r) == kind_of(need["role"]) for r in t.get("better_fit_roles") or []):
            stop = ""  # the wait was about the old role; for the better-fitting role we may ask now
        out.append({**t, "memory_score": 0 if stop else s, "why_fit": why, "blocked": stop})
    return sorted([m for m in out if not m["blocked"] and m["memory_score"] >= MATCH_MIN], key=lambda m: -m["memory_score"]) + \
        [m for m in out if m["blocked"] and kind_of(m["role"]) in CROSS.get(kind_of(need["role"]), {})]


def view(store: Store, region: str, role: str) -> dict:
    """For the Search Lead's briefing: memory size and hits for the current need (sync, no writes)."""
    need = next((n for n in store.all("needs") if n["region"].lower() == region.lower() and kind_of(n["role"]) == kind_of(role) and n["required"] > n["available"]), None)
    size = len(memory(store)) if store.all("talents") else len(json.loads(DEMO.read_text())["talents"])
    if need is None:
        return dict(size=size, hits=0, top=[], need_id=None, privacy=PRIVACY)
    found = [m for m in matches(store, need) if not m["blocked"]]
    talents = store.all("talents")
    hold = sum(t.get("outcome") in ("not_hired_need_filled", "on_hold") for t in talents)
    due = sum(bool(t.get("recontact_after")) and t["recontact_after"] <= date.today().isoformat() for t in talents)
    return dict(size=size, hits=len(found), need_id=need["id"], top=[f"{m['name']} ({m['role']}, {m['memory_score']})" for m in found[:3]],
                on_hold=hold, recontact_due=due, privacy=PRIVACY)


# ---------- Reactivation ----------


def facts(t: dict) -> str:
    """Known features as one English line, so the Reviewer's checklist can see them."""
    parts = [f"Lives in {t['district'] or t['region']}"]
    if t.get("vehicle"):
        parts.append(f"own {t['vehicle']}")
    if t.get("driving_license"):
        parts.append("driving licence B")
    if t.get("availability"):
        parts.append(f"available {t['availability']}")
    if t.get("languages"):
        parts.append("speaks " + ", ".join(t["languages"]))
    if t.get("experience"):
        parts.append(f"experience: {t['experience']}")
    parts.append(f"last contact {t.get('last_contact') or '?'}")
    return "; ".join(parts) + "."


COMPANIES = demo_assets.ROOT / "data" / "profiles" / "companies.json"
INDUSTRY_OF = {"rider": "food delivery", "zustellung": "parcel", "rettung": "ambulance", "pv": "solar"}


def _clean(name: str) -> str:
    return name.replace("(Demo)", "").strip()


async def company_name(store: Store, need: dict) -> str:
    """Company for the signature: companies (by profile industry), then the demo file, then a plan for the region. Never empty."""
    kind = INDUSTRY_OF.get(kind_of(need["role"]), "")
    try:
        from server.slices import suche_brain
        await suche_brain.seed(store)
        c = suche_brain.company_for(store, suche_brain.profile_for(store, need["role"]))
        if c and c.get("name") and (not kind or kind.split()[0] in c["industry"].lower()):
            return _clean(c["name"])
    except Exception:  # noqa: BLE001
        pass
    for c in store.all("companies") + (json.loads(COMPANIES.read_text()) if COMPANIES.exists() else []):
        if kind and kind.split()[0] in c.get("industry", "").lower() and c.get("name"):
            return _clean(c["name"])
    return f"{need['role']} {need['region']}"


def draft(t: dict, need: dict, company: str = "") -> str:
    """Personal German message that refers to the earlier contact. A draft, nothing is sent."""
    try:
        d = date.fromisoformat(t.get("last_contact") or "")
        when = f"im {MONTHS_DE[d.month - 1]} {d.year}"
    except ValueError:
        when = "vor einiger Zeit"
    old = t["role"].split("(")[0].strip()
    target, place = kind_of(need["role"]), t.get("district") or need["region"]
    out = t.get("outcome")
    reason = (t.get("reject_reason") or "").lower()
    if out == "interviewed":
        past = f"wir hatten {when} ein richtig gutes Gespräch wegen der Stelle als {old}. Damals konnten wir dir leider nichts anbieten."
    elif out == "withdrew" and "back in" in reason:
        past = f"wir hatten {when} Kontakt wegen der Stelle als {old}, und du hast erwähnt, dass du ab Herbst wieder in {need['region']} bist."
    elif out == "rejected":
        past = f"wir hatten {when} Kontakt wegen der Stelle als {old}. Damals hat es leider nicht zusammengepasst."
        if any(w in reason for w in ("night", "fewer hours", "full-time only", "evenings")):
            past += " Diesmal sind die Zeiten viel flexibler."
    else:
        past = f"wir waren {when} schon einmal wegen der Stelle als {old} in Kontakt."
    v = (t.get("vehicle") or "").lower()
    hook = {"ebike": "mit dem E-Bike unterwegs bist", "bike": "viel mit dem Rad fährst", "cargo bike": "Lastenrad fährst", "scooter": "Roller fährst"}.get(v, "")
    if target == "zustellung" and t.get("driving_license"):
        hook = f"einen Führerschein hast und dich in {place} auskennst"
    now = f"Jetzt suchen wir {need['role']} in {need['region']}" + (f", und weil du {hook}, haben wir sofort an dich gedacht." if hook else ", und wir haben sofort an dich gedacht.")
    shifts = " Die Schichten sind flexibel, vor allem abends und am Wochenende, gut neben Studium oder Job." if target == "rider" else ""
    return (f"Hallo {t['name']},\n\n{past} {now}{shifts}\n\nHättest du Lust auf ein kurzes Gespräch? Antworte einfach auf diese Nachricht."
            f"\n\nViele Grüße\nDein Recruiting-Team, {company or 'Recruiting'}")


async def rediscover(store: Store, need: dict, limit: int = MAX_REACTIVATE, mission: dict | None = None) -> dict:
    """Reactivates the best matches from memory as new candidates (stage found, draft message), scores them. Cost 0: own data."""
    await ensure_seed(store)
    found = matches(store, need)
    picks, skipped = [m for m in found if not m["blocked"]][:limit], [m for m in found if m["blocked"]]
    company = await company_name(store, need)
    new = []
    for m in picks:
        cand = await store.add("candidates", dict(
            name=m["name"], role=need["role"], region=m["district"] or m["region"], source=SOURCE, source_url=f"memory:{m['key']}",
            why=f"From talent memory (score {m['memory_score']}): " + "; ".join(m["why_fit"]) + ". " + facts(m) + "",
            need_id=need["id"], message=draft(m, need, company), stage="found"))
        new.append(cand)
        if m["key"].startswith("t:") and (t := store.get("talents", m["key"][2:])):
            await store.update("talents", t["id"], {"reactivated": [*t.get("reactivated", []), need["id"]]})
    scored = []
    if new:
        try:
            from server.slices import suche_brain
            scored = await suche_brain.score_batch(store, [("candidates", c) for c in new], mission)
        except Exception as e:  # noqa: BLE001
            print(f"[suche_talentmemory] score: {e!r}")
    fits = {a["target_id"]: a for a in scored}
    text = (f"Talent memory: reactivated {len(new)} people for {need['role']} {need['region']} from earlier campaigns"
            + (f" ({', '.join(c['name'] for c in new)})" if new else "") + f"; skipped {len(skipped)} (" + ", ".join(f"{m['name']}: {m['blocked']}" for m in skipped[:3]) + ")"
            + ". €0, own data; drafts only, nothing sent.")
    await store.add("activities", dict(agent="suche", text=text, cost_eur=0))
    return dict(reactivated=[dict(candidate_id=c["id"], name=c["name"], memory_score=m["memory_score"], why=m["why_fit"],
                                  fit=(fits.get(c["id"]) or {}).get("fit"), next_action=(fits.get(c["id"]) or {}).get("next_action"), message=c["message"])
                             for c, m in zip(new, picks)],
                skipped=[dict(name=m["name"], role=m["role"], reason=m["blocked"]) for m in skipped], cost_eur=0, text=text)


# ---------- API ----------


class RediscoverBody(BaseModel):
    need_id: str
    limit: int = MAX_REACTIVATE


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/memory")
    async def get_memory(role: str = "", region: str = "", q: str = "", need_id: str = "") -> dict:
        """Talent memory: earlier and current people with features. With need_id: matches for that need (score, reasons, blocked)."""
        await ensure_seed(store)
        people = memory(store, role, region, q)
        out = dict(size=len(memory(store)), count=len(people), people=people)
        if need_id:
            need = store.get("needs", need_id)
            if need is None:
                raise HTTPException(404, "need not found")
            out["matches"] = matches(store, need)
        return out

    @api.post("/memory/rediscover")
    async def post_rediscover(body: RediscoverBody) -> dict:
        need = store.get("needs", body.need_id)
        if need is None:
            raise HTTPException(404, "need not found")
        return await rediscover(store, need, min(body.limit, 10))

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        """Loads the demo memory once a need exists. Live candidates are read from candidates directly, no copy."""
        if kind == "needs":
            await ensure_seed(store)

    return on_change

