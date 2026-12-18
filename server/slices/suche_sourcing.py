"""The Sourcer: finds places with the right people, and competitors, in the area of a need.

Grok calls Olostep's web search and page reader in a short loop and saves what it finds.
Without keys, or on an error, the demo data in demo/cases/ steps in.
"""

import asyncio
import hashlib
import inspect
import json
import os
import random
import re
from pathlib import Path
from typing import Literal

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.store import Store

DATA = Path(__file__).resolve().parents[2] / "data" / "sourcing"
CACHE = DATA / ".cache"
XAI_URL = "https://api.x.ai/v1/chat/completions"
OLOSTEP_URL = "https://api.olostep.com/v1"
TIMEOUT = 20
MAX_STEPS = 10
MAX_CANDIDATES = 8
MAX_COMPETITORS = 5
# Geschätzte Preise in Euro
EUR_PER_SEARCH = 0.01
EUR_PER_SCRAPE = 0.005
EUR_PER_M_IN, EUR_PER_M_OUT = 1.9, 9.5
# Olostep: rund 0,50 $ pro 1000 Credits (Pläne ab 200K), eine Suche kostet 15 Credits
EUR_PER_CREDIT = 0.00046

# Einzugsgebiet je Art der Rolle: Monteur/Techniker Auto ~45 Min, Zusteller Auto ~30 Min, Rider Rad ~15 Min
CATCHMENT = {
    ("Singapore", "technik"): ["Singapore", "Jurong East", "Tampines", "Woodlands", "Punggol"],
    ("Singapore", "zustellung"): ["Singapore", "Jurong East", "Tampines", "Woodlands", "Punggol"],
    ("Singapore", "rider"): ["Singapore", "Tanjong Pagar", "Jurong East", "Bugis", "Queenstown", "Orchard", "Marina Bay"],
}
RIDER_WORDS = ("rider", "rad", "fahrrad", "kurier", "food", "essen", "liefer")
COMPETITOR_BRANDS = ("foodora", "mjam", "wolt", "lieferando", "uber eats", "ubereats", "grab", "foodpanda", "veloce", "bringmeister")

running: set[str] = set()
handled: set[str] = set()
sent: set[str] = set()
handled_pairs: set[tuple] = set()
AD_QUESTION = "Paid job ad for"
MORE_QUESTION = "Monthly budget for"


def own_kind(question: str) -> str | None:
    """Eigene Fragen erkennt die Suche am Text, damit es auch nach einem Neustart stimmt."""
    if question.startswith((AD_QUESTION, "Bezahlte Stellenanzeige für")):
        return "ad"
    if question.startswith((MORE_QUESTION, "Dauerbudget für")):
        return "more"
    return None


def budget_question_open(store: Store, region: str) -> bool:
    """Wartet schon eine Frage zum Dauerbudget dieser Region (von der Suche oder vom Autopilot)?"""
    return any(d["topic"] == "standing budget" and d["chosen"] is None and region in d["question"] for d in store.all("decisions"))
AD_EUR, MORE_EUR = 450, 50
DEMO_EUR = 0.42  # etwa 30 Olostep-Aufrufe und 6 Grok-Runden
DEMO_PAUSE = 0.0 if "PYTEST_CURRENT_TEST" in os.environ else 0.4


async def topup(store: Store, region: str, eur: float) -> None:
    """Freigegebenes Geld aufs Dauerbudget der Region legen."""
    try:
        from server.slices.suche_inbound import ensure_budget
    except ImportError:
        return
    budget = await ensure_budget(store, region) if region else None
    if budget is not None:
        await store.update("budgets", budget["id"], {"monthly_eur": budget["monthly_eur"] + eur})


class OverBudget(Exception):
    pass


class MissionBudget(Exception):
    """Das Budget der Mission (vom Chef-Agent) ist verbraucht."""


async def spend(store: Store, region: str, eur: float, text: str) -> bool | None:
    """Bucht Kosten aufs Dauerbudget der Region (suche_inbound.spend schreibt dabei die activity).

    None, wenn es den Teil nicht gibt oder er fehlschlägt; dann schreibt der Aufrufer die activity selbst.
    """
    try:
        from server.slices.suche_inbound import spend as book
    except ImportError:
        return None
    try:
        ok = book(store, region, eur, text)
        return bool(await ok if inspect.isawaitable(ok) else ok)
    except Exception:  # noqa: BLE001
        return None


def _grok_ok() -> bool:
    """Grok erreichbar: XAI-Key oder Grok-Build-CLI (suche_llm)."""
    try:
        from server.slices import suche_llm

        return suche_llm.available()
    except Exception:  # noqa: BLE001
        return bool(_env("XAI_API_KEY"))


def _env(name: str) -> str:
    value = os.environ.get(name, "")
    if value:
        return value
    env = Path(__file__).resolve().parents[2] / ".env"
    if env.exists():
        for line in env.read_text().splitlines():
            if line.startswith(f"{name}="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    return ""


def role_kind(role: str) -> str:
    r = role.lower()
    if any(w in r for w in RIDER_WORDS):
        return "rider"
    if "zustell" in r or "fahrer" in r:
        return "zustellung"
    return "technik"


DISTRICTS = {
    "Singapore": ["Singapore", "Marina Bay", "Tanjong Pagar", "Jurong East", "Bugis", "Queenstown", "Orchard", "Tampines", "Woodlands", "Punggol"],
    "Vienna": ["Vienna", "Leopoldstadt", "Favoriten", "Ottakring", "Margareten", "Mariahilf", "Neubau", "Josefstadt", "Alsergrund", "Landstraße"],
}
MODE_OF_KIND = {"rider": ("bike", 15), "zustellung": ("car", 30), "technik": ("car", 45)}


def reach_of(role: str, store: Store | None = None) -> tuple[str, int]:
    """Verkehrsmittel und Minuten: aus dem Profil (suche_brain), sonst aus der Art der Rolle."""
    if store is not None:
        try:
            from server.slices import suche_brain

            profile = suche_brain.profile_for(store, role)
            if profile:
                return profile.get("catchment_mode", "car"), int(profile.get("catchment_min", 45))
        except Exception:  # noqa: BLE001
            pass
    return MODE_OF_KIND[role_kind(role)]


def catchment(region: str, role: str, store: Store | None = None) -> list[str]:
    """Orte im Einzugsgebiet: Rad = Stadtbezirke, sonst Orte aus data/profiles/places.json innerhalb der Fahrzeit."""
    mode, minutes = reach_of(role, store)
    if mode == "bike" and region in DISTRICTS:
        return DISTRICTS[region]
    try:
        from server.slices import suche_brain

        table = suche_brain.PLACES.get(region) or {}
        factor = {"bike": 1.5, "transit": 1.3}.get(mode, 1)
        places = [p for p, m in table.items() if not p.startswith("_") and m * factor <= minutes]
        if places:
            return list(dict.fromkeys([region] + places))
    except Exception:  # noqa: BLE001
        pass
    return CATCHMENT.get((region, role_kind(role)), [region])


def _cache_get(key: str):
    path = CACHE / f"{hashlib.sha1(key.encode()).hexdigest()[:16]}.json"
    return json.loads(path.read_text()) if path.exists() else None


def _cache_put(key: str, value) -> None:
    CACHE.mkdir(parents=True, exist_ok=True)
    (CACHE / f"{hashlib.sha1(key.encode()).hexdigest()[:16]}.json").write_text(json.dumps(value, ensure_ascii=False))


async def _activity(store: Store, text: str, cost: float = 0) -> None:
    await store.add("activities", dict(agent="suche", text=text, cost_eur=round(cost, 4)))


# --- Werkzeuge --------------------------------------------------------------------------------


def _credits_eur(data: dict, fallback: float) -> float:
    """Olostep meldet credits_consumed; ohne Angabe gilt der Schätzwert."""
    credits = data.get("credits_consumed") or (data.get("result") or {}).get("credits_consumed")
    return round(float(credits) * EUR_PER_CREDIT, 4) if credits else fallback


async def web_search(query: str) -> list[dict]:
    return (await web_search_cost(query))[0]


async def web_search_cost(query: str) -> tuple[list[dict], float]:
    """Olostep-Suche. Gibt Links und Kosten in Euro zurück; aus dem Cache kostet es nichts."""
    key = f"search:{query}"
    if (hit := _cache_get(key)) is not None:
        return hit, 0.0
    async with httpx.AsyncClient(timeout=TIMEOUT) as http:
        r = await http.post(
            f"{OLOSTEP_URL}/searches",
            headers={"Authorization": f"Bearer {_env('OLOSTEP_API_KEY')}"},
            json={"query": query, "limit": 10},
        )
        r.raise_for_status()
        data = r.json()
    links = (data.get("result") or {}).get("links") or []
    out = [{"url": link.get("url", ""), "title": link.get("title", ""), "description": (link.get("description") or "")[:400]} for link in links]
    _cache_put(key, out)
    return out, _credits_eur(data, EUR_PER_SEARCH)


async def scrape(url: str) -> str:
    return (await scrape_cost(url))[0]


async def scrape_cost(url: str) -> tuple[str, float]:
    key = f"scrape:{url}"
    if (hit := _cache_get(key)) is not None:
        return hit, 0.0
    async with httpx.AsyncClient(timeout=TIMEOUT) as http:
        r = await http.post(
            f"{OLOSTEP_URL}/scrapes",
            headers={"Authorization": f"Bearer {_env('OLOSTEP_API_KEY')}"},
            json={"url_to_scrape": url, "formats": ["markdown"]},
        )
        r.raise_for_status()
        data = r.json()
    text = ((data.get("result") or {}).get("markdown_content") or "")[:30000]
    _cache_put(key, text)
    return text, _credits_eur(data, EUR_PER_SCRAPE)


async def url_ok(url: str) -> bool:
    """Gibt es die Seite? 403/429 heißt meist nur: Bots unerwünscht, die Seite existiert."""
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 hacker-tom"}) as http:
            r = await http.get(url)
        return r.status_code < 400 or r.status_code in (401, 403, 429)
    except Exception:  # noqa: BLE001
        return False


TOOLS = [
    {"type": "function", "function": {
        "name": "web_search", "description": "Websuche (Olostep). Liefert Links mit Titel und Beschreibung.",
        "parameters": {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
    {"type": "function", "function": {
        "name": "scrape", "description": "Liest eine Seite als Markdown (gekürzt).",
        "parameters": {"type": "object", "properties": {"url": {"type": "string"}}, "required": ["url"]}}},
    {"type": "function", "function": {
        "name": "add_pool",
        "description": "Add a talent pool: an organisation or channel where suitable people are (uni, club, group, company, job board, school, "
                       "community). Never individual private persons. url must come from a search result or a read page.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}, "url": {"type": "string"},
            "kind": {"type": "string", "enum": ["uni", "verein", "gruppe", "firma", "jobboerse", "schule", "community", "other"]},
            "place": {"type": "string", "description": "Town or district"},
            "reach_estimate": {"type": "integer", "description": "Rough number of people reachable there"},
            "how_to_reach": {"type": "string", "description": "Concrete contact route, one sentence"},
            "why": {"type": "string", "description": "One sentence why people there fit"},
        }, "required": ["name", "url", "kind", "place", "why"]}}},
    {"type": "function", "function": {
        "name": "add_competitor",
        "description": "Legt eine Firma an, die in der Region dieselbe Rolle sucht.",
        "parameters": {"type": "object", "properties": {
            "name": {"type": "string"}, "region": {"type": "string"}, "source_url": {"type": "string"},
            "note": {"type": "string", "description": "Seit wann, wie viele, Lohn falls sichtbar"},
        }, "required": ["name", "region", "source_url", "note"]}}},
    {"type": "function", "function": {
        "name": "finish", "description": "Suche beenden.",
        "parameters": {"type": "object", "properties": {"summary": {"type": "string"}}, "required": ["summary"]}}},
]


IDEAS = {
    "technik": ("Auto ca. 45 Min", "Elektriker, Elektrotechniker, Dachdecker, PV-/Solarmonteure, Haustechniker. Gute Quellen: Herold und WKO Firmen A-Z "
                "(Ein-Personen-Betriebe), Jobbörsen und Lebenslauf-Profile, LinkedIn-Profile über die Suche, Fach- und Berufsschulen (Absolventen), Vereine."),
    "zustellung": ("Auto ca. 30 Min", "Zusteller, Kurierfahrer, Leute mit Führerschein B für Teilzeit. Gute Quellen: Jobbörsen, AMS, Studentenjobs, Vereine."),
    "rider": ("Rad ca. 15 Min", "Leute, die abends und am Wochenende Rad fahren wollen: Studierende (Jobbörsen der Unis, Studentenjob-Portale), Fahrradkurier-Dienste "
              "und Lastenrad-Initiativen, Radvereine, Nebenjob-Börsen. Nur Organisationen und öffentliche Jobprofile, keine Privatpersonen ausspähen."),
}


def _prompt(need: dict, places: list[str]) -> str:
    _, ideas = IDEAS[role_kind(need["role"])]
    mode, minutes = MODE_OF_KIND[role_kind(need["role"])]
    reach = f"{ {'bike': 'Rad', 'transit': 'Öffis', 'car': 'Auto'}.get(mode, mode)} ca. {minutes} Min"
    return f"""Du bist der Sourcing-Agent von Findr. Wir brauchen {need['required'] - need['available']} Leute als {need['role']} in {need['region']}, Start {need['start']}.
Grund: {need['reason']}
Einzugsgebiet ({reach}): {', '.join(places)}.

Finde echte Orte, über die man passende Leute erreicht (Talent-Pools: Unis, Vereine, Gruppen, Firmen, Jobbörsen, Schulen, Communities): {ideas}
Keine einzelnen Privatpersonen (DSGVO), Ratgeber- und News-Artikel sind keine Pools. Nur öffentlich zugängliche Infos.
Finde außerdem Firmen, die in der Region gerade dieselbe Rolle suchen (Stellenanzeigen auf den Jobbörsen vor Ort, in Singapur z. B. JobStreet, MyCareersFuture, FastJobs, Indeed), mit Notiz: seit wann, wie viele, Lohn falls sichtbar.

Regeln:
- Nutze web_search mit konkreten Suchanfragen in der Sprache des Ortes, gern mehrere Tool-Aufrufe parallel. scrape nur, wenn nötig.
- source_url muss exakt eine URL aus den Ergebnissen sein. Nichts erfinden.
- Lege bis zu {MAX_POOLS} Talent-Pools mit add_pool an und bis zu {MAX_COMPETITORS} Konkurrenten mit add_competitor. Keine Duplikate.
- Du hast höchstens {MAX_STEPS} Runden. Beende mit finish."""


MAX_RULE_SCRAPES = 3
QUERIES = {
    "rider": (
        ["bike courier {region}", "student part-time job evenings weekends {region}", "cycling club {region}", "part-time jobs Telegram group {region}"],
        ["food delivery rider job {region}", "foodpanda Grab rider job {region}", "Wolt foodora courier job {region}", "delivery rider part-time {region}"],
    ),
    "zustellung": (
        ["Zusteller Teilzeit {region} Jobbörse", "Kurierfahrer {region} selbstständig"],
        ["Zusteller Job {region} karriere.at", "Paketzusteller Stellenangebot {region}"],
    ),
    "technik": (
        ["Elektriker Ein-Personen-Unternehmen {region} Herold", "Photovoltaik Montage Elektrotechnik {region} Firma", "HTL Elektrotechnik {region}"],
        ["{role} Job {region} karriere.at", "Photovoltaik Monteur Stellenangebot {region}"],
    ),
}
JOB_BOARDS = ("jobstreet", "fastjobs", "mycareersfuture", "karriere.at", "stepstone", "indeed", "willhaben.at/jobs", "studentjob.at", "jobroom.ams", "jobs.", "join.com", "glassdoor", "monster")
SKIP = ("youtube.", "facebook.", "instagram.", "tiktok.", "wikipedia.", "linkedin.com/in/", "xing.com/profile")


def _kinds() -> set[str]:
    from server.models import KINDS

    return set(KINDS)


def _domain(url: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", url).split("/")[0]


def _title(link: dict) -> str:
    return re.split(r" [|–-] | \u00b7 ", (link.get("title") or _domain(link["url"])).strip())[0][:80]


def _brand(link: dict) -> str | None:
    text = f"{link['url']} {link.get('title', '')}".lower()
    return next((b.title() for b in COMPETITOR_BRANDS if b in text), None)


EMPLOYERS = ("mcdonalds", "burgerking", "spar.at", "billa", "rewe", "hofer", "lidl", "penny", "post.at", "dpd", "gls", "amazon", "ikea", "obi")


def _employer(link: dict) -> str | None:
    """Jobportal eines einzelnen Arbeitgebers (z. B. McDonald's Nebenjobs): das ist Konkurrenz um dieselben Leute, keine Jobbörse."""
    url, title = link["url"].lower(), link.get("title", "")
    if any(b in url for b in JOB_BOARDS) or _brand(link):
        return None
    m = re.search(r"\bbei ([A-ZÄÖÜ][\w’'&.-]+(?: [A-ZÄÖÜ][\w’'&.-]+)?)", title)
    if any(e in _domain(url) for e in EMPLOYERS):
        return m.group(1) if m else re.sub(r"^(www\.)?", "", _domain(url)).split(".")[0].title()
    if m and re.search(r"/(karriere|jobs?|nebenjobs?|career)", url):
        return m.group(1)
    return None


def _is_competitor(link: dict, region: str) -> bool:
    url, text = link["url"].lower(), f"{link.get('title', '')} {link.get('description', '')}".lower()
    if any(s in url for s in SKIP):
        return False
    if _employer(link):
        return True
    job = any(b in url for b in JOB_BOARDS) or any(w in text for w in ("job", "stelle", "rider", "fahrer", "bewerben", "werde"))
    return bool(_brand(link)) and job and (region.lower() in text or region.lower() in url or "österreich" in text or "austria" in text)


FIT_WORDS = {
    "rider": ("rad", "kurier", "bote", "pedal", "velo", "lastenrad", "student", "nebenjob", "job", "zustell"),
    "zustellung": ("zustell", "kurier", "fahrer", "job", "logistik"),
    "technik": ("elektr", "photovoltaik", "pv", "solar", "montage", "dach", "htl", "installat"),
}


def _is_candidate_source(link: dict, kind: str) -> bool:
    if _employer(link):
        return False
    url = link["url"].lower()
    text = f"{url} {link.get('title', '')} {link.get('description', '')}".lower()
    if any(s in url for s in SKIP) or _brand(link) or "glassdoor" in url:
        return False
    return any(w in text for w in FIT_WORDS[kind])


def _source_kind(link: dict) -> str:
    url, text = link["url"].lower(), f"{link.get('title', '')} {link.get('description', '')}".lower()
    if "verein" in text or "radlobby" in url or "lastenrad" in text:
        return "Verein / Initiative"
    if any(b in url for b in JOB_BOARDS) or "studentenjob" in text or "nebenjob" in text:
        return "Jobbörse / Studentenjobs"
    if "kurier" in text or "bote" in text:
        return "Kurierdienst (Partner oder Pool)"
    return "Organisation"


HOUR = r"(?:pro|/|je|per|an|in der)\s?(?:Stunde|Std\.?|h|hour)\b"
NUM = r"(\d{1,3}(?:[.,]\d{1,2})?)"


def _wage(text: str) -> str | None:
    m = re.search(NUM + r"\s?(?:€|EUR|Euro)\s?(?:brutto\s?)?" + HOUR, text, re.I) or re.search(r"(?:€|EUR)\s?" + NUM + r"\s?" + HOUR, text, re.I)
    return f"€{m.group(1)} per hour" if m else None


def _facts(text: str) -> list[str]:
    """Nur belastbare Fakten aus Inserat oder Snippet: Lohn, Bonus, Datum, Zahl offener Stellen."""
    parts = []
    if wage := _wage(text):
        parts.append(f"Lohn: {wage}")
    if bonus := re.search(r"(\d{2,4}) ?€ ?(?:Bonus|bonus)|(?:Bonus|bonus)[^.\n]{0,20}?(\d{2,4}) ?€", text):
        parts.append(f"{bonus.group(1) or bonus.group(2)} euro bonus")
    if since := re.search(r"vor \d+ (?:Tag|Tagen|Woche|Wochen|Stunden?)|\d{1,2}\.\d{1,2}\.20\d\d", text):
        parts.append(f"veröffentlicht {since.group(0)}")
    if open_ := re.search(r"(\d+) (?:offene|offen)", text):
        parts.append(f"{open_.group(1)} offen")
    if re.search(r"freie.{0,4}Dienst(?:vertrag|nehmer)|freelance", text, re.I):
        parts.append("auch freier Dienstvertrag")
    return list(dict.fromkeys(parts))


def _snippet(link: dict) -> str:
    text = f"{link.get('title', '')}. {link.get('description', '')}"
    return re.sub(r"\s+", " ", re.sub(r"[#*\[\]()!]|https?://\S+", " ", text)).strip()[:160]


def _note(link: dict, page: str = "") -> str:
    facts = _facts(f"{link.get('title', '')} {link.get('description', '')} {page}")
    return ("; ".join(facts) + ". " if facts else "") + _snippet(link)


MAX_POOLS = 10
POOL_REACH = {"uni": 3000, "schule": 200, "verein": 150, "gruppe": 300, "community": 500, "jobboerse": 2000, "firma": 15, "other": 100}
POOL_HOW = {
    "uni": "Post on the student union job board or career service, notice in the faculty",
    "schule": "Ask the careers teacher to pass it to graduates, notice on the board",
    "verein": "Ask the board to share a short post in their newsletter or group",
    "gruppe": "Post in the group after asking the admins",
    "community": "Post in the community channel, answer questions there",
    "jobboerse": "Place a listing (paid listings go to management as a decision)",
    "firma": "Call or email: subcontracting or a referral deal for their people",
    "other": "Find a contact on the site and write a short note",
}
ARTICLE = re.compile(r"/news/|/article|/blog/|/magazin|/ratgeber|tipps|tips|ratgeber|so findest du|guide to|\d+ (?:tipps|tips)", re.I)
NEWS_SITES = re.compile(r"journal|zeitung|news|blog|magazin|^kurier\.at$|kleinezeitung|meinbezirk|singaporestadt|derstandard|krone", re.I)


def _is_article(link: dict) -> bool:
    title = link.get("title", "")
    listing = re.search(r"^\d+ .*jobs?\b|stellenangebote", title, re.I)  # Jobbörsen-Listen sind keine Artikel
    return not listing and bool(ARTICLE.search(f"{link['url']} {title}") or NEWS_SITES.search(_domain(link["url"]))
                                 or re.search(r": .+, .+ und ", title))


def _pool_kind(link: dict) -> str:
    url, text = link["url"].lower(), f"{link['url']} {link.get('title', '')} {link.get('description', '')}".lower()
    head = f"{link['url']} {link.get('title', '')}".lower()  # Art aus URL und Titel, nicht aus dem Fließtext
    if re.search(r"uni-|fh-|fhjoanneum|universit|hochschule|öh\b|oeh", head):
        return "uni"
    if re.search(r"htl|schule|school|lehrling", head):
        return "schule"
    if any(b in url for b in JOB_BOARDS) or re.search(r"jobbörse|studentjob|nebenjob|jobs? in", text):
        return "jobboerse"
    if re.search(r"verein|initiative|radlobby|club|klub", text):
        return "verein"
    if re.search(r"facebook\.com/groups|whatsapp|telegram|discord|gruppe", text):
        return "gruppe"
    if re.search(r"community|forum|stammtisch", text):
        return "community"
    if re.search(r"gmbh|\bog\b|e\.u\.|kurier|bote|dienst|service|herold|firmen", text):
        return "firma"
    return "other"


def _place(link: dict, places: list[str], region: str) -> str:
    text = f"{link['url']} {link.get('title', '')} {link.get('description', '')}".lower()
    return next((p for p in places if p.lower() in text), region)


def _outreach(store: Store, place: str, region: str, name: str, fallback: str, turn: int = 0) -> tuple[str, str, int | None]:
    """Text of the running A/B test (management) for this place, else our own. Returns text, test id, variant."""
    try:
        from server.slices import management
        tests = [e for e in management.Own(store).all("experiments") if e.get("winner") is None and e.get("place") in (place, region)]
    except Exception:  # noqa: BLE001
        return fallback, "", None
    if not tests:
        return fallback, "", None
    e = tests[-1]
    i = turn % len(e["variants"])  # Varianten abwechselnd verteilen
    return e["variants"][i]["text"].replace("{name}", name), e["id"], i


async def report_pipeline(store: Store, place: str, found: int = 0, contacted: int = 0, replied: int = 0) -> None:
    """Tell the management funnel what sourcing did in a place. Costs already reach it through the activities."""
    try:
        from server.slices import management
        management.Own(store).save("pipeline", management.Pipeline(place=place, found=found, contacted=contacted, replied=replied).model_dump())
    except Exception:  # noqa: BLE001
        pass


async def report_sent(store: Store, test_id: str, variant: int | None) -> None:
    """A person marked an outreach as sent: count it for the A/B test."""
    if not test_id or variant is None:
        return
    try:
        from server.slices import management
        own = management.Own(store)
        e = next((x for x in own.all("experiments") if x["id"] == test_id), None)
        if e is None or variant >= len(e["variants"]):
            return
        e["variants"][variant]["sent"] += 1
        await management.send_batch(store, own, e, 0, demo=False)
    except Exception:  # noqa: BLE001
        pass


def report_outcome(store: Store, pool: dict | None, what: str) -> None:
    """Book a reply or a hire on the outreach text that reached this pool. One reply per message sent, however many people answer."""
    if not pool or not pool.get("test_id"):
        return
    from server.slices import management

    own = management.Own(store)
    if e := next((x for x in own.all("experiments") if x["id"] == pool["test_id"]), None):
        v = e["variants"][pool["test_variant"]]
        v[what] = v.get(what, 0) + 1
        own.save("experiments", dict(variants=e["variants"]), e["id"])


async def ensure_test(store: Store, region: str) -> None:
    """Outreach always runs as an A/B test: start one if none is running here."""
    from server.slices import management

    own = management.Own(store)
    if not any(e["place"] == region and e.get("winner") is None for e in own.all("experiments")):
        await management.new_test(store, own, region)


class Run:
    """Eine Suche für einen need. Hält gesehene URLs und angelegte Objekte."""

    def __init__(self, store: Store, need: dict, over_budget_ok: bool = False, mission: dict | None = None):
        self.store, self.need, self.over_budget_ok = store, need, over_budget_ok
        self.mission = mission or {}
        self.cap = float(self.mission.get("budget_eur") or 0)
        self.spent = 0.0
        self.seen: set[str] = set()
        self.candidates = 0
        self.competitors = 0
        self.names = {c["name"].lower() for c in store.all("candidates") if c.get("need_id") == need["id"]}
        self.competitor_names = {c["name"].lower() for c in store.all("competitors")}
        self.scraped = 0
        self.pools = 0
        self.found_at: dict[str, int] = {}
        self.pool_names = {p["name"].lower() for p in store.all("pools")} if "pools" in _kinds() else set()
        self.pool_urls = {p["url"] for p in store.all("pools")} if "pools" in _kinds() else set()

    async def charge(self, text: str, cost: float = 0) -> None:
        """Kosten aufs Dauerbudget buchen (das schreibt die activity) und sonst nur die activity schreiben.

        Reicht das Dauerbudget nicht, stoppt die Suche, außer das Management hat mehr freigegeben.
        """
        booked = await spend(self.store, self.need["region"], cost, text) if cost else None
        if booked is None or (booked is False and self.over_budget_ok):
            await _activity(self.store, text + (" (Freigabe)" if booked is False else ""), cost)
        self.spent += cost
        if booked is False and not self.over_budget_ok:
            raise OverBudget
        if self.cap and self.spent >= self.cap:
            raise MissionBudget

    def _known(self, url: str) -> bool:
        url = url.rstrip("/")
        return any(url == s or url.startswith(s) or s.startswith(url) for s in self.seen) if url.startswith("http") else False

    async def call(self, name: str, args: dict) -> str:
        if name == "web_search":
            q = str(args.get("query", ""))[:200]
            try:
                links, cost = await web_search_cost(q)
            except Exception as e:  # noqa: BLE001
                await self.charge(f"Search „{q}“ failed")
                return f"Fehler: {e}"
            self.seen.update(link["url"].rstrip("/") for link in links if link["url"])
            await self.charge(f"Searched „{q}“: {len(links)} results", cost)
            return json.dumps(links, ensure_ascii=False)
        if name == "scrape":
            url = str(args.get("url", ""))
            try:
                text, cost = await scrape_cost(url)
            except Exception as e:  # noqa: BLE001
                await self.charge(f"Could not read {url[:60]}")
                return f"Fehler: {e}"
            self.seen.add(url.rstrip("/"))
            self.seen.update(u.rstrip("/") for u in re.findall(r"https?://[^\s)\]>\"']+", text))
            await self.charge(f"Read {url[:70]}", cost)
            return text[:6000] or "(leer)"
        if name == "add_pool":
            if self.pools >= MAX_POOLS:
                return "Enough pools. Finish."
            url = str(args.get("url", ""))
            if not self._known(url):
                return "Rejected: url is not in any result."
            if str(args.get("name", "")).lower() in self.pool_names or url in self.pool_urls:
                return "Already added."
            reach = args.get("reach_estimate")
            await self.add_pool(str(args.get("name", ""))[:80], url, str(args.get("kind", "other")), str(args.get("place") or self.need["region"]),
                                str(args.get("why", ""))[:300], int(reach) if isinstance(reach, (int, float)) and reach > 0 else None,
                                str(args.get("how_to_reach", ""))[:200])
            return "Added."
        if name == "add_competitor":
            if self.competitors >= MAX_COMPETITORS:
                return "Genug Konkurrenten."
            if not self._known(str(args.get("source_url", ""))):
                return "Abgelehnt: source_url kommt in keinem Ergebnis vor."
            if str(args.get("name", "")).lower() in self.competitor_names:
                return "Schon angelegt."
            body = {k: str(args.get(k, "")) for k in ("name", "region", "source_url", "note")}
            await self.store.add("competitors", body)
            self.competitor_names.add(body["name"].lower())
            self.competitors += 1
            await self.charge(f"Competitor: {body['name']} is hiring too")
            return "Angelegt."
        return f"Unbekanntes Werkzeug {name}"

    async def agent(self, extra: str = "") -> None:
        places = catchment(self.need["region"], self.need["role"], self.store)
        messages: list[dict] = [
            {"role": "system", "content": _prompt(self.need, places) + self._mission_text() + extra + "\n\n" + __import__("server.slices.suche_hirn", fromlist=["x"]).system_prompt("sourcer", self.store, self.need["region"], self.need["role"])},
            {"role": "user", "content": "Starte die Suche."},
        ]
        from server.slices import suche_llm

        steps = suche_llm.max_steps(MAX_STEPS)
        if True:
            for step in range(steps):
                data = await suche_llm.complete(messages, tools=TOOLS, store=self.store, label=f"Sourcer step {step + 1}", timeout=90)
                if data is None:
                    raise RuntimeError("Grok gave no answer")
                cost = suche_llm.cost_of(data)
                msg = data["choices"][0]["message"]
                calls = msg.get("tool_calls") or []
                await self.charge(f"Grok planned step {step + 1}: {len(calls)} actions", cost)
                messages.append({k: v for k, v in msg.items() if k in ("role", "content", "tool_calls")})
                if not calls:
                    break
                done = False
                results = await asyncio.gather(*(self._run_call(c) for c in calls))
                for c, result in zip(calls, results, strict=True):
                    messages.append({"role": "tool", "tool_call_id": c["id"], "content": result})
                    done = done or c["function"]["name"] == "finish"
                if done:
                    break

    def _mission_text(self) -> str:
        m = self.mission
        if not m:
            return ""
        return f"\n\nMission vom Chef-Agent: {m.get('goal', '')}\n{m.get('instructions', '')}\nBudget dieser Mission: {m.get('budget_eur', 'offen')} €."

    async def rules(self, competitors_only: bool = False) -> None:
        """Ohne Grok: feste Suchanfragen je Rolle über Olostep, Treffer nach Regeln einordnen, URLs prüfen."""
        need, kind = self.need, role_kind(self.need["role"])
        region, role = need["region"], need["role"]
        cand_q, comp_q = QUERIES[kind]
        cand_q = [] if competitors_only else [q.format(region=region, role=role) for q in cand_q]
        comp_q = [q.format(region=region, role=role) for q in comp_q]
        extra = [q for q in (self.mission.get("queries") or []) if isinstance(q, str)][:3]
        hits: list[tuple[str, str, dict]] = []
        for side, queries in (("cand", cand_q + extra), ("comp", comp_q)):
            for q in queries:
                try:
                    links, cost = await web_search_cost(q)
                except Exception as e:  # noqa: BLE001
                    await self.charge(f"Search „{q}“ failed ({type(e).__name__})")
                    continue
                await self.charge(f"Searched „{q}“ (rules, no Grok): {len(links)} results", cost)
                hits += [(side, q, link) for link in links if link.get("url")]
        seen_domains: set[str] = set()
        comps = [(q, link) for side, q, link in hits if _is_competitor(link, region)]
        cands = [(q, link) for side, q, link in hits if side == "cand" and _is_candidate_source(link, kind)]
        for q, link in comps:
            if self.competitors >= MAX_COMPETITORS:
                break
            name = _brand(link) or _employer(link) or _title(link)
            if name.lower() in self.competitor_names or not await url_ok(link["url"]):
                continue
            page = ""
            if not _wage(_note(link)) and self.scraped < MAX_RULE_SCRAPES:
                try:
                    page, cost = await scrape_cost(link["url"])
                    self.scraped += 1
                    await self.charge(f"Read {link['url'][:70]}", cost)
                except Exception:  # noqa: BLE001
                    pass
            note = _note(link, page)
            await self.store.add("competitors", dict(name=name, region=region, source_url=link["url"], note=note))
            self.competitor_names.add(name.lower())
            self.competitors += 1
            await self.charge(f"Competitor: {name} is hiring too ({_domain(link['url'])})")
        places = catchment(region, role, self.store)
        for q, link in cands:
            if self.pools >= MAX_POOLS:
                break
            domain = _domain(link["url"])
            if domain in seen_domains:
                continue
            if _is_article(link):  # advice or news: not a pool, but a market hint
                seen_domains.add(domain)
                if "signals" in _kinds() and link["url"] not in self.pool_urls:
                    await self.store.add("signals", dict(source=f"Olostep: {domain}", kind="market", region=region, role=role,
                                                         metric="article", url=link["url"], note=_snippet(link)))
                    self.pool_urls.add(link["url"])
                    await self.charge(f"Saved as market hint, not a pool: {_title(link)} ({domain})")
                continue
            name = _title(link)
            if re.search(r"\((?:f/m/d|m/w/d|w/m/d|m/f/d|w/m/x)\)", link.get("title", ""), re.I):  # einzelne Stellenanzeige, kein Pool
                continue
            if name.lower() in self.pool_names or link["url"] in self.pool_urls or not await url_ok(link["url"]):
                continue
            seen_domains.add(domain)
            await self.add_pool(name, link["url"], _pool_kind(link), _place(link, places, region),
                                f"Found for „{q}“: {(link.get('description') or '').strip()[:160]}")

    async def add_pool(self, name: str, url: str, kind: str, place: str, why: str, reach: int | None = None, how: str = "") -> None:
        need, region = self.need, self.need["region"]
        kind = kind if kind in POOL_REACH else "other"
        try:  # management's source rules: blocked places are not added
            from server.slices import suche_sources
            rule = suche_sources.apply(self.store, "pools", dict(name=name, url=url, kind=kind, region=region, role=need["role"]))
        except ImportError:
            rule = {"blocked": False}
        if rule["blocked"]:
            await self.charge(f"Skipped place {name}: blocked by management ({rule['rule'].get('reason') or rule['rule']['pattern']})")
            return
        own = (f"Hallo, wir suchen ab {need['start'][:7]} Leute als {need['role']} in {region}. "
               "Dürft ihr unser Angebot weitergeben oder dürfen wir es kurz vorstellen? Bezahlung und Zeiten flexibel, gern auch abends und am Wochenende.")
        message, test_id, variant = _outreach(self.store, place, region, name, own, self.pools)
        await self.store.add("pools", dict(name=name, url=url, kind=kind, region=region, place=place, reach_estimate=reach or POOL_REACH[kind],
                                           how_to_reach=how or POOL_HOW[kind], why=why, message=message, test_id=test_id, test_variant=variant,
                                           need_id=need["id"], status="found"))
        self.pool_names.add(name.lower())
        self.pool_urls.add(url)
        self.pools += 1
        self.found_at[place] = self.found_at.get(place, 0) + 1
        await self.charge(f"Talent pool: {name} ({kind}, {place}, reach ~{reach or POOL_REACH[kind]})")

    async def _run_call(self, c: dict) -> str:
        name = c["function"]["name"]
        try:
            args = json.loads(c["function"].get("arguments") or "{}")
        except json.JSONDecodeError:
            return "Fehler: Argumente kein JSON"
        if name == "finish":
            return "ok"
        return await self.call(name, args)

    async def fixtures(self, why: str, demo_cost: float = 0) -> None:
        """Demo-Daten für Singapore. demo_cost: geschätzte Kosten einer echten Suche, damit das Dauerbudget sich auch in der Demo bewegt."""
        from server.slices import suche_fixtures
        data = suche_fixtures.pick(self.need.get("region", ""), self.need.get("role", ""))
        await self.charge(f"Demo search in job boards and groups ({why})", demo_cost)
        if self.candidates == 0:
            for c in data["candidates"][:MAX_CANDIDATES]:
                if c["name"].lower() in self.names:
                    continue
                await asyncio.sleep(DEMO_PAUSE)
                await self.store.add("candidates", {**c, "need_id": self.need["id"], "stage": "found"})
                await self.charge(f"Found: {c['name']}, {c['role']} ({c['region']})")
                self.names.add(c["name"].lower())
                self.candidates += 1
        if self.competitors == 0:
            for c in data["competitors"][:MAX_COMPETITORS]:
                if c["name"].lower() in self.competitor_names:
                    continue
                await asyncio.sleep(DEMO_PAUSE)
                await self.store.add("competitors", c)
                await self.charge(f"Competitor: {c['name']} is hiring too")
                self.competitor_names.add(c["name"].lower())
                self.competitors += 1


def open_ad_question(store: Store, region: str) -> dict | None:
    """Eine offene Frage zu einer bezahlten Stellenanzeige für die Region, egal wer gefragt hat (Sourcing, Kanäle, Demo)."""
    r = region.lower()
    for d in store.all("decisions"):
        if d.get("chosen") is not None:
            continue
        about_ad = d.get("topic") == "Stellenanzeige" or re.search(r"job ad|stellenanzeige", d.get("question", ""), re.I)
        need = store.get("needs", d.get("need_id") or "") or {}
        if about_ad and (need.get("region", "").lower() == r or r in d.get("question", "").lower()):
            return d
    return None


async def ask(store: Store, need: dict, what: str) -> None:
    """Legt eine decision kind=budget an, außer es wartet schon eine gleiche für diesen need."""
    if what == "more":
        if budget_question_open(store, need["region"]):
            return
        question = f"{MORE_QUESTION} {need['region']} is used up. Keep searching?"
        reason = "Sourcing spent this month's budget for the region and paused."
        options = [
            dict(label="Keep searching", cost_eur=MORE_EUR, weeks=1, detail="One more round of live web search"),
            dict(label="Wait for next month", cost_eur=0, weeks=4, detail="Sourcing resumes with the new monthly budget"),
        ]
    else:
        if open_ad_question(store, need["region"]):  # Kanäle oder Demo fragen schon
            return
        if any(d["asked_by"] == "Forecast" and d["kind"] == "budget" and d.get("need_id") == need["id"] for d in store.all("decisions")):
            return  # die Budgetfrage der Prognose enthält schon die bezahlten Kanäle
        question = f"{AD_QUESTION} {need['role']} in {need['region']}?"
        reason = "Direct outreach through pools alone probably won't cover the need. An ad reaches people who are actively looking."
        options = [
            dict(label="Place the ad", cost_eur=AD_EUR, weeks=4, detail="JobStreet, 30 days, sourcing writes the text"),
            dict(label="Only direct outreach", cost_eur=0, weeks=8, detail="No ad, takes longer"),
        ]
    if any(d["question"] == question and d["chosen"] is None and d.get("need_id") == need["id"] for d in store.all("decisions")):
        return
    from server.slices import entscheiden

    # Anzeige = echtes Geld nach außen, nie per Mandat; Weitersuchen = Dauerbudget aufstocken, empfohlen
    saved = await entscheiden.ask(store, entscheiden.Ask(
        asked_by="suche", topic="job ad" if what == "ad" else "standing budget", need_id=need["id"], question=question, reason=reason,
        options=options, recommended=1 if what == "ad" else 0, reversible=what != "ad"))
    if saved["chosen"] is None:
        await _activity(store, f"Asked management: {question}")


async def run(store: Store, need_id: str, over_budget_ok: bool = False, mission: dict | None = None) -> None:
    """Sucht Leute und Konkurrenz für einen need. mission (optional, vom Chef-Agent): goal, instructions, budget_eur, queries."""
    need = store.get("needs", need_id)
    if need is None or need_id in running:
        return
    running.add(need_id)
    job = Run(store, need, over_budget_ok, mission)
    try:
        await _activity(store, f"Search started: {need['role']} in {need['region']}" + (f" (Mission: {mission.get('goal', '')[:60]})" if mission else ""))
        await ensure_test(store, need["region"])
        try:
            if _grok_ok() and _env("OLOSTEP_API_KEY"):
                try:
                    await job.agent()
                except (OverBudget, MissionBudget):
                    raise
                except Exception as e:  # noqa: BLE001
                    await _activity(store, f"Agent stopped ({type(e).__name__}), continuing with rules")
                    await job.rules()
            elif _env("OLOSTEP_API_KEY"):
                await job.rules()
            if job.candidates == 0 and job.competitors == 0 and role_kind(need["role"]) == "technik":
                await job.fixtures("stored data" if not _env("OLOSTEP_API_KEY") else "no live results, stored data", 0 if _env("OLOSTEP_API_KEY") else DEMO_EUR)
        except MissionBudget:
            await _activity(store, f"Search ended: mission budget (€{job.cap:.2f}) used up")
        except OverBudget:
            await _activity(store, f"Search paused: monthly budget for {need['region']} is used up")
            await ask(store, need, "more")
            return
        people = sum(c.get("need_id") == need["id"] for c in store.all("candidates"))
        pools = [p for p in store.all("pools") if p.get("need_id") == need["id"]] if "pools" in _kinds() else []
        reach = sum(p["reach_estimate"] for p in pools)
        await _activity(store, f"Search done: {job.pools} new talent pools (reach ~{reach} people in total), {job.candidates} new people, "
                               f"{job.competitors} new competitors, €{job.spent:.2f}")
        for place, n in job.found_at.items():  # nur Pools, Personen zählt der Trichter selbst
            await report_pipeline(store, place, found=n)
        if people + len(pools) < 2 * (need["required"] - need["available"]) and not mission:
            await ask(store, need, "ad")
    finally:
        running.discard(need_id)


def start(store: Store, need_id: str, over_budget_ok: bool = False, mission: dict | None = None) -> None:
    task = asyncio.create_task(run(store, need_id, over_budget_ok, mission))
    store.running.add(task)
    task.add_done_callback(store.running.discard)


async def update_competitors(store: Store, need: dict, mission: dict | None = None) -> int:
    """Nur Konkurrenz auffrischen: neue Stellenanzeigen für dieselbe Rolle in der Region. Gibt die Zahl neuer Einträge zurück."""
    job = Run(store, need, mission=mission)
    try:
        if _grok_ok() and _env("OLOSTEP_API_KEY"):
            await job.agent("\n\nDiese Runde NUR Konkurrenz: suche aktuelle Stellenanzeigen und lege nur add_competitor an, keine Kandidaten. Höchstens 3 Runden.")
        elif _env("OLOSTEP_API_KEY"):
            await job.rules(competitors_only=True)
        else:
            await job.charge(f"Checked competitors in {need['region']}: no new ads", 0.05)
    except OverBudget:
        raise
    except MissionBudget:
        pass
    except Exception as e:  # noqa: BLE001
        await _activity(store, f"Competitor search stopped: {type(e).__name__}")
    return job.competitors


# --- Rückmeldungen aus Pools, Bewerbungen, Einladen -------------------------------------------

POOL_CHANNEL = {"uni": "oeh-boerse", "schule": "plakat-uni", "verein": "vereine", "gruppe": "fb-gruppen", "community": "fb-gruppen",
                "jobboerse": "willhaben", "firma": "empfehlung", "other": "karriereseite"}
# Anteil der erreichten Leute, der sich meldet, je Art (grobe Erfahrungswerte; mal Fit des Kanals für die Rolle)
REPLY_RATE = {"uni": 0.002, "schule": 0.01, "verein": 0.02, "gruppe": 0.004, "community": 0.004, "jobboerse": 0.001, "firma": 0.15, "other": 0.01}
SIM_TAG = "Simulated reply"
POOL_KIND_LABEL = {"uni": "university", "verein": "club", "gruppe": "group", "firma": "company", "jobboerse": "job board",
                   "schule": "school", "community": "community", "other": "other"}
APP_TAG = "Application"
ours: set[str] = set()  # candidates aus Rückmeldungen und Bewerbungen, die wir bei „einladen“ selbst einladen


def _reply_delay() -> float:
    lo, _, hi = os.environ.get("SUCHE_REPLY_DELAY_S", "20-60").partition("-")
    try:
        return random.uniform(float(lo), float(hi or lo))
    except ValueError:
        return random.uniform(20, 60)


def _channel_fit(pool: dict, role: str) -> float:
    try:
        catalog = json.loads((DATA.parent / "channels" / "catalog.json").read_text())["channels"]
        ch = next((c for c in catalog if c["key"] == POOL_CHANNEL.get(pool["kind"], "karriereseite")), None)
        key = {"rider": "rider", "zustellung": "zusteller", "technik": "monteur"}[role_kind(role)]
        return float((ch or {}).get("fit", {}).get(key, 0.5))
    except Exception:  # noqa: BLE001
        return 0.5


def _people_for(region: str, role: str) -> list[dict]:
    """Personen (Initialen) aus den Demo-Fällen; Organisationen bleiben draußen."""
    people = []
    try:
        from server.slices import suche_fixtures

        people = suche_fixtures.pick(region, role).get("candidates", [])
    except Exception:  # noqa: BLE001
        pass
    people = [p for p in people if re.fullmatch(r"[A-ZÄÖÜ]\. ?[A-ZÄÖÜ]\.", p.get("name", ""))]
    letters = "ABCDEFGHJKLMNPRSTVWZ"
    while len(people) < 6:
        people.append(dict(name=f"{random.choice(letters)}. {random.choice(letters)}.", role=role, region=region, why=""))
    return people


# Antworttexte: je Person ein Plan (gut, mittel, schlecht), dann Grok oder Vorlage. Ziel grob 30 % einladen, 40 % prüfen, 30 % verwerfen.
PLAN_WEIGHTS = (("good", 0.33), ("medium", 0.42), ("bad", 0.25))
RIDER = {
    "bike": ["I have my own bike", "I ride an e-bike", "my bike is in good shape", "I have an e-bike with two batteries"],
    "phone": ["a smartphone with enough data", "a smartphone, of course", "a smartphone with a holder on the handlebar"],
    "permit": ["I have a work permit", "I am allowed to work here", "my work permit is valid"],
    "evening": ["I have time on evenings and weekends", "I am free on weekends and after 5 pm on weekdays", "evenings and weekends suit me best"],
    "lang": ["I speak fluent English", "English is my first language", "I speak good English"],
    "area": ["I know the area well, I live in {district}", "I live in {district} and know the area", "I know the area, I grew up in {district}"],
    "start": ["I could start in mid-January.", "I am available from January.", "I could start next week."],
    "exp": ["Last summer I worked for a delivery service.", "I used to be a courier.", ""],
    "hello": ["Hello!", "Hi,", "Hey,", "Hi all,", ""],
    "bye": ["Best wishes", "Thanks", "Thanks, talk soon", "Looking forward to your answer", ""],
}
BAD = [
    ("Sorry, I have no bike, but I could borrow one. I have a smartphone.", None),
    ("I am very interested, but I can work mornings only, I have classes in the afternoon and evening. I have a bike.", None),
    ("Sounds great! I live in Johor Bahru but could come to Singapore on weekends. I ride an e-bike.", "Johor Bahru"),
    ("I would love to start, but I have no work permit yet, I have applied for it. I have an e-bike and a smartphone.", None),
]
COPY_PASTE = ("Dear Sir or Madam, I hereby apply for the advertised position. I am flexible, resilient and a team player. "
              "I have a bike and a smartphone, and a work permit as well. Yours faithfully")


def _plan() -> str:
    r, acc = random.random(), 0.0
    for name, w in PLAN_WEIGHTS:
        acc += w
        if r < acc:
            return name
    return "medium"


def _template_reply(plan: str, kind: str, district: str, profile: dict | None) -> tuple[str, str | None]:
    """Antworttext auf Englisch, 2-4 Sätze. Gibt Text und ggf. abweichenden Wohnort zurück."""
    pick = lambda k: random.choice(RIDER[k]).format(district=district)  # noqa: E731
    if kind == "rider":
        if plan == "bad":
            return random.choice(BAD)
        if plan == "medium":  # Muss-Punkte ja, aber nichts darüber hinaus: ein Mensch soll nachfragen
            if random.random() < 0.25:
                return COPY_PASTE, None
            body = f"{pick('bike')}, {pick('phone')} and {pick('permit')}."
            return " ".join(x for x in [pick("hello"), body, random.choice(["What do you pay per hour?", "Just get in touch.", "How does it work?", ""]), pick("bye")] if x), None
        nice = random.sample([pick("evening"), pick("lang"), pick("area")], 2)
        body = f"{pick('bike')}, {pick('phone')} and {pick('permit')}. " + " ".join(n[:1].upper() + n[1:] + "." for n in nice)
        return " ".join(x for x in [pick("hello"), body, pick("bye")] if x), None
    # andere Rollen: aus dem Profil bauen
    reqs, nice = (profile or {}).get("requirements", []), (profile or {}).get("nice_to_have", [])
    flags = (profile or {}).get("red_flags", [])
    if plan == "bad" and flags:
        return f"Hi, I am interested. To be honest: {random.choice(flags)}. {reqs[0] if reqs else ''} is fine though.".strip(), None
    use = reqs if plan == "good" else reqs[: max(1, len(reqs) // 2)]
    extra = random.sample(nice, min(len(nice), 1 if plan == "good" else 0)) if nice else []
    return f"Hi, thanks for your message. About me: {', '.join(use + extra)}. I have time from January.", None


def _plan_ok(text: str, plan: str, profile: dict | None) -> bool:
    """Grok-Text muss zum Plan passen: gut nennt Rad, Smartphone und Arbeitserlaubnis; schlecht enthält ein Warnzeichen."""
    t = text.lower()
    if plan == "good":
        return all(w in t for w in ("bike", "smartphone", "permit"))
    if plan == "bad":
        return any(f.lower() in t for f in (profile or {}).get("red_flags", [])) or "johor" in t
    return 40 <= len(text) <= 600


async def _grok_reply(plan: str, district: str, role: str, profile: dict | None) -> str | None:
    from server.slices import suche_llm

    if not suche_llm.available():
        return None
    goal = {"good": "nennt eigenes Fahrrad oder E-Bike, Smartphone, work permit und 1-2 von: abends/Wochenende, Englisch, Ortskenntnis",
            "medium": "nennt nur Fahrrad/E-Bike und Smartphone, sonst vage",
            "bad": f"enthält wörtlich eines dieser Warnzeichen: {', '.join((profile or {}).get('red_flags', ['kein Fahrrad']))}"}[plan]
    try:
        text = await suche_llm.chat("Schreib eine kurze, echte Antwort (WhatsApp oder Mail) einer Person auf eine Job-Anfrage. "
                                    "Englisch, 2-4 Sätze, locker, keine Emojis-Flut, keine Namen. Nur der Text.",
                                    f"Job: {role}, Wohnbezirk: {district}. Die Antwort {goal}.", timeout=45)
        text = (text or "").strip().strip('"')
        return text if text and _plan_ok(text, plan, profile) else None
    except Exception:  # noqa: BLE001
        return None


async def reply_text(store: Store, role: str, district: str) -> tuple[str, str | None]:
    profile = None
    try:
        from server.slices import suche_brain

        profile = suche_brain.profile_for(store, role)
    except Exception:  # noqa: BLE001
        pass
    plan = _plan()
    text = await _grok_reply(plan, district, role, profile) if role_kind(role) == "rider" else None
    if text:
        return text, "Johor Bahru" if plan == "bad" and "johor" in text.lower() else None
    return _template_reply(plan, role_kind(role), district, profile)


async def simulate_replies(store: Store, pool: dict) -> None:
    """Nach dem Kontakt melden sich ein paar Leute aus dem Pool. Simuliert, solange es keinen echten Eingang gibt."""
    await asyncio.sleep(_reply_delay())
    need = store.get("needs", pool.get("need_id") or "") or next((n for n in store.all("needs") if n["region"] == pool.get("region")), None)
    role = need["role"] if need else "Rider"
    expected = pool.get("reach_estimate", 0) * REPLY_RATE.get(pool.get("kind", "other"), 0.01) * _channel_fit(pool, role)
    n = max(0, min(5, round(expected * random.uniform(0.6, 1.4))))
    if n == 0 and random.random() < 0.6:
        n = 1
    if n == 0:
        await _activity(store, f"No replies yet from {pool['name']} ({SIM_TAG.lower()}s, no real inbox yet)")
        return
    taken = {c["name"] for c in store.all("candidates") if c.get("need_id") == (need or {}).get("id")}
    people = [p for p in _people_for(pool.get("region", ""), role) if p["name"] not in taken]
    random.shuffle(people)
    n = min(n, len(people))
    kind_label = {"rider": "Rider", "zustellung": "Driver", "technik": "Installer"}[role_kind(role)]
    for p in people[:n]:
        district = p.get("region") or pool.get("place") or pool.get("region", "")
        text, moved = await reply_text(store, role, district.split("-")[-1].strip() if "-" in district else district)
        # Poolname bleibt aus den Feldern, die der Prüfer liest (sonst zählt z. B. „Fahrradbotendienst“ als Beleg für ein Fahrrad)
        c = await store.add("candidates", dict(
            name=p["name"], role=kind_label, region=moved or district,
            source=f"{SIM_TAG} via {POOL_KIND_LABEL.get(pool.get('kind', 'other'), 'pool')} pool", source_url=f"{pool['url']}#pool={pool['id']}",
            why=f"„{text}“ ({SIM_TAG.lower()}, no real inbox yet)",
            message="", need_id=(need or {}).get("id"), stage="found"))
        ours.add(c["id"])
    report_outcome(store, pool, "replies")
    await report_pipeline(store, pool.get("place") or pool.get("region", ""), replied=1)  # ein Pool hat geantwortet, wie contacted=1 je Pool
    await _activity(store, f"{n} {'person' if n == 1 else 'people'} replied from {pool['name']} ({SIM_TAG.lower()}, no real inbox yet)")
    if pool.get("status") == "contacted":
        await store.update("pools", pool["id"], {"status": "active"})


class Application(BaseModel):
    name: str
    contact: str = ""
    role: str = ""
    region: str = ""
    text: str = ""
    source: str = "Own careers page"
    need_id: str | None = None
    other_jobs: bool = False


def current_need(store: Store, need_id: str = "") -> dict | None:
    """The need an applicant applies for: the given one, else the newest that still misses people."""
    needs = store.all("needs")
    return store.get("needs", need_id) if need_id else next((n for n in reversed(needs) if n["required"] > n["available"]), needs[-1] if needs else None)


def job(store: Store, need_id: str = "") -> dict:
    """What the public application page shows: role, place, pay, shifts, benefits, from need, profile and company."""
    from server.slices.suche_brain import company_for, profile_for
    need = current_need(store, need_id)
    if need is None:
        raise HTTPException(404, "no open job")
    profile = profile_for(store, need["role"])
    company = company_for(store, profile) or {}
    name = company.get("name", "")
    return dict(need_id=need["id"], role=need["role"], title=need["role"], region=need["region"], start=need["start"], open=max(0, need["required"] - need["available"]),
                company=name.replace(" (Demo)", ""), invented=name.startswith(("Flinkbox", "Sonnenwerk")) or name.endswith("(Demo)"), wage=company.get("wage_range", ""), shifts=company.get("offer", ""),
                benefits=company.get("benefits", []), culture=company.get("culture", ""),
                requirements=[dict(key=r, label=r) for r in (profile or {}).get("requirements", [])],
                vehicle=(profile or {}).get("catchment_mode", "car"))


AD_WORDS: dict[str, dict[str, str]] = json.loads((Path(__file__).parents[2] / "data/profiles/ad_words.json").read_text())


async def in_language(store: Store, ad: dict, lang: str) -> dict:
    """The ad in the candidate's language. Known lines come from ad_words.json, Grok translates the rest once; without Grok they stay as written."""
    words = AD_WORDS.setdefault(lang, {})
    lines = [ad["title"], ad["wage"], ad["shifts"], ad["culture"], *ad["benefits"], *(r["label"] for r in ad["requirements"])]
    missing = [x for x in dict.fromkeys(lines) if x and x not in words]
    if lang == "de" and missing:
        from server.slices import suche_llm
        try:
            got = await suche_llm.chat_json("Translate each line of a job ad into natural Austrian German, informal du, gender-neutral job titles with a colon. "
                                            'Keep every number and fact, add nothing. JSON only: {"lines": ["..."]}, same order and count.',
                                            json.dumps(missing, ensure_ascii=False), timeout=15, store=store, label="job ad in German")
            if got and len(got.get("lines", [])) == len(missing):
                words.update(zip(missing, map(str, got["lines"])))
        except Exception as e:  # noqa: BLE001
            print(f"[suche_sourcing] job ad in German: {e}")
    say = lambda x: words.get(x, x)  # noqa: E731
    return {**ad, **{k: say(ad[k]) for k in ("title", "wage", "shifts", "culture")}, "benefits": [say(x) for x in ad["benefits"]],
            "requirements": [{**r, "label": say(r["label"])} for r in ad["requirements"]]}


def application_state(store: Store, candidate_id: str) -> dict:
    """All a candidate may know about their own application: where it stands, and the interview to open. No score, flag or reason leaves the team's side."""
    c = store.get("candidates", candidate_id)
    if c is None or not c["source"].startswith(APP_TAG):
        raise HTTPException(404, "no such application")
    interview = next((i for i in store.all("interviews") if i["candidate_id"] == candidate_id), None)
    verdict = next((a for a in store.all("assessments") if a["target_id"] == candidate_id), None)
    state = "checking"
    if c["stage"] in ("hired", "rejected", "interviewed"):
        state = {"rejected": "no"}.get(c["stage"], c["stage"])
    elif interview and interview["status"] == "done":
        state = "interviewed"
    elif c["stage"] == "invited":
        state = "invited" if interview else "checking"
    elif verdict and verdict["next_action"] == "verwerfen":
        # a second application of the same person is dropped as a duplicate, which is no answer to the first
        state = "known" if any(f["flag"] == "duplikat" for f in verdict["red_flags"]) else "no"
    elif verdict and verdict["next_action"] in ("pruefen", "behalten"):
        state = "review"
    return dict(id=candidate_id, state=state, interview_id=interview["id"] if interview and state == "invited" else "")


async def apply(store: Store, body: Application) -> dict:
    need = store.get("needs", body.need_id or "") or next(
        (n for n in store.all("needs") if (not body.region or n["region"].lower() in body.region.lower()) and n["required"] > n["available"]), None)
    contact = body.contact.strip()
    url = contact if contact.startswith("http") else f"mailto:{contact}" if "@" in contact else (f"tel:{contact}" if contact else "")
    c = await store.add("candidates", dict(
        name=body.name.strip()[:80], role=body.role or (need or {}).get("role", ""), region=body.region or (need or {}).get("region", ""),
        source=f"{APP_TAG}: {body.source}", source_url=url, why=(body.text.strip()[:600] or "Applied without a text") + (" (May be contacted for other jobs.)" if body.other_jobs else ""),
        message="", need_id=(need or {}).get("id"), stage="found"))
    ours.add(c["id"])
    await _activity(store, f"New application from {c['name']} via {body.source}; the checker looks at it now")
    return c


class RunBody(BaseModel):
    need_id: str
    mission: dict | None = None


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.post("/run", operation_id="suche_run", description="Start the search for people and competitors for a need.")
    async def run_search(body: RunBody) -> dict:
        if store.get("needs", body.need_id) is None:
            raise HTTPException(404, "need gibt es nicht")
        start(store, body.need_id, mission=body.mission)
        return {"started": True, "need_id": body.need_id}

    @api.post("/inbound/application", operation_id="suche_application",
              description="A real application (name, contact, role, region, free text or CV text, source). Becomes a candidate; the reviewer "
                          "scores it and, if the verdict is invite, it moves to invited and the interview starts.")
    async def application(body: Application) -> dict:
        return application_state(store, (await apply(store, body))["id"])

    @api.get("/inbound/application/{candidate_id}", operation_id="suche_application_state",
             description="Where one application stands, for the candidate: checking, review, invited, interviewed, hired, no or known (applied before).")
    async def application_info(candidate_id: str) -> dict:
        return application_state(store, candidate_id)

    @api.get("/inbound/lan", operation_id="suche_lan", description="This laptop's address in the local network, so a phone can open the application page.")
    async def lan() -> dict:
        import socket
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
                s.connect(("10.255.255.255", 1))
                ip = s.getsockname()[0]
        except OSError:
            ip = ""
        return {"ip": ip, "public": (os.getenv("PUBLIC_BASE_URL") or "").rstrip("/")}

    @api.get("/inbound/job", operation_id="suche_job", description="The open job for the public application page: role, place, pay, shifts, benefits, in English or German.")
    async def job_info(need_id: str = "", lang: Literal["en", "de"] = "en") -> dict:
        return await in_language(store, job(store, need_id), lang)

    @api.get("/status", operation_id="suche_status", description="Welche needs gerade gesucht werden.")
    async def status() -> dict:
        return {"running": sorted(running)}

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        if kind == "assessments" and item.get("target_kind") == "candidates" and item.get("next_action") == "einladen":
            c = store.get("candidates", item.get("target_id", ""))
            mine = c and (c["id"] in ours or c.get("source", "").startswith((SIM_TAG, APP_TAG, "Talent memory")))
            if mine and c["stage"] == "found" and ("invite", c["id"]) not in handled_pairs:
                handled_pairs.add(("invite", c["id"]))
                await store.update("candidates", c["id"], {"stage": "invited"})
                await _activity(store, f"Invited {c['name']} to the interview: the checker says invite (fit {item.get('fit')}, trust {item.get('trust')})")
            return
        if kind == "candidates" and item["stage"] == "hired" and "#pool=" in item["source_url"] and ("hired", item["id"]) not in handled_pairs:
            handled_pairs.add(("hired", item["id"]))
            report_outcome(store, store.get("pools", item["source_url"].rpartition("#pool=")[2]), "hires")
            return
        if kind == "pools" and item.get("status") == "contacted" and item["id"] not in sent:
            sent.add(item["id"])
            if "PYTEST_CURRENT_TEST" not in os.environ:
                task = asyncio.create_task(simulate_replies(store, item))
                store.running.add(task)
                task.add_done_callback(store.running.discard)
            await report_sent(store, item.get("test_id", ""), item.get("test_variant"))
            await report_pipeline(store, item.get("place") or item.get("region", ""), contacted=1)
            await _activity(store, f"Contacted talent pool {item['name']}" + (" (counted for the A/B test)" if item.get("test_id") else ""))
            return
        if kind != "decisions" or item.get("kind") not in ("budget", "other") or item.get("chosen") is None:
            return
        if item.get("kind") == "other" and own_kind(item.get("question", "")) is None:
            return
        if "PYTEST_CURRENT_TEST" in os.environ:  # Tests sollen keine Suche (und keine Kosten) auslösen
            return
        if item["id"] in handled or not item.get("need_id"):
            return
        handled.add(item["id"])
        what = own_kind(item["question"])
        if what is None:
            start(store, item["need_id"])
            return
        option = item["options"][item["chosen"]]
        if option["cost_eur"] == 0:
            await _activity(store, f"Management chose: {option['label']}")
        elif what == "more":
            need = store.get("needs", item["need_id"])
            await _activity(store, f"Approved: {option['label']}, €{option['cost_eur']:,} added to the monthly budget for {need['region'] if need else ''}")
            await topup(store, need["region"] if need else "", option["cost_eur"])
            for _ in range(50):  # bei Mandat kommt die Antwort, während die alte Suche noch abschließt
                if item["need_id"] not in running:
                    break
                await asyncio.sleep(0.2)
            start(store, item["need_id"])
        else:
            await _activity(store, f"Job ad approved (€{option['cost_eur']:,}). The draft is ready; nothing is published automatically.")

    return on_change
