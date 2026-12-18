"""Suche, source rules: management tells the agents which sources and channels are preferred, come with a deal, or are blocked.

Every agent follows them: suche_channels (block out, prefer first, cost_factor on cost, deal in the reasoning), suche_sourcing
(blocked pools are not created), suche_brain (blocked source → hard red flag, preferred → trust bonus), suche_hirn briefing
(section "Source rules", takes precedence). The Search Lead proposes a block rule via entscheiden (topic "source rule") when a
source's learned trust falls below 0.3 after rejections; once approved (or covered by a mandate) the rule is active.

    from server.slices.suche_sources import apply
    r = apply(store, "channels", row)   # {"blocked", "preferred", "cost_factor", "deal", "rule"}

Endpoints under /api/suche: GET/POST /source-rules, PATCH /source-rules/{id}, POST /source-rules/from-text.
A human sentence in a DM or the team chat ("We have a deal with karriere.at, 20 % off until March") becomes a rule too.
"""

import re

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server.models import SourceRule
from server.store import Store

TOPIC = "source rule"
LEAD = "Search Lead"
TRUST_FLOOR = 0.3
MIN_BAD = 3

TRIGGER = re.compile(r"\b(deal|discount|rabatt|% ?off|prefer|bevorzug|block|ban|never use|don'?t use|do not use|avoid|stop using|nicht mehr|verbiet|sperr)", re.I)
DOMAIN = re.compile(r"\b([a-z0-9-]+\.(?:at|com|de|net|org|eu|io|ch))\b", re.I)


def _text(item: dict) -> str:
    keys = ("key", "name", "url", "source", "source_url", "kind", "group", "pattern")
    return " ".join(str(item.get(k) or "") for k in keys).lower()


def _norm(s: str) -> str:
    return re.sub(r"^https?://(www\.)?", "", s.strip().lower()).rstrip("/")


def matches(rule: dict, item: dict) -> bool:
    pat = _norm(rule.get("pattern", ""))
    if not pat:
        return False
    text = _text(item)
    hit = pat in text or pat.replace(".", "-") in text or pat.replace("-", ".") in text
    if not hit:
        return False
    for f in ("region", "role"):
        want = (rule.get(f) or "").lower()
        if want and item.get(f) and want not in str(item[f]).lower():
            return False
    return True


def active_rules(store: Store) -> list[dict]:
    return [r for r in store.all("source_rules") if r.get("active")]


def apply(store: Store, item_kind: str, item: dict) -> dict:
    """What the active rules say about one item (channel, pool, candidate, competitor). Block beats prefer beats allow."""
    hits = [r for r in active_rules(store) if matches(r, item)]
    order = {"block": 0, "prefer": 1, "allow": 2}
    hits.sort(key=lambda r: order.get(r["kind"], 3))
    rule = hits[0] if hits else None
    factor = 1.0
    for r in hits:
        if r["kind"] != "block" and r.get("cost_factor"):
            factor = min(factor, float(r["cost_factor"]))
    return dict(blocked=bool(rule and rule["kind"] == "block"), preferred=bool(rule and rule["kind"] == "prefer"),
                cost_factor=factor, deal=next((r["deal"] for r in hits if r.get("deal")), ""), rule=rule)


def label(rule: dict) -> str:
    what = {"block": "Blocked", "prefer": "Preferred", "allow": "Allowed"}[rule["kind"]]
    extra = [x for x in (rule.get("deal"), f"cost ×{rule['cost_factor']:g}" if rule.get("cost_factor", 1) != 1 else "",
                         rule.get("region"), rule.get("role"), rule.get("reason")) if x]
    return f"{what}: {rule['pattern']}" + (f" ({'; '.join(extra)})" if extra else "")


def briefing_text(store: Store) -> str:
    rules = active_rules(store)
    if not rules:
        return ""
    return ("## Source rules (from management, take precedence over everything else)\n"
            + "\n".join(f"- {label(r)}" + (f" Evidence: {evidence_line(r)}" if evidence_line(r) else "") for r in rules) + "\n")


# ---------- Evidence ----------

NUM = re.compile(r"\d+(?:[.,]\d+)?\s?(?:%|percent|prozent)", re.I)


def _pct(a: int, b: int) -> float:
    return round(100 * a / b) if b else 0


def _today() -> str:
    from datetime import date
    return date.today().isoformat()


def own_outcomes(store: Store, pattern: str) -> list[dict]:
    """Our own results for this source: invite rate, hire rate, rejections, onboarding churn and no-shows (numbers only)."""
    probe = {"pattern": pattern}
    cands = [c for c in store.all("candidates") if matches(probe, c)]
    out = []
    if cands:
        n = len(cands)
        inv = sum(c["stage"] in ("invited", "interviewed", "hired") for c in cands)
        hired = sum(c["stage"] == "hired" for c in cands)
        rej = sum(c["stage"] == "rejected" for c in cands)
        stance = "against" if n >= 3 and rej / n > 0.5 else "for" if hired or inv / n >= 0.4 else "neutral"
        out.append(dict(type="own_outcomes", stance=stance, date=_today(),
                        claim=f"Our data: {n} people from {pattern}, {_pct(inv, n)} % invited, {_pct(hired, n)} % hired, {_pct(rej, n)} % rejected.",
                        numbers=dict(found=n, invite_rate=_pct(inv, n), hire_rate=_pct(hired, n), reject_rate=_pct(rej, n))))
    obs = [o for o in store.all("onboardings") if pattern in (o.get("source") or "").lower()]
    if obs:
        n, left = len(obs), sum(o.get("status") == "left" for o in obs)
        no_shows = sum(c.get("no_shows", 0) for o in obs for c in o.get("checkins", []))
        out.append(dict(type="own_outcomes", stance="against" if left / n >= 0.3 else "for", date=_today(),
                        claim=f"Our data: {left} of {n} hires from {pattern} left during onboarding ({_pct(left, n)} % early churn), {no_shows} no-shows.",
                        numbers=dict(hires=n, early_churn=_pct(left, n), no_shows=no_shows)))
    return out


def _source_hit(pattern: str, source: str) -> bool:
    """A rule pattern ("instagram", "karriere.at") against a source name ("Instagram Ads")."""
    p, src = pattern.lower(), source.lower()
    return bool(p) and (p in src or src in p or any(len(w) >= 4 and w in p for w in re.split(r"[^\wäöü.]+", src)))


def _demo_notes() -> dict[str, str]:
    """Where the demo talents came from (demo/talents.json), also for talents loaded before the notes existed."""
    try:
        import json
        from server import demo_assets
        return {t["name"]: t.get("notes", "") for t in demo_assets.talents()["talents"]}
    except Exception:  # noqa: BLE001
        return {}


def _talent_cases(store: Store, pattern: str, region: str) -> list[dict]:
    notes = _demo_notes()
    src = {c["id"] for c in store.all("candidates") if matches({"pattern": pattern}, c)}

    def text(t: dict) -> str:
        return " ".join(str(t.get(k) or "") for k in ("campaign", "notes", "experience", "company")) + " " + (notes.get(t["name"], "") if t.get("demo") else "")

    def hit(t: dict) -> bool:
        m = re.search(r"came via ([^.;,]+)", text(t), re.I)
        return (m and _source_hit(pattern, m[1])) or pattern in text(t).lower() or (t.get("candidate_id") in src and bool(t.get("candidate_id")))

    ts = [t for t in store.all("talents") if hit(t)]
    local = [t for t in ts if region and region.lower() in (t.get("region") or "").lower()]
    return local if len(local) >= 2 else ts


def _flinkbox(pattern: str, region: str) -> dict | None:
    """Connected company database (Flinkbox demo): hires and early leavers (within 30 days) per source and city, numbers only."""
    import sqlite3
    from server.demo_assets import COMPANY_DB as db
    if not db.exists():
        return None
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        rows = con.execute("""select source, city, count(*), sum(left_at is not null and julianday(left_at) - julianday(hired_at) <= 30)
                              from riders where hired_at is not null group by source, city""").fetchall()
        con.close()
    except sqlite3.Error:
        return None
    rows = [r for r in rows if _source_hit(pattern, r[0] or "")]
    if not rows:
        return None
    hires, early = sum(r[2] for r in rows), sum(r[3] for r in rows)
    here = [r for r in rows if region and region.lower() == (r[1] or "").lower()]
    return dict(source=rows[0][0], cities=len({r[1] for r in rows}), hires=hires, early=early,
                local=(sum(r[2] for r in here), sum(r[3] for r in here)) if here else None)


def regional_benchmark(store: Store, pattern: str, region: str = "") -> list[dict]:
    """Aggregated, anonymous results from earlier cases in the talent memory and the connected company database (numbers only, no people)."""
    out = []
    ts = _talent_cases(store, pattern, region)
    if len(ts) >= 2:
        n, cases = len(ts), len({t.get("campaign") or "?" for t in ts})
        hired = sum(t["outcome"] == "hired" for t in ts)
        bad = sum(t["outcome"] in ("rejected", "no_show", "withdrew") for t in ts)
        ns = sum(t["outcome"] == "no_show" for t in ts) + sum(t.get("no_shows", 0) for t in ts)
        where = {t.get("region") for t in ts}
        out.append(dict(type="regional_benchmark", stance="against" if bad / n > 0.5 else "for" if hired / n >= 0.25 else "neutral", date=_today(),
                        claim=f"Talent memory: {n} people via {pattern} across {cases} earlier cases ({', '.join(sorted(w for w in where if w))}): "
                              f"{_pct(hired, n)} % hired, {_pct(bad, n)} % rejected, no-show or withdrew.",
                        numbers=dict(people=n, cases=cases, hire_rate=_pct(hired, n), drop_rate=_pct(bad, n), no_shows=ns)))
    if fb := _flinkbox(pattern, region):
        rate = fb["early"] / fb["hires"]
        local = f"; {region} {_pct(fb['local'][1], fb['local'][0])} % ({fb['local'][1]} of {fb['local'][0]})" if fb["local"] and fb["local"][0] else ""
        out.append(dict(type="regional_benchmark", stance="against" if rate >= 0.25 else "for" if rate <= 0.12 else "neutral", date=_today(),
                        url="/demo-company/", quote="",
                        claim=f"Company database (Flinkbox): {fb['source']} {_pct(fb['early'], fb['hires'])} % early churn, "
                              f"{fb['early']} of {fb['hires']} riders left within 30 days across {fb['cities']} cities{local}.",
                        numbers=dict(hires=fb["hires"], early_leavers=fb["early"], early_churn=_pct(fb["early"], fb["hires"]), cities=fb["cities"])))
    return out


def competitor_evidence(store: Store, pattern: str) -> list[dict]:
    hits = [c for c in store.all("competitors") if pattern in f"{c.get('source_url', '')} {c.get('note', '')}".lower()]
    try:
        from server.slices.suche_channels import catalog
        uses = sorted({n for c in catalog() if matches({"pattern": pattern}, c) for n in c.get("competitors_use", [])})
    except Exception:  # noqa: BLE001
        uses = []
    out = []
    if hits:
        out.append(dict(type="competitor", stance="for", date=_today(), url=hits[0].get("source_url", ""), quote=hits[0].get("note", "")[:200],
                        claim=f"{len(hits)} competitors hire through {pattern}: {', '.join(c['name'] for c in hits[:3])}.",
                        numbers=dict(competitors=len(hits))))
    elif uses:
        out.append(dict(type="competitor", stance="for", date=_today(), claim=f"Competitors advertise on {pattern}: {', '.join(uses[:4])} (channel catalogue).",
                        numbers=dict(competitors=len(uses))))
    return out


def gather(store: Store, rule: dict) -> list[dict]:
    """Evidence for and against a rule from our own data, the region and competitors (no web calls)."""
    pat = _norm(rule["pattern"])
    ev = own_outcomes(store, pat) + regional_benchmark(store, pat, rule.get("region", "")) + competitor_evidence(store, pat)
    if rule.get("kind") == "block":  # for a block rule a good result is evidence against it, and vice versa
        flip = {"for": "against", "against": "for", "neutral": "neutral"}
        ev = [e | {"stance": flip[e["stance"]]} for e in ev]
    return ev


def confidence(evidence: list[dict]) -> float:
    w = {"own_outcomes": 0.35, "regional_benchmark": 0.2, "study": 0.25, "competitor": 0.1, "human": 0.1}
    score = sum(w[e["type"]] * (1 if e["stance"] == "for" else -1 if e["stance"] == "against" else 0) for e in evidence)
    return round(max(0.0, min(1.0, 0.5 + score)), 2)


async def refresh(store: Store, rule: dict) -> dict:
    """Recompute the data evidence of a rule; keeps human notes and studies."""
    kept = [e for e in rule.get("evidence", []) if e["type"] in ("human", "study")]
    ev = kept + gather(store, rule)
    return await store.update("source_rules", rule["id"], {"evidence": ev, "confidence": confidence(ev)})


async def with_evidence(store: Store, rule: dict) -> dict:
    """A human rule keeps the human's word as evidence, and the agent adds what the data says for or against it."""
    human = [dict(type="human", stance="for", date=_today(), claim=f"Set by management: {rule.get('reason') or rule.get('deal') or rule['kind']}")]
    rule = await store.update("source_rules", rule["id"], {"evidence": human + [e for e in rule.get("evidence", []) if e["type"] != "human"]})
    return await refresh(store, rule)


def evidence_line(rule: dict) -> str:
    against = [e["claim"] for e in rule.get("evidence", []) if e["stance"] == "against"]
    pro = [e["claim"] for e in rule.get("evidence", []) if e["stance"] == "for" and e["type"] != "human"]
    return " ".join(pro[:2] + (["Against: " + "; ".join(against[:2])] if against else []))


async def research(store: Store, rule: dict) -> dict:
    """Researcher (Olostep): one study or industry figure on the source. Only kept if the number is in the quote."""
    from server.slices import suche_sourcing
    from server.slices.suche_research import _quote
    q = f"{rule['pattern']} recruiting retention hire rate study {rule.get('role') or 'field service'} {rule.get('region') or 'Austria'}"
    links, cost = await suche_sourcing.web_search_cost(q)
    found = None
    for link in links[:3]:
        text = f"{link.get('title', '')}. {link.get('description', '')}"
        quote, _ = _quote(text, [rule["pattern"].split(".")[0], "retention", "turnover", "hire", "applicant", "candidate", "%"])
        if not quote or not NUM.search(quote):
            page, c = await suche_sourcing.scrape_cost(link["url"])
            cost += c
            quote, _ = _quote(page or "", [rule["pattern"].split(".")[0], "retention", "turnover", "hire"])
        if quote and NUM.search(quote):
            found = dict(type="study", stance="neutral", date=_today(), url=link["url"], quote=quote[:300],
                         claim=f"{link.get('title') or link['url']}"[:160], numbers={"value": float(NUM.search(quote)[0].split("%")[0].split()[0].replace(",", "."))})
            break
    await store.add("activities", dict(agent="suche", cost_eur=round(cost, 4),
                                       text=f"Researcher: {'study found' if found else 'no study with a number'} for source rule {rule['pattern']}"))
    if found is None:
        return rule
    ev = [e for e in rule.get("evidence", []) if e.get("url") != found["url"]] + [found]
    return await store.update("source_rules", rule["id"], {"evidence": ev, "confidence": confidence(ev)})


# ---------- From a sentence ----------

FROM_TEXT_SYSTEM = (
    "You turn one sentence from a manager into a source rule for recruiting agents. Answer only JSON: "
    '{"pattern": domain or channel name in lower case (e.g. "karriere.at", "indeed", "facebook"), "kind": "allow"|"prefer"|"block", '
    '"deal": short English deal text or "", "cost_factor": number (0.8 for 20 % off, 1 if no discount), "region": "" or city, '
    '"role": "" or role, "reason": short English reason}. A deal or discount means prefer. "Never", "stop", "ban" means block. '
    'If the sentence is not about a source or channel, answer {"pattern": ""}.'
)


def _catalog_names() -> list[tuple[str, str]]:
    try:
        from server.slices.suche_channels import catalog
        return [(c["key"], c["name"].split(" (")[0].lower()) for c in catalog()]
    except Exception:  # noqa: BLE001
        return []


def rule_from_text(text: str) -> dict | None:
    """Without Grok: domain or catalogue channel, block/prefer by keywords, percent → cost_factor, "until ..." → deal."""
    t = text.lower()
    pattern = ""
    if m := DOMAIN.search(t):
        pattern = m[1]
    else:
        for key, name in _catalog_names():
            if name in t or key.replace("-", " ") in t or key in t:
                pattern = name if "." in name else key
                break
    if not pattern:
        return None
    blocked = re.search(r"\b(block|ban|never|don'?t use|do not use|avoid|stop using|nicht mehr|verbiet|sperr)", t)
    pct = re.search(r"(\d{1,2})\s?%", t)
    factor = round(1 - int(pct[1]) / 100, 2) if pct and not blocked else 1.0
    until = re.search(r"\b(until|bis)\s+([\w .]+?)(?:[,.;!]|$)", text, re.I)
    deal = ""
    if pct and not blocked:
        deal = f"{pct[1]} % discount" + (f" until {until[2].strip()}" if until else "")
    elif "deal" in t and not blocked:
        deal = "Deal" + (f" until {until[2].strip()}" if until else "")
    return dict(pattern=pattern, kind="block" if blocked else "prefer", deal=deal, cost_factor=factor, reason=text.strip()[:200])


async def from_text(store: Store, text: str) -> tuple[dict | None, str]:
    """Grok turns the sentence into a rule, else the keyword rule. Returns (rule dict or None, how)."""
    try:
        from server.slices import suche_brain
        data, _cost = await suche_brain.grok_json(store, FROM_TEXT_SYSTEM, text, label="source rule from text")
    except Exception:  # noqa: BLE001
        data = None
    if isinstance(data, dict) and data.get("pattern"):
        try:
            rule = SourceRule(**{k: v for k, v in data.items() if k in SourceRule.model_fields and v is not None}).model_dump()
            rule["reason"] = rule["reason"] or text.strip()[:200]
            return rule, "grok"
        except Exception:  # noqa: BLE001
            pass
    return rule_from_text(text), "rules"


async def add_from_text(store: Store, text: str) -> dict | None:
    rule, how = await from_text(store, text)
    if rule is None:
        return None
    rule |= dict(by="human", active=True)
    saved = await with_evidence(store, await store.add("source_rules", rule))
    await store.add("activities", dict(agent="suche", cost_eur=0, text=f"Source rule from a sentence ({how}): {label(saved)}. {evidence_line(saved)}".strip()))
    return saved


# ---------- Agent proposals ----------


def _open_proposal(store: Store, pattern: str) -> bool:
    return any(r["pattern"] == pattern for r in store.all("source_rules"))


async def propose_blocks(store: Store) -> int:
    """Search Lead: a source whose learned trust fell below 0.3 after rejections → ask management to block it."""
    try:
        from server.slices import entscheiden, suche_brain
    except ImportError:
        return 0
    n = 0
    for src, t in suche_brain.source_table(store).items():
        bad = t["rejected"] + t["dropped"]
        if t["learned"] >= TRUST_FLOOR or bad < MIN_BAD or src == "unknown" or _open_proposal(store, src):
            continue
        ev = gather(store, dict(pattern=src, kind="block"))
        reason = f"Trust of {src} fell to {t['learned']:.2f}: {bad} of {t['found']} people rejected or dropped, {t['hired']} hired. " \
                 + " ".join(e["claim"] for e in ev if e["type"] != "own_outcomes")
        rule = await store.add("source_rules", dict(pattern=src, kind="block", reason=reason.strip()[:400], by="agent", active=False,
                                                    evidence=ev, confidence=confidence(ev)))
        d = await entscheiden.ask(store, entscheiden.Ask(
            asked_by=LEAD, topic=TOPIC, question=f"Block {src} as a source?", reason=reason, recommended=0,
            options=[dict(label=f"Block {src}", cost_eur=0, weeks=0, detail="Agents stop sourcing and advertising there"),
                     dict(label="Keep using it", cost_eur=0, weeks=0, detail="Agents keep it with low trust")]))
        await store.update("source_rules", rule["id"], {"decision_id": d["id"]})
        if d.get("chosen") is not None:
            await on_decision(store, d)
        n += 1
    return n


async def propose_from_turnover(store: Store) -> int:
    """Onboarding shows people from one source leaving early (2+ of 3+) → propose a block as well."""
    try:
        from server.slices import entscheiden
    except ImportError:
        return 0
    by_src: dict[str, list[str]] = {}
    for o in store.all("onboardings"):
        if o.get("source"):
            by_src.setdefault(o["source"].lower(), []).append(o.get("status", ""))
    n = 0
    for src, states in by_src.items():
        left = states.count("left")
        if len(states) < 3 or left < 2 or _open_proposal(store, src):
            continue
        ev = gather(store, dict(pattern=src, kind="block"))
        reason = f"{left} of {len(states)} hires from {src} left during onboarding. " + " ".join(e["claim"] for e in ev if e["type"] != "own_outcomes")
        rule = await store.add("source_rules", dict(pattern=src, kind="block", reason=reason.strip()[:400], by="agent", active=False,
                                                    evidence=ev, confidence=confidence(ev)))
        d = await entscheiden.ask(store, entscheiden.Ask(
            asked_by=LEAD, topic=TOPIC, question=f"Block {src} as a source?", reason=reason, recommended=0,
            options=[dict(label=f"Block {src}", cost_eur=0, weeks=0), dict(label="Keep using it", cost_eur=0, weeks=0)]))
        await store.update("source_rules", rule["id"], {"decision_id": d["id"]})
        if d.get("chosen") is not None:
            await on_decision(store, d)
        n += 1
    return n


async def on_decision(store: Store, d: dict) -> None:
    rule = next((r for r in store.all("source_rules") if r.get("decision_id") == d["id"]), None)
    if rule is None or d.get("chosen") is None:
        return
    on = d["chosen"] == 0
    if rule["active"] != on:
        await store.update("source_rules", rule["id"], {"active": on})
    await store.add("activities", dict(agent="suche", cost_eur=0,
                                       text=f"{LEAD}: source rule {'active' if on else 'dropped'}: {label(rule)}"))


# ---------- API ----------


class TextBody(BaseModel):
    text: str


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/source-rules", operation_id="suche_source_rules",
             description="Source rules from management: preferred, deal (cost_factor) or blocked sources and channels.")
    async def list_rules() -> list[dict]:
        return store.all("source_rules")

    @api.post("/source-rules", operation_id="suche_source_rule_add", description="Add a source rule.")
    async def add_rule(body: SourceRule) -> dict:
        saved = await with_evidence(store, await store.add("source_rules", body.model_dump()))
        await store.add("activities", dict(agent="suche", cost_eur=0, text=f"Source rule added: {label(saved)}. {evidence_line(saved)}".strip()))
        return saved

    @api.patch("/source-rules/{id}", operation_id="suche_source_rule_update", description="Change a source rule (e.g. active on/off).")
    async def update_rule(id: str, changes: dict) -> dict:
        try:
            return await store.update("source_rules", id, changes)
        except KeyError:
            raise HTTPException(404, "source rule not found") from None

    @api.post("/source-rules/from-text", operation_id="suche_source_rule_from_text",
              description="Turn one sentence (\"We have a deal with karriere.at, 20 % off until March\") into a source rule.")
    async def rule_from_sentence(body: TextBody) -> dict:
        saved = await add_from_text(store, body.text)
        if saved is None:
            raise HTTPException(422, "No source or channel found in that sentence")
        return saved

    @api.post("/source-rules/{id}/evidence", operation_id="suche_source_rule_evidence",
              description="Recompute evidence for and against a rule from own outcomes, regional benchmarks and competitors.")
    async def rule_evidence(id: str) -> dict:
        rule = store.get("source_rules", id)
        if rule is None:
            raise HTTPException(404, "source rule not found")
        return await refresh(store, rule)

    @api.post("/source-rules/{id}/research", operation_id="suche_source_rule_research",
              description="Researcher looks for a study or industry figure on the source (Olostep); kept only if the number is in the quote.")
    async def rule_research(id: str) -> dict:
        rule = store.get("source_rules", id)
        if rule is None:
            raise HTTPException(404, "source rule not found")
        return await research(store, rule)

    @api.get("/source-rules/apply", operation_id="suche_source_rule_apply", description="What the rules say about a name, URL or channel key.")
    async def check(q: str, item_kind: str = "channels") -> dict:
        return apply(store, item_kind, {"name": q, "url": q, "key": q})

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        if kind == "decisions" and item.get("topic") == TOPIC:
            await on_decision(store, item)
        elif kind == "candidates" and item.get("stage") == "rejected":
            await propose_blocks(store)
        elif kind == "assessments" and item.get("next_action") == "verwerfen":
            await propose_blocks(store)
        elif kind == "onboardings" and item.get("status") == "left":
            await propose_from_turnover(store)
        elif ((kind == "messages" and item.get("author") == "human") or (kind == "chief_messages" and item.get("role") == "user")) \
                and TRIGGER.search(item.get("text", "")) and rule_from_text(item.get("text", "")):
            await add_from_text(store, item["text"])

    return on_change
