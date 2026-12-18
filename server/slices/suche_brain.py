"""Memory and quality check of the search, for everything that comes in.

- profiles (playbooks) per industry and role, new ones by Grok from one sentence
- what is known about the company (companies)
- scores for candidates, competitors and signals as assessments (trust, fit, quality, red flags, relevance)
- learning from management's decisions as lessons, trust per source
- raw copy of every outside answer (SQLite table raw)

Works for any industry: everything hangs on the profile. Without XAI_API_KEY, by rules.
"""

import asyncio
import hashlib
import json
import re
import time
from pathlib import Path
from urllib.parse import urlparse

import httpx
from fastapi import APIRouter, HTTPException

from server.slices.suche_inbound import TIMEOUT, XAI_URL, _env, ensure_budget, spend
from server.store import Store

NAME = "suche"
DATA = Path(__file__).resolve().parents[2] / "data" / "profiles"
from server.models import KINDS as _KINDS

SCORED = tuple(k for k in ("candidates", "competitors", "signals", "pools") if k in _KINDS)  # pools, sobald das Modell da ist
REGIONS = ["Singapore", "Vienna", "Linz", "Sydney", "London", "Dubai", "Munich", "Berlin", "Amsterdam", "Zurich", "Salzburg", "Innsbruck", "Klagenfurt", "St. Pölten", "Bregenz", "Eisenstadt", "Weiz", "Leibnitz", "Gleisdorf", "Waldviertel", "Zwettl"]

# ---------- Rohdaten ----------


def _raw_table(store: Store) -> None:
    store.db.execute("create table if not exists raw (hash text primary key, at real, kind text, url text, text text)")


def save_raw(store: Store, kind: str, url: str, text: str) -> bool:
    """Speichert eine externe Antwort gekürzt. False, wenn es sie schon gibt (gleicher Hash)."""
    _raw_table(store)
    h = hashlib.sha1(f"{url}\n{text}".encode()).hexdigest()
    cur = store.db.execute("insert or ignore into raw values (?, ?, ?, ?, ?)", (h, time.time(), kind, url, text[:20000]))
    store.db.commit()
    return cur.rowcount > 0


def raw_stats(store: Store) -> dict:
    _raw_table(store)
    rows = store.db.execute("select kind, count(*), sum(length(text)), max(at) from raw group by kind").fetchall()
    by = {k: {"count": n, "bytes": b or 0, "last": at} for k, n, b, at in rows}
    return {"count": sum(v["count"] for v in by.values()), "bytes": sum(v["bytes"] for v in by.values()), "by_kind": by}


# ---------- Grok ----------


async def grok_json(store: Store, system: str, user: str, label: str = "") -> tuple[dict | None, float]:
    """Ein Grok-Call im JSON-Mode über suche_llm (XAI-Key oder Grok-Build-CLI). (None, 0) ohne Grok oder bei Fehler."""
    from server.slices import suche_llm

    data = await suche_llm.complete([{"role": "system", "content": system}, {"role": "user", "content": user}], json_mode=True,
                                    store=store, label=label or system.strip().split("\n")[0][:60])
    if not data:
        return None, 0.0
    content = data["choices"][0]["message"].get("content") or ""
    save_raw(store, "grok", "grok:" + data.get("via", ""), content)
    return suche_llm.extract_json(content), suche_llm.cost_of(data)


async def book(store: Store, region: str, eur: float, text: str) -> None:
    """Kosten aufs Dauerbudget buchen, sonst nur activity."""
    if eur > 0:
        if not region or await ensure_budget(store, region) is None:  # Region ohne Dauerbudget: aufs erste vorhandene buchen
            region = next((b["region"] for b in store.all("budgets")), "Singapore")
        await spend(store, region, eur, text)
    else:
        await store.add("activities", dict(agent="suche", text=text, cost_eur=0))


# ---------- Profile und Firmen ----------


async def seed(store: Store) -> None:
    keys = {p["key"]: p for p in store.all("profiles")}
    for p in json.loads((DATA / "profiles.json").read_text()):
        old = keys.get(p["key"])
        if old is None:
            await store.add("profiles", p)
        elif any(old.get(k) != v for k, v in p.items()):  # Seed-Profile folgen der Datei (z. B. Übersetzung)
            await store.update("profiles", old["id"], p)
    names = {c["name"]: c for c in store.all("companies")}
    for c in json.loads((DATA / "companies.json").read_text()):
        old = names.get(c["name"])
        if old is None:
            await store.add("companies", c)
        elif any(old.get(k) != v for k, v in c.items()):
            await store.update("companies", old["id"], c)


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-zäöüß]+", text.lower()))


def _match(profile: dict, text: str) -> int:
    t, words = text.lower(), _words(text)
    hits = sum(1 for k in profile["keywords"] if (any(w.startswith(k) for w in words) if " " not in k else k in t))
    return hits + (3 if profile["role"].lower() in t else 0) + (1 if profile["industry"].lower() in t else 0)


def profile_for(store: Store, text: str) -> dict | None:
    """Das passendste vorhandene Profil zu einem Text (Rolle, Plan, Kandidat). None, wenn nichts passt."""
    best = max(store.all("profiles"), key=lambda p: _match(p, text), default=None)
    return best if best and _match(best, text) > 0 else None


def company_for(store: Store, profile: dict | None) -> dict | None:
    companies = store.all("companies")
    if profile:
        for c in companies:
            if c["industry"].lower() == profile["industry"].lower():
                return c
    return companies[0] if companies else None


ALIASES = {"wien": "Vienna", "lower austria": "Waldviertel"}


def region_in(text: str) -> str:
    t = text.lower()
    return next((r for r in REGIONS if r.lower() in t), "") or next((v for k, v in ALIASES.items() if k in t), "")


PROFILE_SYSTEM = (
    "Du baust Recruiting-Playbooks für Außendienst und Schichtarbeit in der genannten Stadt. Antworte nur mit JSON mit genau diesen Feldern: "
    "key (kurz, kebab-case, Rolle), industry, role, requirements (3-5), nice_to_have (2-4), catchment_mode (bike|transit|car), "
    "catchment_min (Minuten Anfahrt), source_types (5-7 konkrete Quellen am Ort, wo man solche Leute öffentlich findet), "
    "signal_queries (3-5 Suchbegriffe für Nachfrage- und Jobmarkt-Signale, mit {region} als Platzhalter), red_flags (3-5), "
    "keywords (8-12 Kleinbuchstaben-Wörter, auch Synonyme), weights (trust, fit, quality, relevance als Zahlen 0.5-1.5). Alles deutsch.")


async def ensure_profile(store: Store, text: str, mission: dict | None = None) -> dict:
    """Profil zu einem Satz wie 'Rettung Wien sucht 15 Sanitäter': vorhandenes wiederverwenden, sonst per Grok anlegen."""
    await seed(store)
    found = profile_for(store, text)
    if found and _match(found, text) >= 2:
        return found
    data, cost = await grok_json(store, PROFILE_SYSTEM, text + (f"\nAuftrag: {mission.get('instructions', '')}" if mission else ""))
    region = region_in(text)
    if data:
        try:
            data["key"] = re.sub(r"[^a-z0-9-]+", "-", str(data.get("key") or data.get("role", "rolle")).lower()).strip("-")
            if existing := next((p for p in store.all("profiles") if p["key"] == data["key"]), None):
                return existing
            profile = await store.add("profiles", data)
            await book(store, region, cost, f"New profile {profile['role']} ({profile['industry']}) created from \"{text[:60]}\"")
            return profile
        except Exception as e:  # noqa: BLE001
            print(f"[suche_brain] profil: {e}")
    if not found and (guess := _plain_profile(text)):
        if existing := next((p for p in store.all("profiles") if p["key"] == guess["key"]), None):
            return existing
        profile = await store.add("profiles", guess)
        await book(store, region, cost, f"Simple profile {profile['role']} created from \"{text[:60]}\" (no match, no Grok)")
        return profile
    fallback = found or store.all("profiles")[0]
    await book(store, region, cost, f"Profile {fallback['role']} used for \"{text[:60]}\" ({'closest match' if found else 'no match, default'})")
    return fallback


def _plain_profile(text: str) -> dict | None:
    """Ohne Grok und ohne passendes Profil: die Rolle aus '8 cleaners' oder '15 Reinigungskräfte' lesen, statt ein fremdes Profil (PV-Monteur) zu nehmen."""
    m = re.search(r"\b\d{1,4}\s*(?:x|×)?\s*([A-Za-zÄÖÜäöüß][\w-]{2,})", text)
    if not m:
        return None
    word = m[1]
    role = (word[:-1] if word.endswith("s") and not word.endswith("ss") and word.isascii() else word)
    role = role[0].upper() + role[1:]
    plain = role.lower().translate(str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"}))
    key = re.sub(r"[^a-z0-9-]+", "-", plain).strip("-")
    return dict(key=key, industry=role, role=role, requirements=["Work permit", "Reliable", "Available for the shifts"],
                nice_to_have=["English or the local language", "Experience in the job"], catchment_mode="transit", catchment_min=40,
                source_types=["Job boards", "Telegram groups", "Facebook groups", "Student job boards"],
                signal_queries=[f"{role} Jobs {{region}}", f"{role} gesucht {{region}}"], red_flags=["No work permit", "Not available for the shifts"],
                keywords=[role.lower(), word.lower()], weights=dict(trust=1.0, fit=1.0, quality=1.0, relevance=1.0), job_terms=[role])


def context_for_prompt(store: Store, text: str) -> str:
    """Kurzer Kontext (Profil, Firma, gelernte Regeln) für Prompts anderer Agents, z. B. in suche.py."""
    p = profile_for(store, text)
    c = company_for(store, p)
    lessons = [lesson["rule"] for lesson in store.all("lessons") if not p or lesson["profile_key"] in ("", p["key"])][-8:]
    parts = []
    if p:
        parts.append(f"Profil {p['role']}: muss {', '.join(p['requirements'])}; gut wäre {', '.join(p['nice_to_have'])}; "
                     f"Warnzeichen {', '.join(p['red_flags'])}; Anfahrt {p['catchment_min']} Min ({p['catchment_mode']}); Quellen {', '.join(p['source_types'])}.")
    if c:
        parts.append(f"Firma {c['name']}: Orte {', '.join(c['locations'])}; Lohn {c['wage_range']}; muss {', '.join(c['must_haves'])}; "
                     f"nie {', '.join(c['no_gos'])}; {c['culture']}"
                     + (f" Angebot: {c.get('offer')}." if c.get("offer") else "") + (f" Ton: {c.get('tone')}." if c.get("tone") else "")
                     + (f" Benefits: {', '.join(c.get('benefits') or [])}." if c.get("benefits") else ""))
    if lessons:
        parts.append("Gelernt: " + " | ".join(lessons))
    return "\n".join(parts)


# ---------- Quellen: Domain-Typ als Start-Prior, gelernt aus echten Ergebnissen ----------

DOMAIN_TYPES = [  # (Typ, Prior 0..1, Domains)
    ("Authority or register", 0.9, ["gv.at", "statistik.at", "ams.at", "wko.at", "firmenbuch.at", "firmenabc.at", "herold.at", "openstreetmap.org"]),
    ("Association or provider", 0.8, ["roteskreuz.at", "samariterbund.net", "johanniter.at", "malteser.at", "pvaustria.at", "oem-ag.at", "klimafonds.gv.at"]),
    ("Media", 0.75, ["orf.at", "kleinezeitung.at", "derstandard.at", "diepresse.com", "kurier.at", "meinbezirk.at"]),
    ("Professional network", 0.65, ["linkedin.com", "xing.com"]),
    ("Job board", 0.6, ["karriere.at", "stepstone.at", "indeed.com", "jobs.at", "monster.at", "willhaben.at", "jobstreet.com", "fastjobs.sg", "mycareersfuture.gov.sg", "hokify.at", "jobwohnen.at"]),
    ("Forum or social", 0.3, ["facebook.com", "instagram.com", "reddit.com", "tiktok.com", "x.com", "twitter.com", "gutefrage.net"]),
]
SPAM = ("bit.ly", "tinyurl", "grabify", "free-jobs", "casino", "crypto")
PLACEHOLDER = ("example.com", "example.org", "localhost")
K = 4  # Stärke des Start-Priors in der Bayes-Glättung


def _source_of(item: dict) -> str:
    url = item.get("source_url") or item.get("url") or ""
    host = urlparse(url).hostname or ""
    return host.removeprefix("www.") or str(item.get("source", "")).strip().lower() or "unknown"


def domain_type(source: str) -> tuple[str, float]:
    if any(s in source for s in SPAM):
        return "Spam", 0.05
    if any(p in source for p in PLACEHOLDER):
        return "Placeholder", 0.3
    for name, prior, domains in DOMAIN_TYPES:
        if any(source == d or source.endswith("." + d) or source.endswith(d) for d in domains):
            return name, prior
    return ("Company website", 0.8) if "." in source else ("no link", 0.3)


def source_table(store: Store) -> dict[str, dict]:
    """Pro Quelle: Typ, Start-Prior, Ergebnisse und gelernter Prior (Bayes: (p0*K + gut) / (K + gut + schlecht))."""
    table: dict[str, dict] = {}
    dropped = {a["target_id"] for a in store.all("assessments") if a.get("next_action") == "verwerfen"}
    for c in store.all("candidates"):
        src = _source_of(c)
        t = table.setdefault(src, {"type": domain_type(src)[0], "start": domain_type(src)[1], "found": 0, "invited": 0, "hired": 0, "rejected": 0, "dropped": 0})
        t["found"] += 1
        t["invited"] += c["stage"] in ("invited", "interviewed", "hired")
        t["hired"] += c["stage"] == "hired"
        t["rejected"] += c["stage"] == "rejected"
        t["dropped"] += c["id"] in dropped and c["stage"] == "found"
    for o in store.all("onboardings") if "onboardings" in _KINDS else []:  # Verbleib nach dem Hire (suche_onboarding): blieb = gut, ging früh = schlecht
        if o.get("outcome") in ("stayed", "left") and (c := store.get("candidates", o["candidate_id"])) and (t := table.get(_source_of(c))):
            t["stayed" if o["outcome"] == "stayed" else "left_early"] = t.get("stayed" if o["outcome"] == "stayed" else "left_early", 0) + 1
    for t in table.values():
        good, bad = t["invited"] + t["hired"] + t.get("stayed", 0), t["rejected"] + t["dropped"] + 2 * t.get("left_early", 0)
        t["learned"] = round((t["start"] * K + good) / (K + good + bad), 2)
    return table


def source_prior(store: Store, source: str, table: dict | None = None) -> tuple[float, str]:
    t = (table if table is not None else source_table(store)).get(source)
    kind, start = domain_type(source)
    if not t or t["learned"] == start:
        return start, f"{source}: {kind}, prior {start:.2f}"
    return t["learned"], f"{source}: {kind}, prior {start:.2f} → {t['learned']:.2f} learned ({t['invited']} invited, {t['hired']} hired, {t['rejected'] + t['dropped']} rejected or dropped)"


# ---------- Prüfen wie ein Recruiter ----------


def _text(kind: str, item: dict) -> str:
    keys = {"candidates": ("name", "role", "region", "why", "message", "source"), "competitors": ("name", "region", "note"),
            "signals": ("source", "metric", "role", "region", "note", "period"),
            "pools": ("name", "kind", "region", "place", "how_to_reach", "reach_estimate", "url")}[kind]
    return " ".join(str(item.get(k, "")) for k in keys) + " " + " ".join(item.get("_extra", []))


def label(kind: str, item: dict) -> str:
    return f"{item['name']}, {item['role']}" if kind == "candidates" else item["name"] if kind in ("competitors", "pools") else f"{item['source']}: {item['metric']}"


RATGEBER = ("ratgeber", "tipps", "so findest", "so finden", "blog", "artikel", "wikipedia", "was verdient", "gehaltsvergleich", "news")
DEAD = ("404", "nicht mehr aktiv", "eingestellt", "geschlossen", "archiv", "inaktiv")


PLACES = json.loads((DATA / "places.json").read_text())


def travel_min(center: str, place: str, mode: str) -> int | None:
    table = PLACES.get(center) or {}
    factor = {"bike": 1.5, "transit": 1.3}.get(mode, 1)
    hits = sorted((p for p in table if not p.startswith("_") and p.lower() in place.lower()), key=len)
    return int(table[hits[-1]] * factor) if hits else None


def _need_for(store: Store, item: dict) -> dict | None:
    needs = store.all("needs")
    return next((n for n in needs if n["id"] == item.get("need_id")), None) or \
        next((n for n in reversed(needs) if n["region"].lower() in str(item.get("region", "")).lower()), None)


STOP = {"oder", "und", "mit", "für", "eine", "einer", "einem", "gültige", "gültiger", "arbeit", "erfahrung", "jahren"}


GROUP = r"\b(studierende|absolvent\w*|freiwillige\w*|zivildienstende|community|werkstatt|mitglieder|schule|fachschule|lehrgang|career center|jobbörse|feuerwehr|radlobby|kitchen)\b"
RULES = json.loads((DATA / "check_rules.json").read_text())["concepts"]


def concept_for(req: str) -> dict | None:
    r = req.lower()
    return next((c for c in RULES.values() if any(re.search(n, r) for n in c["names"])), None)


def _quote(text: str, m: re.Match) -> str:
    return f"“…{text[max(0, m.start() - 35): m.end() + 35].strip()}…”"


def _check(req: str, text: str, must: bool) -> dict:
    """Ein Checklisten-Punkt per Regel: Synonyme (de/en) aus check_rules.json, Treffer mit Zitat, Gegenbeleg = nicht erfüllt."""
    t = text.lower()
    if concept := concept_for(req):
        for rx in concept["no"]:
            if m := re.search(rx, t):
                return {"item": req, "must": must, "status": "nicht_erfuellt", "evidence": _quote(text, m)}
        for rx in concept["yes"]:
            if m := re.search(rx, t):
                return {"item": req, "must": must, "status": "erfuellt", "evidence": _quote(text, m)}
        return {"item": req, "must": must, "status": "unbekannt", "evidence": ""}
    words = [w for w in _words(req) if len(w) > 3 and w not in STOP]
    for w in words:
        if re.search(rf"\b(kein|keine|ohne|nicht)\s+(\w+\s+)?{re.escape(w[:6])}", t):
            return {"item": req, "must": must, "status": "nicht_erfuellt", "evidence": f"Text says: no {w}"}
    for w in words:
        if (i := t.find(w[:6])) >= 0:
            return {"item": req, "must": must, "status": "erfuellt", "evidence": f"„…{text[max(0, i - 30): i + 40].strip()}…“"}
    return {"item": req, "must": must, "status": "unbekannt", "evidence": ""}


def checklist_for(kind: str, item: dict, profile: dict | None, company: dict | None) -> list[dict]:
    text = _text(kind, item)
    # Belege nur aus dem, was über die Person bekannt ist (nicht aus unserem eigenen Anschreiben)
    # Rückmeldungen aus Pools und Bewerbungen: nur Antworttext und Personenfelder, nicht Pool-URL oder Quellenname (radkurier.at ist kein Beleg)
    own_words = str(item.get("source", "")).startswith(("Simulated reply", "Application"))
    fields = ("name", "role", "region", "why") if own_words else ("name", "role", "region", "why", "source", "source_url")
    ctext = " ".join(str(item.get(k, "")) for k in fields) + " " + " ".join(item.get("_extra", []))
    if kind == "candidates":
        items = [(r, True) for r in (profile or {}).get("requirements", [])]
        if company and profile and company["industry"].lower() == profile["industry"].lower():
            items += [(m, True) for m in company["must_haves"]]
        items += [(n, False) for n in (profile or {}).get("nice_to_have", [])]
        unique: dict = {}
        for r, must in items:  # gleiche Anforderung aus Profil und Firma nur einmal, Muss gewinnt
            c = concept_for(r)
            key = id(c) if c else r.lower()
            unique[key] = (unique[key][0], unique[key][1] or must) if key in unique else (r, must)
        return [_check(r, ctext, must) for r, must in unique.values()]
    url = item.get("source_url") or item.get("url") or ""
    has_url = bool(url) and not any(p in url for p in PLACEHOLDER)
    if kind == "pools":
        hits = _match(profile, text) if profile else 0
        reach = item.get("reach_estimate")
        return [
            {"item": f"Target group fits ({profile['role'] if profile else '?'})", "must": True, "status": "erfuellt" if hits else "unbekannt",
             "evidence": f"{hits} hits in the text" if hits else ""},
            {"item": "Way to reach them", "must": True, "status": "erfuellt" if item.get("how_to_reach") or has_url else "nicht_erfuellt",
             "evidence": item.get("how_to_reach") or url},
            {"item": "Active and current", "must": False, "status": "erfuellt" if re.search(r"202[5-7]|aktiv|laufend|wöchentlich|täglich", text.lower()) else "unbekannt", "evidence": ""},
            {"item": "Reach known", "must": False, "status": "erfuellt" if reach else "unbekannt", "evidence": f"about {reach}" if reach else ""},
        ]
    checks = [{"item": "Source with a verifiable link", "must": False, "status": "erfuellt" if has_url else "unbekannt", "evidence": url}]
    if kind == "signals":
        checks += [
            {"item": "Number or concrete statement", "must": False, "status": "erfuellt" if item.get("value") is not None or re.search(r"\d", item.get("note", "")) else "unbekannt", "evidence": item.get("note", "")[:120]},
            {"item": "Period given", "must": False, "status": "erfuellt" if item.get("period") else "unbekannt", "evidence": item.get("period", "")},
        ]
    else:
        role_hit = profile and _match(profile, text) > 0
        checks += [
            {"item": f"Hires for the same role ({profile['role'] if profile else '?'})", "must": False, "status": "erfuellt" if role_hit else "unbekannt", "evidence": item.get("note", "")[:120]},
            {"item": "Concrete detail (count, since when, wage)", "must": False, "status": "erfuellt" if re.search(r"\d", item.get("note", "")) else "unbekannt", "evidence": item.get("note", "")[:120]},
        ]
    return checks


def fit_of(checklist: list[dict]) -> int:
    weight = sum(1 if c["must"] else 0.5 for c in checklist)
    got = sum((1 if c["must"] else 0.5) for c in checklist if c["status"] == "erfuellt")
    return int(round(100 * got / weight)) if weight else 0


def assess(store: Store, kind: str, item: dict, seen: set, table: dict) -> dict:
    """Regelbasierte Prüfung: Relevanz-Filter, Checkliste, Trust, Red Flags, nächste Aktion."""
    text, reasons, flags = _text(kind, item), [], []
    need = _need_for(store, item)
    profile = profile_for(store, need["role"]) if need else None
    profile = profile_for(store, text) if kind != "candidates" or not profile else profile
    company = company_for(store, profile)
    source = _source_of(item)

    # 1. Relevanz: Rolle und Einzugsgebiet
    relevant = True
    if kind == "candidates":
        if profile and _match(profile, text) == 0:
            relevant = False
            reasons.append(f"Role \"{item['role']}\" does not match profile {profile['role']}")
    loc = str(item.get("place") or item.get("region") or "")
    if kind != "signals" and profile and loc:
        center = need["region"] if need else (company["locations"][0] if company and company["locations"] else "")
        minutes = travel_min(center, loc, profile["catchment_mode"])
        if minutes is not None and minutes > profile["catchment_min"]:
            relevant = False
            reasons.append(f"{loc} is about {minutes} min from {center} ({profile['catchment_mode']}), catchment {profile['catchment_min']} min")
        elif minutes is not None:
            reasons.append(f"{loc}: about {minutes} min from {center}, inside the catchment")

    # 2. Fit aus Checkliste
    checklist = checklist_for(kind, item, profile, company)

    # 3. Trust = Quellen-Prior x Aktualität x Überprüfbarkeit
    src_name = str(item.get("source", ""))
    if kind == "signals" and item.get("kind") == "company":
        prior, why = 0.95, "Own company data"
    elif kind == "candidates" and src_name.startswith("Talent memory"):
        prior, why = 0.85, "Known from an earlier case (talent memory): we met or spoke to this person, prior 0.85"
    elif kind == "candidates" and src_name.startswith("Application"):
        prior, why = 0.8, "Applied directly via our own page: the person came to us, prior 0.80"
    elif kind == "candidates" and src_name.startswith("Simulated reply") and (m := re.search(r"#pool=(\w+)", item.get("source_url", ""))):
        pool_a = next((a for a in store.all("assessments") if a["target_id"] == m[1]), None)
        pool = store.get("pools", m[1]) if "pools" in _KINDS else None
        prior = (pool_a["trust"] / 100) if pool_a else source_prior(store, _source_of(pool or {}), table)[0]
        prior = max(prior, 0.6)  # die Person hat sich selbst gemeldet
        why = f"Replied from the pool {pool['name'] if pool else m[1]}: inherits its trust, prior {prior:.2f}"
    else:
        prior, why = source_prior(store, source, table)
    reasons.append(why)
    fresh = 1.0
    period = str(item.get("period", ""))
    if m := re.match(r"(\d{4})-(\d{2})", period):
        age = (int(time.strftime("%Y")) - int(m[1])) * 12 + int(time.strftime("%m")) - int(m[2])
        if age > 6 and item.get("kind") != "public":
            fresh = 0.6
            flags.append({"flag": "veraltet", "reason": f"As of {period}, older than 6 months", "hard": False})
    url = item.get("source_url") or item.get("url") or ""
    contact = url.startswith(("mailto:", "tel:")) or bool(re.search(r"[\w.+-]+@[\w-]+\.\w+|\+?\d[\d /-]{7,}", url))
    verifiable = 1.0 if contact or (url and not any(p in url for p in PLACEHOLDER)) else 0.6 if item.get("source") else 0.3
    if verifiable < 1:
        reasons.append("No verifiable link" if not url else "Link is only a placeholder")

    # 4. Red Flags
    key = (kind, (item.get("name") or item.get("metric") or "").lower(), str(item.get("region", "")).lower(), url or period)
    if key in seen:
        flags.append({"flag": "duplikat", "reason": "The same entry already exists", "hard": True})
    seen.add(key)
    if domain_type(source)[0] == "Spam":
        flags.append({"flag": "spam_domain", "reason": f"{source} ist eine bekannte Spam- oder Kurzlink-Domain", "hard": True})
    if kind == "pools":
        low = text.lower()
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in RATGEBER):
            flags.append({"flag": "ratgeber", "reason": "An advice or news article, not a group to reach out to", "hard": True})
        if any(re.search(rf"\b{re.escape(w)}\b", low) for w in DEAD):
            flags.append({"flag": "tot", "reason": "Does not look active any more", "hard": True})
        if not item.get("how_to_reach") and not (url and not any(p in url for p in PLACEHOLDER)):
            flags.append({"flag": "kein_kontaktweg", "reason": "No link and no way to reach the group", "hard": False})
    if kind == "candidates" and re.search(GROUP, f"{item.get('name', '')} {item.get('role', '')}".lower()):
        weak = fit_of(checklist) < 35
        flags.append({"flag": "group_not_person", "reason": "This is a group or organisation, not one person: reach out as a talent pool"
                      + (", and little in it fits the profile" if weak else ""), "hard": weak})
    if kind == "candidates" and verifiable < 1:
        flags.append({"flag": "kein_kontaktweg", "reason": "No real link to the person or profile", "hard": False})
    if len(text.strip()) < 30 or re.search(r"lorem ipsum|beste[rn]? .* der welt|100 ?% garantiert", text.lower()):
        flags.append({"flag": "generisch", "reason": "Hardly any concrete content", "hard": False})
    if "demo-daten" in text.lower():
        flags.append({"flag": "nicht_live", "reason": "Demo data, not checked live", "hard": False})
    for f in (profile or {}).get("red_flags", []) if kind == "candidates" else []:
        if f.lower() in text.lower():
            flags.append({"flag": "profil_warnzeichen", "reason": f, "hard": True})
    for n in (company or {}).get("no_gos", []) if kind == "candidates" else []:
        if n.lower() in text.lower():
            flags.append({"flag": "no_go", "reason": n, "hard": True})
    if kind == "candidates":  # eigene Mitarbeiter: schon angestellt oder früher hier (suche_outcomes)
        try:
            from server.slices import suche_outcomes
            flags += suche_outcomes.staff_flags(store, item)
        except ImportError:
            pass
    bonus = 0
    try:  # management's source rules
        from server.slices import suche_sources
        rule = suche_sources.apply(store, kind, item)
        if rule["blocked"]:
            flags.append({"flag": "blocked_by_management", "reason": f"Blocked by management: {rule['rule'].get('reason') or rule['rule']['pattern']}", "hard": True})
        elif rule["preferred"]:
            bonus = 15
            reasons.append(f"Preferred source by management{': ' + rule['deal'] if rule['deal'] else ''} (+15 trust)")
    except ImportError:
        pass
    return decide(kind, item, profile, source, relevant, checklist, int(round(100 * prior * fresh * verifiable)) + bonus, flags, reasons)


def decide(kind, item, profile, source, relevant, checklist, trust, flags, reasons) -> dict:
    fit = fit_of(checklist)
    musts = [c for c in checklist if c["must"]]
    unknown = sum(c["status"] == "unbekannt" for c in musts)
    missed = [c["item"] for c in musts if c["status"] == "nicht_erfuellt"]
    if missed:
        reasons.append(f"Must-have not met: {', '.join(missed)}")
    if not relevant or missed or any(f["hard"] for f in flags):
        action = "verwerfen"
    elif kind == "pools":
        if musts and unknown and not item.get("_enriched"):
            action = "anreichern"
            reasons.append("Not clear yet who is there, the agent takes another look")
        else:
            action = "ansprechen" if fit >= 50 and trust >= 25 else "pruefen"  # Gruppen auf Social sind oft genau richtig
    elif kind != "candidates":
        action = "behalten" if trust >= 50 and not flags else "pruefen"
    elif kind == "candidates" and str(item.get("source", "")).startswith("Application") and musts and \
            sum(c["status"] == "erfuellt" for c in musts) * 2 >= len(musts):
        # Applied on our own page: they came to us. No must-have missed and most met → invite; the interview asks the rest.
        action = "einladen"
        reasons.append("Applied directly, no must-have missed: invite, the interview clears the open points")
    elif musts and unknown / len(musts) > 0.5 and not item.get("_enriched"):
        action = "anreichern"
        reasons.append(f"{unknown} of {len(musts)} must-haves unknown, the agent is looking further")
    elif fit >= 55 and trust >= 50 and not any(f["flag"] != "nicht_live" for f in flags):
        action = "einladen"
    else:
        action = "pruefen"
    return dict(target_kind=kind, target_id=item["id"], profile_key=profile["key"] if profile else "", source=source, relevant=relevant,
                fit=fit, trust=max(0, min(100, trust)), checklist=checklist, red_flags=flags, next_action=action,
                reasons=list(dict.fromkeys(reasons))[:6], enriched=bool(item.get("_enriched")))


SCORE_SYSTEM = (
    "Du prüfst Kandidaten für Außendienst-Jobs wie ein sorgfältiger Recruiter. Für jeden Eintrag bekommst du Daten und eine Checkliste. "
    "Setze für jeden Checklisten-Punkt status erfuellt|unbekannt|nicht_erfuellt nur mit Beleg aus den Daten (evidence: kurzes Zitat oder URL); "
    "ohne Beleg bleibt er unbekannt. Ergänze red_flags nur aus: generisch (Text generisch/kopiert), widerspruechlich, veraltet, kein_kontaktweg, "
    "jeweils mit reason. Nutze die gelernten Regeln. "
    'Antwort nur JSON: {"items":[{"i":0,"checklist":[{"item":"...","status":"...","evidence":"..."}],"red_flags":[{"flag":"...","reason":"..."}],"reasons":["kurz"]}]}')


async def score_batch(store: Store, items: list[tuple[str, dict]], mission: dict | None = None) -> list[dict]:
    """Prüft Einträge (kind, item) und speichert je ein assessment. Regeln für alle, ein Grok-Call pro Batch für die Checklisten der Personen."""
    if not items:
        return []
    await seed(store)
    table, seen = source_table(store), set()
    ids = {i["id"] for _, i in items}
    for kind in {k for k, _ in items}:  # vorhandene Einträge für den Duplikat-Check
        for other in store.all(kind):
            if other["id"] not in ids:
                assess(store, kind, other, seen, table)
    done_before = {a["target_id"] for a in store.all("assessments") if a.get("enriched")}
    items = [(k, {**i, "_enriched": True} if i["id"] in done_before else i) for k, i in items]
    rows = [(kind, item, assess(store, kind, item, seen, table)) for kind, item in items]
    people = [n for n, (k, _, a) in enumerate(rows) if k == "candidates" and a["relevant"] and a["next_action"] != "verwerfen"]
    cost, by_grok = 0.0, 0
    if people:
        payload = {"company": company_for(store, profile_for(store, rows[people[0]][1]["role"])),
                   "lessons": [lesson["rule"] for lesson in store.all("lessons")][-10:], "mission": mission,
                   "items": [{"i": n, "data": {k: v for k, v in rows[n][1].items() if k not in ("id", "at", "stage", "need_id")},
                              "checklist": [c["item"] for c in rows[n][2]["checklist"]]} for n in people[:25]]}
        from server.slices.suche_hirn import system_prompt
        first = rows[people[0]][1]
        data, cost = await grok_json(store, SCORE_SYSTEM + "\n\n" + system_prompt("pruefer", store, region_in(first.get("region", "")) or first.get("region", ""), first.get("role", "")), json.dumps(payload, ensure_ascii=False, default=str)[:30000])
        for g in (data or {}).get("items", []):
            try:
                n = int(g["i"])
                kind, item, a = rows[n]
                status = {c.get("item"): c for c in g.get("checklist", [])}
                # Grok zuerst; sagt Grok "unbekannt" oder fehlt der Punkt, bleibt das Regel-Ergebnis als Sicherheitsnetz
                checklist = [{**c, "status": status[c["item"]]["status"], "evidence": str(status[c["item"]].get("evidence", ""))[:200]}
                             if c["item"] in status and status[c["item"]].get("status") in ("erfuellt", "nicht_erfuellt") else c
                             for c in a["checklist"]]
                flags = a["red_flags"] + [{"flag": str(f.get("flag")), "reason": str(f.get("reason", "")), "hard": False}
                                          for f in g.get("red_flags", []) if f.get("flag") not in {x["flag"] for x in a["red_flags"]}]
                rows[n] = (kind, item, decide(kind, item, {"key": a["profile_key"]} if a["profile_key"] else None, a["source"], a["relevant"], checklist, a["trust"], flags, list(g.get("reasons") or []) + a["reasons"]))
                by_grok += 1
            except Exception as e:  # noqa: BLE001
                print(f"[suche_brain] grok item: {e}")
    out = []
    old = {(a["target_kind"], a["target_id"]): a for a in store.all("assessments")}
    for kind, item, a in rows:
        prev = old.get((kind, item["id"]))
        out.append(await store.update("assessments", prev["id"], a) if prev else await store.add("assessments", a))
    counts = {act: sum(a["next_action"] == act for a in out) for act in ("einladen", "ansprechen", "behalten", "anreichern", "pruefen", "verwerfen")}
    names = {"einladen": "invite", "ansprechen": "reach out", "behalten": "keep", "anreichern": "dig deeper", "pruefen": "review", "verwerfen": "drop"}
    summary = ", ".join(f"{n} {names[act]}" for act, n in counts.items() if n)
    region = next((i.get("region") for _, i in items if i.get("region")), "")
    await book(store, region, cost, f"Checked {len(out)} {'entry' if len(out) == 1 else 'entries'}: {summary}")
    return out


async def score(store: Store, kind: str, item: dict, mission: dict | None = None) -> dict:
    """Einen Eintrag prüfen. Für viele auf einmal score_batch nehmen."""
    return (await score_batch(store, [(kind, item)], mission))[0]


async def enrich(store: Store, assessment: dict) -> dict | None:
    """Zu viele Muss-Punkte unbekannt: eine gezielte Olostep-Suche, dann einmal neu prüfen (Personen und Pools)."""
    from server.slices.suche_inbound import EUR_PER_OLOSTEP_CALL, olostep_search

    kind = assessment["target_kind"]
    item = store.get(kind, assessment["target_id"])
    if not item or assessment.get("enriched"):
        return None
    unknown = [c["item"] for c in assessment["checklist"] if c["must"] and c["status"] == "unbekannt"]
    where = item.get("place") or item.get("region", "")
    query = f"{item['name']} {item.get('role', '')} {where} {' '.join(unknown[:2]) if kind == 'candidates' else 'Kontakt Mitglieder'}"
    hits: list[dict] = []
    if _env("OLOSTEP_API_KEY") and await spend(store, region_in(item.get("region", "")) or item.get("region") or "Singapore", EUR_PER_OLOSTEP_CALL, f"Digging deeper on {label(kind, item)}: {query[:80]}"):
        hits = await olostep_search(store, query, 4)
    extra = [f"{h['title']} {h['description']} ({h['url']})" for h in hits]
    if not hits:
        await store.add("activities", dict(agent="suche", text=f"Digging deeper on {label(kind, item)}: nothing found" + "", cost_eur=0))
    result = (await score_batch(store, [(kind, {**item, "_extra": extra, "_enriched": True})]))[0]
    if result["next_action"] == "anreichern":
        result = await store.update("assessments", result["id"], {"next_action": "pruefen", "reasons": result["reasons"] + ["Still unclear after a follow-up search, a human should look"]})
    return result


# ---------- Lernen aus Entscheidungen ----------

LESSON_SYSTEM = (
    "You learn from management decisions in a recruiting system. Derive exactly one short, general rule in English "
    "that improves future assessments (e.g. 'FastJobs gives little trust for paramedics', 'Management usually picks the cheap option in Singapore'). "
    'Answer only JSON: {"rule":"...","source":"domain or empty","weight":-1..1,"evidence":"short, what the rule is based on"}')


async def learn(store: Store, event: str, context: dict, fallback: dict) -> dict:
    data, cost = await grok_json(store, LESSON_SYSTEM, json.dumps({"event": event, **context}, ensure_ascii=False, default=str)[:12000])
    body = fallback
    if data and data.get("rule"):
        body = {**fallback, "rule": str(data["rule"])[:200], "source": str(data.get("source") or fallback["source"]),
                "evidence": str(data.get("evidence") or fallback["evidence"])[:300]}
        try:
            body["weight"] = max(-1.0, min(1.0, float(data.get("weight", fallback["weight"]))))
        except (TypeError, ValueError):
            pass
    lesson = await store.add("lessons", body)
    await book(store, context.get("region", ""), cost, f"Learned: {lesson['rule']}")
    return lesson


async def learn_from_candidate(store: Store, c: dict) -> dict:
    """Eingestellt oder abgelehnt: Prior der Quelle ändert sich (Bayes), Grok erklärt es als Regel, offene Leute derselben Quelle neu prüfen."""
    profile = profile_for(store, f"{c['role']} {c['why']}")
    source = _source_of(c)
    kind, start = domain_type(source)
    t = source_table(store).get(source, {"learned": start})
    hired = c["stage"] == "hired"
    fallback = {"profile_key": profile["key"] if profile else "", "source": source,
                "rule": f"{c['source']}: {c['name']} {'hired' if hired else 'rejected'}. Trust in this source is now {t['learned']:.0%}, it started at {start:.0%}",
                "evidence": f"{c['name']} {'hired' if hired else 'rejected'}; source: {t}", "weight": round(t["learned"] - start, 2)}
    assessment = next((a for a in store.all("assessments") if a["target_id"] == c["id"]), None)
    interview = next((i for i in store.all("interviews") if i["candidate_id"] == c["id"] and i["status"] == "done"), None)
    lesson = await learn(store, f"Candidate {'hired' if hired else 'rejected'}",
                         {"candidate": c, "assessment": assessment, "interview": interview, "source": source, "source_type": kind,
                          "prior_start": start, "prior_now": t["learned"], "source_results": t, "region": c["region"]}, fallback)
    lesson = await store.update("lessons", lesson["id"], {"weight": fallback["weight"], "source": source})
    others = [o for o in store.all("candidates") if o["stage"] == "found" and o["id"] != c["id"] and _source_of(o) == source]
    if others:
        await score_batch(store, [("candidates", o) for o in others])
    return lesson


async def learn_from_decision(store: Store, d: dict) -> dict:
    option = d["options"][d["chosen"]]
    need = next((n for n in store.all("needs") if n["id"] == d.get("need_id")), None)
    region = need["region"] if need else ""
    profile = profile_for(store, need["role"]) if need else None
    cheapest = min(d["options"], key=lambda o: o["cost_eur"])
    other = cheapest if option != cheapest else min((o for o in d["options"] if o != option), key=lambda o: o["weeks"])
    eur, weeks = abs(option["cost_eur"] - other["cost_eur"]), abs(option["weeks"] - other["weeks"])
    time_for = f" {weeks} {'week' if weeks == 1 else 'weeks'}"
    rule = (f"Management pays €{eur:,} more" + (f" to be done{time_for} earlier" if option["weeks"] < other["weeks"] else "")) if option != cheapest else \
           (f"Management saves €{eur:,}" + (f" and waits{time_for} longer" if option["weeks"] > other["weeks"] else ""))
    past = [lesson for lesson in store.all("lessons") if lesson["evidence"].startswith("decision")]
    fallback = {"profile_key": profile["key"] if profile else "", "source": "",
                "rule": f"{rule} (“{d['question']}”)",
                "evidence": f"decision {d['id']}: „{d['question']}“ → {option.get('label', '?')} (€{option.get('cost_eur', 0):,})", "weight": 0.2}
    return await learn(store, "Management decided",
                       {"decision": d, "chosen": option, "need": need, "earlier": [p["rule"] for p in past][-5:], "region": region}, fallback)


# ---------- Router und Listener ----------


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.post("/profile", operation_id="ensure_profile", description="Find a profile for a sentence like 'Rettung Wien needs 15 paramedics' or create one with Grok.")
    async def profile(body: dict) -> dict:
        text = str(body.get("text", "")).strip()
        if not text:
            raise HTTPException(400, "text missing")
        return await ensure_profile(store, text)

    @api.post("/assess", operation_id="assess_items", description="Reassess all candidates, competitors and signals (or one kind).")
    async def assess(body: dict | None = None) -> dict:
        kinds = [body["kind"]] if body and body.get("kind") in SCORED else list(SCORED)
        out = await score_batch(store, [(k, i) for k in kinds for i in store.all(k)])
        return {"assessed": len(out)}

    @api.get("/sources", operation_id="source_priors", description="Pro Quelle: Typ, Start-Prior, gelernter Prior, gefunden, eingeladen, eingestellt, abgelehnt, verworfen.")
    async def sources() -> dict:
        return source_table(store)

    @api.get("/raw/stats", operation_id="raw_stats", description="How many raw external responses are stored.")
    async def stats() -> dict:
        return raw_stats(store)

    @api.get("/context", operation_id="brain_context", description="Profile, company and learned rules as text for prompts.")
    async def context(text: str) -> dict:
        return {"text": context_for_prompt(store, text)}

    return api


def listener(store: Store):
    done: set[tuple] = set()
    pending: list[tuple[str, dict]] = []
    flush: list[asyncio.Task] = []

    async def run_batch() -> None:
        await asyncio.sleep(1.5)  # sammeln, damit ein Import nur einen Grok-Call kostet
        batch, pending[:] = list(pending), []
        flush.clear()
        try:
            for a in await score_batch(store, batch):
                if a["next_action"] == "anreichern" and ("enriched", a["target_id"]) not in done:
                    done.add(("enriched", a["target_id"]))
                    await enrich(store, a)
        except Exception as e:  # noqa: BLE001
            print(f"[suche_brain] bewerten: {e}")

    async def on_change(kind: str, item: dict) -> None:
        """Neue candidates, competitors, signals bewerten; aus Entscheidungen lernen. Nie auf assessments oder lessons reagieren."""
        if not done:
            done.add(("seed",))
            await seed(store)
            done.update(("assessed", a["target_id"]) for a in store.all("assessments"))
        try:
            if kind == "candidates" and item.get("stage") in ("hired", "rejected") and ("stage", item["id"], item["stage"]) not in done:
                done.add(("stage", item["id"], item["stage"]))
                await learn_from_candidate(store, item)
            if kind == "decisions" and item.get("chosen") is not None and ("decision", item["id"], item["chosen"]) not in done:
                done.add(("decision", item["id"], item["chosen"]))
                invented = item.get("asked_by", "").endswith("(demo)")
                if not invented and len({o["cost_eur"] for o in item["options"]}) > 1:  # „Hire?“ sagt nichts darüber, wie das Management mit Geld umgeht
                    await learn_from_decision(store, item)
            if kind in SCORED and ("assessed", item["id"]) not in done:
                done.add(("assessed", item["id"]))
                pending.append((kind, item))
                if not flush:
                    flush.append(asyncio.create_task(run_batch()))
        except Exception as e:  # noqa: BLE001
            print(f"[suche_brain] {kind}: {e}")

    return on_change


async def next_action(store: Store, region: str, mission: dict | None = None) -> dict:
    """Für den Autopilot: ungeprüfte Einträge der Region prüfen, dann bis zu 3 unklare Personen anreichern."""
    r = region.lower()
    assessed = {a["target_id"] for a in store.all("assessments")}
    fresh = [(k, i) for k in SCORED for i in store.all(k) if i["id"] not in assessed and r in str(i.get("region", "")).lower()]
    if fresh:
        await score_batch(store, fresh, mission)
    todo = [a for a in store.all("assessments") if a["next_action"] == "anreichern" and not a.get("enriched")
            and r in str((store.get(a["target_kind"], a["target_id"]) or {}).get("region", "")).lower()][:3]
    budget = (mission or {}).get("budget_eur")
    from server.slices.suche_inbound import EUR_PER_OLOSTEP_CALL
    if budget is not None:
        todo = todo[: max(0, int(float(budget) // EUR_PER_OLOSTEP_CALL))]
    for a in todo:
        await enrich(store, a)
    return {"assessed": len(fresh), "enriched": len(todo)}
