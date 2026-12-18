"""Suche, Mailroom: e-mail in and out for the recruiting team.

Inbound: IMAP (connection kind "email" in suche_connect, app password as secret), webhook POST /api/suche/email/inbound
(Mailgun, SendGrid, Postmark or plain JSON), demo POST /api/suche/email/demo (6 realistic mails).
The mailroom agent classifies each mail (application, reply, question, scheduling, spam, other) with Grok, rule fallback,
links it to a candidate, pool or interview, creates candidates from applications, drafts answers to pay/FAQ questions
from company knowledge (German), and discards spam with a red flag.

Outbound: outbox objects. Other agents call
    await suche_email.email_outbox_add(store, to, subject, body, related="candidates:<id>", campaign="follow-up", created_by="followup")
Nothing is sent without an SMTP connection AND an approval: the first mail of a campaign asks the human via
entscheiden.ask (topic "send email", mandates possible); campaigns over 20 mails are irreversible and always need a human.
Without SMTP everything stays a draft.
"""

import asyncio
import base64
import email
import imaplib
import json
import re
import smtplib
import time
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request

from server import demo_assets
from server.store import Store

AGENT = dict(key="mailroom", name="Mailroom", title="Reads the application inbox, links mails to people, drafts answers", budget=0.1)
TOPIC = "send email"
MASS = 20
CATEGORIES = ("application", "reply", "question", "scheduling", "spam", "other")


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


def _region(store: Store) -> str:
    needs = [n for n in store.all("needs") if n["required"] > n["available"]]
    return needs[-1]["region"] if needs else "Singapore"


async def _activity(store: Store, text: str, cost: float = 0) -> None:
    brain = _mod("suche_brain")
    if brain is not None and cost > 0:
        try:
            await brain.book(store, _region(store), cost, text)
            return
        except Exception as e:  # noqa: BLE001
            print(f"[suche_email] book: {e!r}")
    await store.add("activities", dict(agent="suche", text=text, cost_eur=round(cost, 4)))


# ---------- Inbound: normalise ----------


def _attachment_text(name: str, content: str | bytes, ctype: str = "") -> str:
    if isinstance(content, bytes):
        if ctype.startswith("text/") or name.lower().endswith((".txt", ".csv", ".md")):
            return f"[{name}] " + content.decode("utf-8", "ignore")[:3000]
        return f"[{name}] (binary attachment, {len(content)} bytes)"
    return f"[{name}] {content[:3000]}"


def normalize(payload: dict) -> dict:
    """Mailgun (sender, from, subject, body-plain), SendGrid (from, subject, text), Postmark (From, Subject, TextBody,
    Attachments[{Name, Content base64, ContentType}]) or plain {from, subject, text, attachments:[{name, text}]}."""
    p = {str(k).lower(): v for k, v in payload.items()}
    full = p.get("fromfull") if isinstance(p.get("fromfull"), dict) else {}
    sender = p.get("from") or p.get("sender") or (f"{full.get('name', '')} <{full.get('email', '')}>" if full else "")
    name, addr = parseaddr(str(sender))
    text = p.get("text") or p.get("textbody") or p.get("body-plain") or p.get("stripped-text") or p.get("body") or ""
    if not text and (html := p.get("html") or p.get("htmlbody") or p.get("body-html")):
        text = re.sub(r"<[^>]+>", " ", str(html))
    atts = []
    for a in p.get("attachments") or []:
        if not isinstance(a, dict):
            continue
        a = {str(k).lower(): v for k, v in a.items()}
        nm = a.get("name") or a.get("filename") or "attachment"
        if a.get("text"):
            atts.append(_attachment_text(nm, str(a["text"])))
        elif a.get("content"):
            try:
                atts.append(_attachment_text(nm, base64.b64decode(a["content"]), a.get("contenttype") or a.get("content-type") or ""))
            except Exception:  # noqa: BLE001
                atts.append(f"[{nm}]")
    return dict(from_addr=addr.lower(), from_name=name, subject=str(p.get("subject") or "")[:300], text=str(text)[:8000], attachments=atts,
                message_id=str(p.get("message-id") or p.get("messageid") or p.get("message_id") or ""))


def parse_mime(raw: bytes) -> dict:
    msg = email.message_from_bytes(raw)
    name, addr = parseaddr(str(email.header.make_header(email.header.decode_header(msg.get("From", "")))))
    subject = str(email.header.make_header(email.header.decode_header(msg.get("Subject", ""))))
    text, atts = "", []
    for part in msg.walk() if msg.is_multipart() else [msg]:
        if part.get_content_maintype() == "multipart":
            continue
        fn = part.get_filename()
        payload = part.get_payload(decode=True) or b""
        if fn:
            atts.append(_attachment_text(fn, payload, part.get_content_type()))
        elif part.get_content_type() == "text/plain" and not text:
            text = payload.decode(part.get_content_charset() or "utf-8", "ignore")
        elif part.get_content_type() == "text/html" and not text:
            text = re.sub(r"<[^>]+>", " ", payload.decode(part.get_content_charset() or "utf-8", "ignore"))
    return dict(from_addr=addr.lower(), from_name=name, subject=subject[:300], text=text[:8000], attachments=atts, message_id=msg.get("Message-ID", ""))


async def ingest(store: Store, mail: dict, source: str) -> dict:
    """Store one incoming mail (dedupe by message id) and let the mailroom handle it."""
    if mail.get("message_id") and any(e["message_id"] == mail["message_id"] for e in store.all("emails")):
        return {"duplicate": True}
    e = await store.add("emails", dict(**mail, source=source))
    return await handle(store, e)


# ---------- Mailroom: classify, link, act ----------

SPAM = ["passwort", "password", "bankdaten", "bank details", "verify", "bestätigen sie", "gesperrt", "bitcoin", "gift card", "gutschein",
        "lottery", "gewinn", "click here", "klicken sie", "wire transfer", "crypto"]
SCHEDULE = ["termin", "uhr", "passt mir", "bestätige", "confirm", "appointment", "video-gespräch", "verschieben", "reschedule"]
APPLY = ["bewerb", "lebenslauf", "application", "apply", " cv", "resume", "curriculum"]
QUESTION = ["lohn", "gehalt", "stundenlohn", "verdien", "pay", "wage", "salary", "how much", "wie viel", "brauche ich", "do i need", "schicht", "possible"]
DECLINE = ["ziehe meine bewerbung zurück", "absage", "kein interesse mehr", "andere stelle", "withdraw", "no longer interested", "angenommen"]


def rule_classify(e: dict) -> tuple[str, list[str]]:
    t = f"{e['subject']} {e['text']}".lower()
    flags = []
    domain = e["from_addr"].split("@")[-1]
    links = re.findall(r"https?://([^/\s]+)", t)
    if any(w in t for w in SPAM):
        flags.append("phishing words (password, bank details, urgent)")
    if links and any(domain.split(".")[-2:] != l.split(".")[-2:] for l in links) and flags:
        flags.append(f"link to a different domain ({links[0]})")
    if re.search(r"(secure|verify|update|support)[-.]", domain) and flags:
        flags.append(f"look-alike sender domain {domain}")
    if flags:
        return "spam", flags
    re_ = e["subject"].lower().startswith(("re:", "aw:", "antw:", "fw:", "wg:"))
    if any(w in t for w in DECLINE):
        return "reply", []
    if any(w in t for w in SCHEDULE) and re_ or ("termin" in t and "bestätig" in t):
        return "scheduling", []
    if any(w in t for w in APPLY) or e["attachments"] and not re_:
        return "application", []
    if "?" in t and any(w in t for w in QUESTION):
        return "question", []
    if re_:
        return "reply", []
    return "other", []


def _initials(name: str) -> str:
    return "".join(w[0] for w in re.findall(r"[A-Za-zÄÖÜäöüŠšČčĆć]+", name)).upper()


def find_candidate(store: Store, e: dict, by_name: bool = True) -> dict | None:
    for c in store.all("candidates"):
        if e["from_addr"] and e["from_addr"] in (c.get("source_url") or "").lower():
            return c
    if e["from_name"] and by_name:
        full = e["from_name"].lower()
        exact = [c for c in store.all("candidates") if c["name"].lower() == full]
        if exact:
            return exact[-1]
        ini = _initials(e["from_name"])
        short = [c for c in store.all("candidates") if re.fullmatch(r"([A-ZÄÖÜŠČĆ]\.\s?)+", c["name"].strip()) and _initials(c["name"]) == ini]
        if len(short) == 1:
            return short[0]
    return None


def find_pool(store: Store, e: dict) -> dict | None:
    t = f"{e['from_name']} {e['subject']} {e['text']}".lower()
    domain = e["from_addr"].split("@")[-1]
    best, score = None, 0
    for p in store.all("pools"):
        words = [w for w in re.findall(r"[a-zäöüß]{3,}", p["name"].lower()) if w not in ("singapore", "und", "der", "die", "für")]
        s = sum(w in t for w in words) + (3 if domain and domain in (p.get("url") or "") else 0)
        if s > score:
            best, score = p, s
    return best if score >= 2 else None


GROK_TASK = (
    "You are the mailroom of the recruiting team. Classify one incoming e-mail and answer only JSON: "
    "{\"category\": application|reply|question|scheduling|spam|other, \"summary\": one English sentence, "
    "\"red_flags\": [short English strings, empty if none], \"declined\": true if the person withdraws or says no, "
    "\"candidate_name\": full name if it is an application, \"answer_de\": if category is question: a short friendly German answer "
    "in du-form using only the company facts given (wage, shifts, requirements); say you will check if a fact is missing; else empty}."
)


async def grok_classify(store: Store, e: dict, company: dict | None) -> tuple[dict | None, float]:
    brain, hirn = _mod("suche_brain"), _mod("suche_hirn")
    if brain is None:
        return None, 0.0
    system = GROK_TASK
    if hirn is not None:
        try:
            system = hirn.system_prompt("mailroom", store, _region(store)) + "\n\n# Task now\n" + GROK_TASK
        except Exception as ex:  # noqa: BLE001
            print(f"[suche_email] system_prompt: {ex!r}")
    user = json.dumps(dict(mail={k: e[k] for k in ("from_name", "from_addr", "subject", "text", "attachments")},
                           company=company and {k: company.get(k) for k in ("name", "wage_range", "must_haves", "culture", "locations", "notes")}),
                      ensure_ascii=False)[:9000]
    return await brain.grok_json(store, system, user)


def _company(store: Store) -> dict | None:
    brain = _mod("suche_brain")
    region = _region(store)
    role = next((n["role"] for n in reversed(store.all("needs")) if n["region"] == region), "")
    if brain is not None:
        try:
            return brain.company_for(store, brain.profile_for(store, role))
        except Exception:  # noqa: BLE001
            pass
    cs = store.all("companies")
    return cs[-1] if cs else None


def rule_answer(e: dict, company: dict | None) -> str:
    first = (e["from_name"].split() or [""])[0]
    c = company or {}
    lines = [f"Hallo {first}," if first else "Hallo,", "", "danke für deine Nachricht!"]
    t = f"{e['subject']} {e['text']}".lower()
    if c.get("wage_range") and any(w in t for w in ("lohn", "gehalt", "stundenlohn", "pay", "wage", "salary", "how much", "verdien")):
        lines.append(f"Zum Lohn: {c['wage_range']}.")
    if c.get("must_haves") and any(w in t for w in ("bike", "rad", "brauche", "need", "voraussetz")):
        lines.append("Was du brauchst: " + ", ".join(c["must_haves"]) + ".")
    if any(w in t for w in ("wochenende", "weekend", "schicht", "shift", "nur")):
        lines.append("Die Schichten planst du selbst; nur Wochenende ist möglich, abends und am Wochenende brauchen wir am meisten Leute.")
    if len(lines) == 3:
        lines.append("Ich kläre deine Frage und melde mich in den nächsten Tagen.")
    lines += ["Wenn du magst, bewirb dich direkt mit einer kurzen Antwort auf diese Mail.", "", "Liebe Grüße", c.get("name", "Dein Recruiting-Team")]
    return "\n".join(lines)


async def handle(store: Store, e: dict) -> dict:
    """Mailroom: classify one mail and act on it."""
    company = _company(store)
    data, cost = await grok_classify(store, e, company)
    category, flags = rule_classify(e)
    how = "rules"
    if data and data.get("category") in CATEGORIES:
        category, how = data["category"], "Grok"
        flags = [str(f)[:120] for f in data.get("red_flags") or []] or (flags if category == "spam" else [])
    t = f"{e['subject']} {e['text']}".lower()
    declined = bool(data.get("declined")) if data else any(w in t for w in DECLINE)
    summary = (data or {}).get("summary") or ""
    changes: dict = dict(category=category, red_flags=flags)
    who = e["from_name"] or e["from_addr"]

    if category == "spam":
        changes |= dict(status="discarded", summary=summary or f"Spam/phishing from {e['from_addr']}, discarded")
        text = f"Mailroom discarded a mail from {e['from_addr']} as {category} ({how}): {'; '.join(flags) or 'spam'}"
    elif category == "application":
        sourcing = _mod("suche_sourcing")
        name = (data or {}).get("candidate_name") or e["from_name"] or e["from_addr"].split("@")[0]
        cv = (e["text"] + "\n" + "\n".join(e["attachments"])).strip()
        existing = find_candidate(store, e, by_name=False)
        if existing is None and sourcing is not None:
            c = await sourcing.apply(store, sourcing.Application(name=name, contact=e["from_addr"], text=cv[:600], source="E-mail"))
        elif existing is None:
            c = await store.add("candidates", dict(name=name, role="", region=_region(store), source="Application: E-mail",
                                                   source_url=f"mailto:{e['from_addr']}", why=cv[:600], stage="found"))
        else:
            c = existing
        changes |= dict(status="assigned", related_kind="candidates", related_id=c["id"], summary=summary or f"Application from {name}, candidate created")
        text = f"Mailroom: application from {name} by e-mail ({how}) → candidate {c['name']}"
    else:
        cand = find_candidate(store, e)
        pool = None if cand else find_pool(store, e)
        if cand:
            interview = next((i for i in reversed(store.all("interviews")) if i["candidate_id"] == cand["id"]), None)
            kind, rid = ("interviews", interview["id"]) if category == "scheduling" and interview else ("candidates", cand["id"])
            changes |= dict(status="assigned", related_kind=kind, related_id=rid)
            outcomes = _mod("suche_outcomes")
            if declined and cand["stage"] in ("found", "invited", "interviewed"):
                if outcomes is not None:
                    outcomes._seen[f"candidates:{cand['id']}"] = "rejected"
                    await outcomes.record(store, cand, "withdrew", e["text"][:200])
                await store.update("candidates", cand["id"], {"stage": "rejected"})
                summary = summary or f"{cand['name']} withdrew the application"
            elif outcomes is not None and re.search(r"andere (jobs|firmen)|other (jobs|companies)|kontaktieren|contact me", t) or \
                    outcomes is not None and any(o["to"] in (e["from_addr"], cand["name"]) and "anderen Firmen" in o["body"] for o in store.all("outbox")):
                if (consent := await outcomes.set_consent(store, cand["id"], e["text"])) is not None:
                    summary = summary or f"{cand['name']} {'agreed' if consent else 'declined'} to be contacted for other employers"
            text = f"Mailroom linked a {category} from {who} to {cand['name']}" + (" (withdrew, moved to rejected)" if declined else "")
        elif pool:
            changes |= dict(status="assigned", related_kind="pools", related_id=pool["id"])
            if pool["status"] == "contacted":
                await store.update("pools", pool["id"], {"status": "active"})
            if sourcing := _mod("suche_sourcing"):
                try:
                    await sourcing.report_pipeline(store, pool.get("place") or pool.get("region", ""), replied=1)
                    sourcing.report_outcome(store, pool, "replies")
                except Exception as ex:  # noqa: BLE001
                    print(f"[suche_email] report_pipeline: {ex!r}")
            text = f"Mailroom: reply from talent pool {pool['name']} ({who})"
        else:
            text = f"Mailroom: {category} from {who}, no person or pool found"
        if category == "question":
            body = (data or {}).get("answer_de") or rule_answer(e, company)
            draft = await email_outbox_add(store, e["from_addr"], "Re: " + e["subject"], body, related=f"emails:{e['id']}",
                                           campaign="faq answers", reason="Answer drafted from company knowledge")
            changes |= dict(status="answered", draft_id=draft["id"])
            text += "; answer drafted (German)"
        changes["summary"] = summary or text.removeprefix("Mailroom: ")
    out = await store.update("emails", e["id"], changes)
    await _activity(store, text, cost)
    return out


# ---------- Outbound ----------


def _smtp(store: Store) -> dict | None:
    return next((c for c in store.all("connections") if c["kind"] == "email" and c["status"] == "ok" and c["config"].get("smtp_host")), None)


def _secret(store: Store, cid: str) -> str:
    connect = _mod("suche_connect")
    return connect._secret(store, cid) if connect else ""


async def email_outbox_add(store: Store, to: str, subject: str, body: str, related: str = "", campaign: str = "",
                           created_by: str = "mailroom", reason: str = "") -> dict:
    """Queue an e-mail. Stays a draft unless SMTP is connected and a human (or a mandate) approved the campaign."""
    item = await store.add("outbox", dict(to=to, subject=subject[:200], body=body[:8000], related=related, campaign=campaign or related or "single",
                                          created_by=created_by, reason=reason))
    return await route(store, item)


async def route(store: Store, item: dict) -> dict:
    if item["status"] in ("sent", "approved"):
        return item
    if "@" not in (item.get("to") or ""):
        return await store.update("outbox", item["id"], dict(reason="Not sent: no e-mail address for this person."))
    if _smtp(store) is None:
        return await store.update("outbox", item["id"], dict(reason="Draft: no mail account connected, nothing is sent."))
    same = [o for o in store.all("outbox") if o["campaign"] == item["campaign"]]
    if any(o["status"] in ("approved", "sent") for o in same):
        return await send(store, await store.update("outbox", item["id"], dict(status="approved", reason="Campaign already approved")))
    pending = next((o["decision_id"] for o in same if o.get("decision_id") and (d := store.get("decisions", o["decision_id"])) and d["chosen"] is None), None)
    if pending:
        return await store.update("outbox", item["id"], dict(decision_id=pending, reason="Waiting for approval of this campaign"))
    entscheiden = _mod("entscheiden")
    if entscheiden is None:
        return await store.update("outbox", item["id"], dict(reason="Draft: no decision layer available"))
    from server.models import Option

    n = sum(o["status"] == "draft" for o in same)
    d = await entscheiden.ask(store, entscheiden.Ask(
        asked_by="mailroom", topic=TOPIC, question=f"Send e-mail campaign “{item['campaign']}” ({n} mail{'s' if n != 1 else ''})?",
        reason=f"First mail to {item['to']}: “{item['subject']}”. " + ("More than 20 recipients, so a human always decides." if n > MASS else "Later mails of this campaign go out without asking."),
        options=[Option(label="Send", cost_eur=0, weeks=0, detail=item["body"][:300]), Option(label="Keep as draft", cost_eur=0, weeks=0)],
        recommended=0, reversible=n <= MASS))
    item = await store.update("outbox", item["id"], dict(decision_id=d["id"], reason="Waiting for approval (send email)"))
    if d.get("chosen") == 0:
        return await approve(store, d)
    return item


async def approve(store: Store, decision: dict) -> dict | None:
    items = [o for o in store.all("outbox") if o.get("decision_id") == decision["id"] and o["status"] == "draft"]
    last = None
    for o in items:
        if decision["chosen"] == 0:
            last = await send(store, await store.update("outbox", o["id"], dict(status="approved", reason="Approved" + (" by mandate" if decision.get("decided_by") else ""))))
        else:
            last = await store.update("outbox", o["id"], dict(reason="A human kept it as a draft"))
    return last


LOCAL = ("localhost", "127.0.0.1", "::1")  # the demo sandbox (demo_sandbox.py): plain SMTP, no TLS, no login


def _smtp_send(c: dict, password: str, item: dict) -> None:
    cfg = c["config"]
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg.get("from_addr") or cfg.get("user"), item["to"], item["subject"]
    msg.set_content(item["body"])
    port = int(cfg.get("smtp_port") or 587)
    if cfg["smtp_host"] in LOCAL:
        with smtplib.SMTP(cfg["smtp_host"], port, timeout=20) as s:
            s.send_message(msg)
    elif port == 465:
        with smtplib.SMTP_SSL(cfg["smtp_host"], port, timeout=20) as s:
            s.login(cfg.get("user", ""), password)
            s.send_message(msg)
    else:
        with smtplib.SMTP(cfg["smtp_host"], port, timeout=20) as s:
            s.starttls()
            s.login(cfg.get("user", ""), password)
            s.send_message(msg)


async def send(store: Store, item: dict) -> dict:
    c = _smtp(store)
    if c is None or item["status"] != "approved":
        return item
    if "@" not in (item.get("to") or ""):
        return await store.update("outbox", item["id"], dict(status="draft", reason="Not sent: no e-mail address for this person."))
    try:
        await asyncio.to_thread(_smtp_send, c, _secret(store, c["id"]), item)
        await _activity(store, f"Mailroom sent “{item['subject']}” to {item['to']}")
        return await store.update("outbox", item["id"], dict(status="sent", reason=f"Sent {time.strftime('%H:%M')}"))
    except Exception as e:  # noqa: BLE001
        await _activity(store, f"Mailroom could not send to {item['to']}: {type(e).__name__}")
        return await store.update("outbox", item["id"], dict(status="failed", reason=f"{type(e).__name__}: {str(e)[:160]}"))


# ---------- IMAP (connection kind "email") ----------


def _imap_fetch(cfg: dict, password: str, limit: int = 20) -> list[bytes]:
    with imaplib.IMAP4_SSL(cfg["imap_host"], int(cfg.get("imap_port") or 993), timeout=20) as m:
        m.login(cfg["user"], password)
        m.select(cfg.get("folder") or "INBOX", readonly=True)
        _, ids = m.search(None, "UNSEEN")
        out = []
        for i in (ids[0].split() or [])[-limit:]:
            _, data = m.fetch(i, "(BODY.PEEK[])")
            if data and isinstance(data[0], tuple):
                out.append(data[0][1])
        return out


async def test_connection(store: Store, c: dict) -> str:
    cfg, pw, notes = c["config"], _secret(store, c["id"]), []
    if cfg.get("smtp_host") in LOCAL and not cfg.get("imap_host"):
        def ping():
            with smtplib.SMTP(cfg["smtp_host"], int(cfg.get("smtp_port") or 25), timeout=5) as s:
                s.noop()
        await asyncio.to_thread(ping)
        return f"SMTP {cfg['smtp_host']}:{cfg.get('smtp_port')} ok (local sandbox, no TLS; sending still needs approval)"
    if not pw:
        raise ValueError("app password missing (secret)")
    if cfg.get("imap_host"):
        def login():
            with imaplib.IMAP4_SSL(cfg["imap_host"], int(cfg.get("imap_port") or 993), timeout=15) as m:
                m.login(cfg["user"], pw)
        await asyncio.to_thread(login)
        notes.append(f"IMAP {cfg['imap_host']} ok")
    if cfg.get("smtp_host"):
        def smtp_login():
            port = int(cfg.get("smtp_port") or 587)
            s = smtplib.SMTP_SSL(cfg["smtp_host"], port, timeout=15) if port == 465 else smtplib.SMTP(cfg["smtp_host"], port, timeout=15)
            with s:
                if port != 465:
                    s.starttls()
                s.login(cfg.get("user", ""), pw)
        await asyncio.to_thread(smtp_login)
        notes.append(f"SMTP {cfg['smtp_host']} ok (sending still needs approval)")
    if not notes:
        raise ValueError("set imap_host and/or smtp_host")
    return ", ".join(notes)


async def sync_imap(store: Store, c: dict, mission: dict | None = None) -> dict:
    if not c["config"].get("imap_host"):
        return {"new": 0, "note": "no IMAP host, outbound only"}
    raws = await asyncio.to_thread(_imap_fetch, c["config"], _secret(store, c["id"]))
    done = [await ingest(store, parse_mime(r), f"imap:{c['name']}") for r in raws]
    new = sum(not d.get("duplicate") for d in done)
    await _activity(store, f"Mailroom read {c['name']}: {len(raws)} unread, {new} new")
    return {"new": new}


# ---------- For briefing, missions, API ----------


def summary(store: Store) -> dict:
    mails = store.all("emails")
    return dict(total=len(mails), new=sum(m["status"] == "new" for m in mails), assigned=sum(m["status"] in ("assigned", "answered") for m in mails),
                spam=sum(m["status"] == "discarded" for m in mails), drafts=sum(o["status"] == "draft" for o in store.all("outbox")),
                recent=[f"{m['category']}: {m['summary'][:100]}" for m in mails[-4:]])


async def run_mission(store: Store, mission: dict) -> str:
    """Mailroom mission: read connected inboxes, handle unhandled mails, send approved mail."""
    connect = _mod("suche_connect")
    for c in store.all("connections"):
        if c["kind"] == "email" and c["status"] == "ok" and connect is not None:
            await connect.sync(store, c["id"], mission)
    todo = [e for e in store.all("emails") if not e["category"]]
    for e in todo:
        await handle(store, e)
    s = summary(store)
    return f"{len(todo)} mails handled; inbox {s['total']} ({s['assigned']} linked, {s['spam']} spam), {s['drafts']} drafts waiting."


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.post("/email/inbound", operation_id="email_inbound",
              description="Inbound e-mail webhook (Mailgun, SendGrid, Postmark or JSON {from, subject, text, attachments:[{name, text}]}). The mailroom classifies and links it.")
    async def inbound(request: Request) -> dict:
        if "json" in request.headers.get("content-type", ""):
            payload = await request.json()
        else:
            form = await request.form()
            payload, atts = {}, []
            for k, v in form.multi_items():
                if hasattr(v, "read"):
                    atts.append({"name": v.filename, "text": _attachment_text(v.filename or "file", await v.read(), v.content_type or "")})
                else:
                    payload[k] = v
            if isinstance(payload.get("attachments"), str):
                payload.pop("attachments")
            payload["attachments"] = atts
        if not isinstance(payload, dict):
            raise HTTPException(400, "expected an object")
        mail = normalize(payload)
        if not mail["from_addr"]:
            raise HTTPException(400, "no sender")
        return await ingest(store, mail, "webhook")

    @api.post("/email/demo", operation_id="email_demo", description="Feed 6 realistic demo e-mails (application, pool reply, withdrawal, phishing, pay question, appointment) to the mailroom.")
    async def demo() -> list[dict]:
        if not any("university" in p["name"].lower() for p in store.all("pools")):  # Ziel der Antwort auf die Pool-Ansprache
            await store.add("pools", dict(name="University careers office (job newsletter)", url="https://nus.edu.sg/cfg/", kind="uni",
                                          region="Singapore", place="Singapore", reach_estimate=9000, how_to_reach="Job newsletter, e-mail to jobs@students.example",
                                          why="Students looking for evening and weekend jobs", status="contacted"))
        out = []
        for m in demo_assets.inbox():
            out.append(await ingest(store, normalize(m), "demo"))
        return [{k: e.get(k) for k in ("subject", "category", "status", "related_kind", "summary", "red_flags", "draft_id")} for e in out]

    @api.get("/email/inbox", operation_id="email_inbox", description="Incoming e-mails with category, link and summary, newest first.")
    async def inbox() -> list[dict]:
        return store.all("emails")[::-1]

    @api.get("/email/outbox", operation_id="email_outbox", description="Outgoing e-mails: drafts, approved, sent, failed.")
    async def outbox() -> list[dict]:
        return store.all("outbox")[::-1]

    @api.post("/email/outbox/{id}/send", operation_id="email_request_send", description="Ask for approval to send this draft (only with SMTP connected).")
    async def request_send(id: str) -> dict:
        item = store.get("outbox", id)
        if item is None:
            raise HTTPException(404, "not found")
        return await route(store, item)

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        if kind == "decisions" and item.get("topic") == TOPIC and item.get("chosen") is not None:
            await approve(store, item)
        elif kind == "connections" and item.get("kind") == "email" and item.get("status") == "ok":
            for o in store.all("outbox"):
                if o["status"] == "draft" and not o.get("decision_id") and "no SMTP" in o.get("reason", ""):
                    await route(store, o)

    return on_change
