"""Suche, outcomes and own staff: the talent memory learns real endings, and nobody is invited who already works here.

1. Staff check: current and former employees (import CSV/JSON, demo, or a connected database table like riders) are matched
   against candidates by e-mail, phone, name (normalised, fuzzy) and, carefully, initials + district.
   Hit -> red flag already_employed ("internal transfer?") or former_employee (leaving reason, rehire_ok). Used by suche_brain.
2. Structured outcomes on talents: outcome hired|rejected|withdrew|no_show|not_hired_need_filled|on_hold, reason_codes,
   better_fit_roles, recontact_after, consent_other_employers (default false), company, notes. Sources: finished interviews
   (Grok extracts codes and better-fit roles, rules otherwise), candidate stage changes, a need that is filled (open candidates ->
   not_hired_need_filled with recontact at the next expected peak, friendly German note with a consent question as a draft),
   follow-up no-shows.
3. Consent: set_consent(store, candidate_id, text) parses "ja"/"nein" answers (mailroom calls it).

    from server.slices import suche_outcomes
    suche_outcomes.staff_match(store, {"name": ..., "email": ..., "phone": ..., "region": ...})
    await suche_outcomes.record(store, candidate, outcome="rejected", reason="...")
"""

import csv
import io
import json
import re
import unicodedata
from datetime import date, timedelta
from difflib import SequenceMatcher
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from server import demo_assets
from server.store import Store

DEMO_STAFF = demo_assets.STAFF_CSV  # Flinkbox riders
REASONS = {
    "no_vehicle": ["kein rad", "kein fahrrad", "no bike", "no vehicle", "kein auto", "bike broken", "rad kaputt", "ohne rad", "kein e-bike"],
    "availability_mismatch": ["keine zeit", "not available", "nur vormittags", "only mornings", "erst ab", "start date too late", "zu spät"],
    "shift_mismatch": ["nacht", "night shift", "12-hour", "fewer hours", "only evenings", "full-time only", "nur abends", "wochenende nicht", "fixed hours", "fixe zeiten"],
    "language": ["kein deutsch", "no german", "kaum deutsch", "language"],
    "no_work_permit": ["arbeitserlaubnis", "work permit", "visa", "aufenthaltstitel"],
    "attitude": ["rude", "aggressive", "unhöflich", "respektlos", "unreliable", "kept vehicle", "kept the"],
    "overqualified": ["overqualified", "überqualifiziert"],
    "location": ["too far", "zu weit", "weit weg", "moved away", "umgezogen"],
    "pay": ["more pay", "mehr geld", "lohn zu niedrig", "wage too low"],
}
HARD = {"attitude", "no_work_permit"}
SOFT_RECONTACT_DAYS = {"availability_mismatch": 60, "shift_mismatch": 90, "location": 120, "pay": 90, "no_vehicle": 60, "language": 180, "overqualified": 180}


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


async def _say(store: Store, text: str, cost: float = 0) -> None:
    brain = _mod("suche_brain")
    if brain is not None and cost > 0:
        try:
            await brain.book(store, "", cost, text)
            return
        except Exception as e:  # noqa: BLE001
            print(f"[suche_outcomes] book: {e!r}")
    await store.add("activities", dict(agent="suche", text=text, cost_eur=round(cost, 4)))


# ---------- Staff ----------


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9@. ]+", " ", t).strip()


def phone_key(p: str) -> str:
    d = re.sub(r"\D", "", p or "")
    return d[-9:] if len(d) >= 7 else ""


def initials(name: str) -> str:
    return "".join(w[0] for w in norm(name).replace(".", " ").split() if w)


def _is_initials(name: str) -> bool:
    return bool(re.fullmatch(r"([A-ZÄÖÜŠČĆa-z]\.\s?){2,3}", (name or "").strip()))


def _contact(c: dict) -> tuple[str, str]:
    url = (c.get("source_url") or "").lower()
    email = url.removeprefix("mailto:") if url.startswith("mailto:") else ""
    phone = url.removeprefix("tel:") if url.startswith("tel:") else ""
    for m in re.findall(r"[\w.+-]+@[\w-]+\.[\w.]+", f"{c.get('why', '')} {c.get('message', '')}"):
        email = email or m.lower()
    return email, phone


def staff_match(store: Store, person: dict) -> dict | None:
    """Best match of a person (name, email, phone, region) in staff: {staff, how, confidence}. None if nothing plausible."""
    email = (person.get("email") or "").lower()
    phone = phone_key(person.get("phone", ""))
    name, region = norm(person.get("name", "")), norm(person.get("region", ""))
    best = None
    for s in store.all("staff"):
        how, conf = "", 0.0
        if email and email == s["email"].lower():
            how, conf = "same e-mail", 1.0
        elif phone and phone == phone_key(s["phone"]):
            how, conf = "same phone number", 0.95
        elif name and not _is_initials(person.get("name", "")) and len(name.split()) >= 2 and len(norm(s["name"]).split()) >= 2:
            a, b = sorted(name.split()), sorted(norm(s["name"]).split())
            r = SequenceMatcher(None, " ".join(a), " ".join(b)).ratio()
            if r >= 0.92:
                how, conf = ("same name" if r == 1 else f"very similar name ({r:.0%})"), 0.8 if r == 1 else 0.65
        elif _is_initials(person.get("name", "")) and initials(person["name"]) == initials(s["name"]) and region and norm(s["region"]) and \
                (region in norm(s["region"]) or norm(s["region"]) in region):
            how, conf = "same initials and district (possible, check)", 0.4
        if how and (best is None or conf > best["confidence"]):
            best = dict(staff=s, how=how, confidence=conf)
    return best


def staff_flags(store: Store, candidate: dict) -> list[dict]:
    """Red flags for suche_brain: already_employed / former_employee."""
    if not store.all("staff"):
        return []
    email, phone = _contact(candidate)
    m = staff_match(store, dict(name=candidate.get("name", ""), email=email, phone=phone, region=candidate.get("region", "")))
    if m is None:
        return []
    s, sure = m["staff"], m["confidence"] >= 0.6
    if s["status"] == "active":
        return [dict(flag="already_employed", hard=sure,
                     reason=f"{'Works' if sure else 'May already work'} here: {s['name']}, {s['role'] or 'staff'} in {s['region']} ({m['how']}). "
                            "Do not invite; internal transfer?")]
    rehire = "" if s["rehire_ok"] is None else (" Rehire ok." if s["rehire_ok"] else " Not to be rehired.")
    return [dict(flag="former_employee", hard=bool(sure and s["rehire_ok"] is False),
                 reason=f"Former employee {s['name']} ({m['how']}), left {s['left_at'] or '?'}: {s['left_reason'] or 'reason unknown'}.{rehire}")]


def _bool(v) -> bool | None:
    t = str(v or "").strip().lower()
    return True if t in ("yes", "ja", "true", "1", "y") else False if t in ("no", "nein", "false", "0", "n") else None


def new_staff(store: Store, rows: list[dict], source: str) -> list[dict]:
    """The people in these rows who are not in the staff list yet."""
    out = []
    known = {(norm(s["name"]), s["email"].lower()) for s in store.all("staff")}
    for r in rows:
        r = {str(k).strip().lower(): (v or "").strip() if isinstance(v, str) else v for k, v in r.items() if k}
        name = r.get("name") or " ".join(x for x in (r.get("first_name"), r.get("last_name")) if x)
        if not name or (norm(name), (r.get("email") or "").lower()) in known:
            continue
        status = "left" if str(r.get("status", "")).lower() in ("left", "inactive", "ausgetreten", "former") or r.get("left_at") else "active"
        out.append(dict(name=name, email=r.get("email") or "", phone=r.get("phone") or "", region=r.get("region") or r.get("city") or "",
                        role=r.get("role") or "", status=status, left_at=str(r.get("left_at") or ""), left_reason=r.get("left_reason") or "",
                        rehire_ok=_bool(r.get("rehire_ok")), company=r.get("company") or "", source=source))
    return out


async def import_staff(store: Store, rows: list[dict], source: str) -> dict:
    added = 0
    for person in new_staff(store, rows, source):
        await store.add("staff", person)
        added += 1
    active = sum(s["status"] == "active" for s in store.all("staff"))
    await _say(store, f"Staff list: imported {added} people from {source} ({active} active, {len(store.all('staff')) - active} former) to check candidates against")
    return dict(added=added, total=len(store.all("staff")))


async def staff_from_connections(store: Store) -> dict:
    """Reads a staff-like table (riders, employees, staff, drivers) from connected read-only databases."""
    connect = _mod("suche_connect")
    if connect is None:
        return dict(added=0)
    added = 0
    for c in store.all("connections"):
        if c["kind"] != "database" or c["status"] != "ok":
            continue
        db = connect.Database(connect._full_url(store, c))
        try:
            for t in db.schema():
                if any(w in t.lower() for w in ("rider", "employee", "staff", "driver", "mitarbeit", "personal")):
                    rows = db.query(f'select * from "{t}"', 500)
                    added += (await import_staff(store, rows, f"db:{c['name']}.{t}"))["added"]
        finally:
            db.close()
    return dict(added=added)


# ---------- Outcomes ----------


def _company_name(store: Store, role: str) -> str:
    brain = _mod("suche_brain")
    try:
        c = brain.company_for(store, brain.profile_for(store, role)) if brain else None
    except Exception:  # noqa: BLE001
        c = None
    return (c or {}).get("name", "")


async def talent_for(store: Store, c: dict) -> dict:
    """The talents record of a candidate, created from the candidate if missing."""
    t = next((t for t in store.all("talents") if t.get("candidate_id") == c["id"]), None)
    if t is None and c.get("source_url", "").startswith("memory:t:"):
        t = store.get("talents", c["source_url"].removeprefix("memory:t:"))
    if t is not None:
        return t
    tm = _mod("suche_talentmemory")
    base = tm._from_candidate(c) if tm else dict(name=c["name"], role=c["role"], region=c["region"])
    body = {k: v for k, v in base.items() if k not in ("id", "key", "live")}
    need = store.get("needs", c.get("need_id") or "") or {}
    body |= dict(company=_company_name(store, need.get("role") or c["role"]), campaign=f"{need.get('role', c['role'])} {need.get('region', c['region'])}".strip(),
                 candidate_id=c["id"], demo=False)
    return await store.add("talents", body)


def rule_codes(text: str) -> list[str]:
    t = (text or "").lower()
    return [code for code, words in REASONS.items() if any(w in t for w in words)]


def rule_better_fit(text: str, role: str) -> list[str]:
    t, r = (text or "").lower(), role.lower()
    out = []
    no_bike = any(w in t for w in REASONS["no_vehicle"])
    if (no_bike or "rider" not in r) and any(w in t for w in ("führerschein", "driving licence", "driving license", "licence b", "führerschein b")) and "zustell" not in r:
        out.append("Zusteller")
    if any(w in t for w in ("sanitäter", "paramedic", "erste hilfe", "first aid", "zivildienst")) and "sanit" not in r:
        out.append("Sanitäter")
    if any(w in t for w in ("elektri", "electrician", "dachdeck", "roofer")) and "monteur" not in r:
        out.append("PV-Monteur")
    if any(w in t for w in ("rad", "bike", "e-bike")) and not no_bike and "rider" not in r and "zustell" in r:
        out.append("Food-Rider")
    return out


EXTRACT = (
    "You read the result of a job interview for a field-service role and extract structured outcomes. Answer only JSON: "
    "{\"reason_codes\": [subset of availability_mismatch, no_vehicle, language, no_work_permit, attitude, overqualified, location, "
    "shift_mismatch, pay], \"better_fit_roles\": [other roles in German this person fits better, e.g. Zusteller if they have no bike but a "
    "driving licence B; empty if none], \"note\": one English sentence}. Only use facts from the interview."
)


async def analyse_interview(store: Store, interview: dict, c: dict) -> dict:
    text = " ".join([interview.get("summary", "")] + [f"{a['question']}: {a['evidence']}" for a in interview.get("answers", [])])
    data, cost = None, 0.0
    brain = _mod("suche_brain")
    if brain is not None and text.strip():
        data, cost = await brain.grok_json(store, EXTRACT, json.dumps(dict(role=c["role"], score=interview.get("score"), interview=text[:4000]), ensure_ascii=False))
    codes = [x for x in (data or {}).get("reason_codes", []) if x in REASONS] if data else rule_codes(text)
    better = [str(x)[:40] for x in (data or {}).get("better_fit_roles", [])][:3] if data else rule_better_fit(text, c["role"])
    t = await talent_for(store, c)
    low = text.lower()
    facts = {}
    if any(w in low for w in ("führerschein", "driving licence", "driving license")):
        facts["driving_license"] = True
    if any(w in low for w in REASONS["no_vehicle"]):
        facts["vehicle"] = ""
    t = await store.update("talents", t["id"], dict(**facts, reason_codes=sorted(set(t.get("reason_codes", [])) | set(codes)), better_fit_roles=better or t.get("better_fit_roles", []),
                                                    interview_score=interview.get("score"), outcome="interviewed" if t["outcome"] in ("found", "invited") else t["outcome"],
                                                    notes=((data or {}).get("note") or interview.get("summary", ""))[:300]))
    await _say(store, f"Talent memory: interview of {c['name']} read ({'Grok' if data else 'rules'}): "
                      f"{', '.join(codes) or 'no issues'}" + (f"; better fit: {', '.join(better)}" if better else ""), cost)
    return t


def _recontact(codes: list[str], days: int | None = None) -> str:
    if any(c in HARD for c in codes):
        return ""
    d = days or max([SOFT_RECONTACT_DAYS.get(c, 90) for c in codes] or [90])
    return str(date.today() + timedelta(days=d))


async def record(store: Store, c: dict, outcome: str, reason: str = "", recontact_after: str | None = None) -> dict:
    """Set the outcome of a candidate in talent memory. reason: free text, mapped to reason codes."""
    t = await talent_for(store, c)
    codes = sorted(set(t.get("reason_codes", [])) | set(rule_codes(reason)))
    if outcome == "no_show":
        changes = dict(outcome="no_show", no_shows=t.get("no_shows", 0) + 1)
    else:
        changes = dict(outcome=outcome)
    if outcome in ("rejected", "withdrew", "no_show", "not_hired_need_filled", "on_hold"):
        changes["recontact_after"] = recontact_after if recontact_after is not None else ("" if outcome == "no_show" and t.get("no_shows", 0) >= 1 else _recontact(codes))
    changes |= dict(reason_codes=codes, reject_reason=reason[:200] or t.get("reject_reason", ""), last_contact=str(date.today()))
    return await store.update("talents", t["id"], changes)


def next_peak(store: Store, need: dict) -> tuple[str, str]:
    """Date to recontact when a need is filled: next expected peak (capacity plan, then research drivers), else +3 months."""
    soon = str(date.today() + timedelta(days=21))
    cp = next((p for p in reversed(store.all("capacity_plans")) if p.get("need_id") == need["id"]), None)
    for w in (cp or {}).get("weeks", []):
        if w["week"] >= soon and w.get("peak_people") and w.get("kind") == "seasonal":
            return w["week"], f"next seasonal peak ({', '.join(w.get('drivers', [])[:2])})"
    drivers = [d for d in store.all("drivers") if d["region"].lower() == need["region"].lower() and d["status"] in ("confirmed", "plausible")
               and d.get("effect_pct", 0) > 0 and d.get("period_from", "") >= soon]
    if drivers:
        d = min(drivers, key=lambda d: d["period_from"])
        return d["period_from"], f"next peak: {d['name']}"
    return str(date.today() + timedelta(days=90)), "in three months"


def _first(name: str) -> str:
    return name.split()[0] if name and not _is_initials(name) else ""


CONSENT_Q = "Dürfen wir dich auch für passende Jobs bei anderen Firmen kontaktieren? Antworte einfach mit Ja oder Nein."


async def need_filled(store: Store, need: dict) -> dict:
    """All open, suitable candidates of a filled need -> not_hired_need_filled, recontact at the next peak, German draft with consent question."""
    when, why = next_peak(store, need)
    verdict = {a["target_id"]: a["next_action"] for a in store.all("assessments") if a["target_kind"] == "candidates"}
    company = _company_name(store, need["role"]) or "unser Team"
    mail = _mod("suche_email")
    done = []
    for c in store.all("candidates"):
        if c.get("need_id") != need["id"] or c["stage"] not in ("found", "invited", "interviewed") or verdict.get(c["id"]) == "verwerfen":
            continue
        await record(store, c, "not_hired_need_filled", "need filled before we got to you", recontact_after=when)
        d = date.fromisoformat(when)
        body = (f"Hallo {_first(c['name'])},\n\n".replace("Hallo ,", "Hallo,") +
                f"danke für dein Interesse an der Stelle als {need['role']} in {need['region']}. Wir haben inzwischen alle Plätze besetzt, "
                f"deshalb können wir dir gerade nichts anbieten. Wir melden uns aber gern wieder, voraussichtlich ab {d.day}.{d.month}.{d.year}, "
                f"wenn wir wieder mehr Leute brauchen.\n\n{CONSENT_Q}\n\nLiebe Grüße\n{company}")
        email, _ = _contact(c)
        if mail is not None:
            await mail.email_outbox_add(store, email or c["name"], f"Deine Bewerbung als {need['role']}", body, related=f"candidates:{c['id']}",
                                        campaign=f"need filled {need['id']}", created_by="talentmemory", reason="Need filled: friendly no with a future")
        done.append(c["name"])
    await _say(store, f"Talent memory: {need['role']} {need['region']} is filled; {len(done)} open candidates on hold until {when} ({why}), "
                      "German notes with a consent question as drafts")
    return dict(on_hold=done, recontact_after=when, why=why)


YES = re.compile(r"\b(ja|yes|gerne|gern|klar|sure|ok|okay|passt)\b")
NO = re.compile(r"\b(nein|no|lieber nicht|bitte nicht|nicht)\b")


async def set_consent(store: Store, candidate_id: str, text: str) -> bool | None:
    """Parses an answer to the consent question. Returns True/False if understood, None otherwise."""
    c = store.get("candidates", candidate_id)
    if c is None:
        return None
    t = (text or "").lower()
    value = False if NO.search(t) and not re.search(r"\bnicht nur\b", t) else True if YES.search(t) else None
    if value is None:
        return None
    talent = await talent_for(store, c)
    await store.update("talents", talent["id"], dict(consent_other_employers=value))
    await _say(store, f"Talent memory: {c['name']} {'agreed' if value else 'did not agree'} to be contacted for jobs at other companies")
    return value


# ---------- API, listener ----------


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.post("/staff/import", operation_id="import_staff",
              description="Import current and former employees (CSV text or JSON list: name, email, phone, region, role, status, left_at, left_reason, rehire_ok) to check candidates against.")
    async def staff_import(request: Request) -> dict:
        if "json" in request.headers.get("content-type", ""):
            rows = await request.json()
        else:
            rows = list(csv.DictReader(io.StringIO((await request.body()).decode("utf-8", "ignore"))))
        if not isinstance(rows, list):
            raise HTTPException(400, "expected a list or CSV")
        return await import_staff(store, rows, "import")

    @api.post("/staff/import-url", operation_id="import_staff_url",
              description="Load a staff list (CSV) from a URL, import it and check every candidate against it: {url} -> added, total, matches.")
    async def staff_import_url(body: dict) -> dict:
        import httpx

        url = str(body.get("url", "")).strip()
        if not url.startswith(("http://", "https://")):
            raise HTTPException(400, "Give the address of a CSV file (http or https).")
        try:
            async with httpx.AsyncClient(timeout=20, follow_redirects=True) as http:
                r = await http.get(url)
                r.raise_for_status()
        except Exception as e:  # noqa: BLE001
            raise HTTPException(400, f"Could not load the staff list: {type(e).__name__}") from None
        rows = list(csv.DictReader(io.StringIO(r.text.lstrip("\ufeff"))))
        if not rows or "name" not in {k.strip().lower() for k in rows[0] if k}:
            raise HTTPException(400, "No staff rows found (the CSV needs a name column).")
        res = await import_staff(store, rows, f"staff list ({url.rsplit('/', 1)[-1]})")
        cands = store.all("candidates")
        matches = [dict(candidate=c.get("name", ""), flag=f["flag"], reason=f["reason"]) for c in cands for f in staff_flags(store, c)]
        await _say(store, f"Staff check: {len(cands)} candidates checked against {res['total']} staff, {len(matches)} already known")
        return {**res, "checked": len(cands), "matches": matches}

    @api.post("/staff/demo", operation_id="import_demo_staff", description="Demo staff list (Flinkbox riders) plus staff tables from connected databases.")
    async def staff_demo() -> dict:
        r = await import_staff(store, list(csv.DictReader(DEMO_STAFF.open())), "demo staff list")
        return {**r, "from_databases": (await staff_from_connections(store))["added"]}

    @api.get("/staff/check", operation_id="check_staff", description="Is this person already or formerly employed? name, email, phone, region.")
    async def staff_check(name: str = "", email: str = "", phone: str = "", region: str = "") -> dict:
        m = staff_match(store, dict(name=name, email=email, phone=phone, region=region))
        return {"match": None} if m is None else {"match": {k: m["staff"].get(k) for k in ("name", "status", "region", "role", "left_at", "left_reason", "rehire_ok")}, "how": m["how"], "confidence": m["confidence"]}

    @api.post("/outcomes/consent", operation_id="talent_consent", description="Answer to 'may we contact you for jobs at other companies?' {candidate_id, text}.")
    async def consent(body: dict) -> dict:
        return {"consent": await set_consent(store, str(body.get("candidate_id", "")), str(body.get("text", "")))}

    @api.post("/outcomes/need-filled", operation_id="need_filled", description="Put all open candidates of a filled need on hold with a recontact date and a friendly draft.")
    async def filled(body: dict) -> dict:
        need = store.get("needs", str(body.get("need_id", "")))
        if need is None:
            raise HTTPException(404, "need not found")
        return await need_filled(store, need)

    return api


_seen: dict[str, str] = {}


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        key = f"{kind}:{item.get('id')}"
        if kind == "interviews" and item.get("status") == "done" and _seen.get(key) != "done":
            _seen[key] = "done"
            if c := store.get("candidates", item["candidate_id"]):
                await analyse_interview(store, item, c)
        elif kind == "candidates" and item.get("stage") in ("hired", "rejected") and _seen.get(key) != item["stage"]:
            _seen[key] = item["stage"]
            interview = next((i for i in reversed(store.all("interviews")) if i["candidate_id"] == item["id"]), None)
            decision = next((d for d in reversed(store.all("decisions")) if d.get("candidate_id") == item["id"] and d.get("chosen") is not None), None)
            reason = ""
            if decision:
                o = decision["options"][decision["chosen"]] if decision["chosen"] < len(decision["options"]) else {}
                reason = f"{o.get('label', '')}: {o.get('detail', '')}"
            reason = reason or (interview or {}).get("summary", "") or item.get("why", "")[:200]
            withdrew = any(w in reason.lower() for w in ("withdrew", "zurück", "another offer", "andere stelle"))
            await record(store, item, "hired" if item["stage"] == "hired" else "withdrew" if withdrew else "rejected", reason)
        elif kind == "needs" and item.get("required", 0) > 0 and item.get("available", 0) >= item["required"] and _seen.get(key) != "filled":
            _seen[key] = "filled"
            await need_filled(store, item)
        elif kind == "followups" and item.get("rule") == "noshow" and _seen.get(key) != "noshow":
            _seen[key] = "noshow"
            if item.get("target_kind") == "candidates" and (c := store.get("candidates", item["target_id"])):
                await record(store, c, "no_show", item.get("why", "no-show"))

    return on_change
