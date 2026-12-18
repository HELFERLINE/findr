"""Demo sandbox: real mail and Slack traffic that never leaves this machine.

- SMTP server on localhost:2525 (asyncio, no TLS, no login). Accepts every mail and files it per recipient
  in the SQLite table sandbox_mails. Findr's outbox sends here when the e-mail connection points at localhost:2525.
- /demo/mail?to=<address>: web mailbox per address. Read mails, click links (interview link), reply. A reply goes as a
  real inbound mail to POST /api/suche/email/inbound, so the mailroom handles it like any other mail.
- POST /demo/slack/hooks/<channel>: Slack incoming-webhook receiver ({text, blocks}); /demo/slack shows it live.
- GET /api/demo/examples: connection values for the sandbox; POST /api/demo/sandbox/connect wires Findr to it.

Off with DEMO_SANDBOX=0. Port with DEMO_SMTP_PORT. Relative app links (#/call/...) open on DEMO_WEB_URL (default :5173).
"""

import asyncio
import html
import json
import os
import re
import sqlite3
import time
from email import message_from_bytes, policy
from email.utils import parseaddr

import httpx
from fastapi import APIRouter, FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from server import demo_assets
from server.store import Store

NAME = "demo"
SENDER = "findr@flinkbox.example"
APPLICANT = "jason@applicant.example"
CHANNEL = "recruiting"


def enabled() -> bool:
    return os.environ.get("DEMO_SANDBOX", "1") != "0" and "PYTEST_CURRENT_TEST" not in os.environ


def smtp_port() -> int:
    return int(os.environ.get("DEMO_SMTP_PORT", "2525"))


def web_url() -> str:
    return os.environ.get("DEMO_WEB_URL", "http://localhost:5173").rstrip("/")


# ---------- Storage ----------


def _db(store: Store) -> sqlite3.Connection:
    db = store.db
    db.execute("create table if not exists sandbox_mails (id integer primary key, at real, mail_from text, rcpt text, subject text, body text, message_id text)")
    db.execute("create table if not exists sandbox_slack (id integer primary key, at real, channel text, text text, blocks text)")
    return db


def _body(msg) -> str:
    part = msg.get_body(preferencelist=("plain", "html")) if msg.is_multipart() else msg
    try:
        return part.get_content() if part is not None else ""
    except Exception:  # noqa: BLE001
        return (part.get_payload(decode=True) or b"").decode("utf-8", "replace")


def file_mail(store: Store, mail_from: str, rcpts: list[str], raw: bytes) -> None:
    msg = message_from_bytes(raw, policy=policy.default)
    db = _db(store)
    for r in rcpts:
        db.execute("insert into sandbox_mails (at, mail_from, rcpt, subject, body, message_id) values (?, ?, ?, ?, ?, ?)",
                   (time.time(), mail_from, r.lower(), str(msg.get("Subject", "")), _body(msg), str(msg.get("Message-ID", ""))))
    db.commit()


# ---------- SMTP server (RFC 5321 subset: HELO/EHLO, MAIL, RCPT, DATA, RSET, NOOP, QUIT) ----------


def _addr(arg: str) -> str:
    m = re.search(r"<([^>]*)>", arg)
    return (m.group(1) if m else arg.split(":", 1)[-1]).strip()


async def _session(store: Store, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    def say(line: str) -> None:
        writer.write((line + "\r\n").encode())

    mail_from, rcpts = "", []
    say("220 findr-sandbox ESMTP")
    try:
        while line := await reader.readline():
            cmd = line.decode("utf-8", "replace").strip()
            verb = cmd[:4].upper()
            if verb == "EHLO":
                say("250-findr-sandbox")
                say("250-8BITMIME")
                say("250 SMTPUTF8")
            elif verb == "HELO":
                say("250 findr-sandbox")
            elif verb == "MAIL":
                mail_from, rcpts = _addr(cmd), []
                say("250 OK")
            elif verb == "RCPT":
                rcpts.append(_addr(cmd))
                say("250 OK")
            elif verb == "DATA":
                if not rcpts:
                    say("503 need RCPT")
                    continue
                say("354 end with <CRLF>.<CRLF>")
                await writer.drain()
                lines = []
                while (data := await reader.readline()) and data.rstrip(b"\r\n") != b".":
                    lines.append(data[1:] if data.startswith(b"..") else data)
                file_mail(store, mail_from, rcpts, b"".join(lines))
                mail_from, rcpts = "", []
                say("250 OK queued")
            elif verb == "RSET":
                mail_from, rcpts = "", []
                say("250 OK")
            elif verb == "NOOP":
                say("250 OK")
            elif verb == "QUIT":
                say("221 bye")
                await writer.drain()
                break
            else:
                say("502 not implemented")
            await writer.drain()
    except (ConnectionError, asyncio.IncompleteReadError):
        pass
    finally:
        writer.close()


_server: asyncio.base_events.Server | None = None


async def startup(store: Store) -> None:
    global _server
    if not enabled() or _server is not None:
        return
    _db(store)
    try:
        _server = await asyncio.start_server(lambda r, w: _session(store, r, w), "127.0.0.1", smtp_port())
        print(f"[demo] SMTP sandbox on localhost:{smtp_port()}, mailbox /demo/mail, Slack /demo/slack")
    except OSError as e:
        print(f"[demo] SMTP sandbox not started: {e}")


async def shutdown() -> None:
    global _server
    if _server is not None:
        _server.close()
        _server = None


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None
    return on_change


# ---------- Pages ----------

STYLE = """
:root{color-scheme:dark;--bg:#0b0d0c;--panel:#141816;--line:#243029;--ink:#e8efe9;--ink2:#93a39a;--accent:#9dff3a}
*{box-sizing:border-box}body{margin:0;font:14px/1.5 system-ui,-apple-system,sans-serif;background:var(--bg);color:var(--ink)}
a{color:var(--accent)}header{display:flex;gap:16px;align-items:center;padding:12px 20px;border-bottom:1px solid var(--line)}
header b{font-size:15px}header span{color:var(--ink2)}main{display:grid;grid-template-columns:280px 1fr;min-height:calc(100vh - 50px)}
nav{border-right:1px solid var(--line);overflow:auto}nav a{display:block;padding:10px 16px;color:var(--ink);text-decoration:none;border-bottom:1px solid var(--line)}
nav a.on{background:var(--panel);box-shadow:inset 3px 0 var(--accent)}nav small{display:block;color:var(--ink2)}
section{padding:20px;overflow:auto}pre{white-space:pre-wrap;font:inherit;background:var(--panel);padding:16px;border-radius:8px;border:1px solid var(--line)}
.meta{color:var(--ink2)}textarea{width:100%;min-height:90px;background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:10px;font:inherit}
button,.btn{background:var(--accent);color:#0b0d0c;border:0;border-radius:8px;padding:8px 14px;font-weight:600;cursor:pointer}
input{background:var(--panel);color:var(--ink);border:1px solid var(--line);border-radius:8px;padding:6px 10px;font:inherit}
.msg{padding:10px 0;border-bottom:1px solid var(--line)}.msg .who{font-weight:600}.msg .t{color:var(--ink2);font-size:12px;margin-left:8px}
.empty{color:var(--ink2);padding:16px}
"""


def _page(title: str, sub: str, body: str, refresh: str = "") -> HTMLResponse:
    return HTMLResponse(f"<!doctype html><html><head><meta charset=utf-8><title>{html.escape(title)}</title><style>{STYLE}</style></head>"
                        f"<body><header><b>{html.escape(title)}</b><span>{sub}</span></header>{body}{refresh}</body></html>")


def _links(text: str) -> str:
    out = html.escape(text)
    out = re.sub(r"(https?://[^\s<]+)", r'<a href="\1" target="_blank">\1</a>', out)
    return re.sub(r"(?<![\w/])(#/[\w\-/]+)", lambda m: f'<a href="{web_url()}/{m.group(1)}" target="_blank">{web_url()}/{m.group(1)}</a>', out)


def _when(at: float) -> str:
    return time.strftime("%d.%m. %H:%M", time.localtime(at))


def _own(request: Request) -> str:
    """This server's own address (the socket uvicorn listens on), also when the request came through the Vite proxy."""
    server = request.scope.get("server") or ("127.0.0.1", 8000)
    return f"http://127.0.0.1:{server[1]}"


def examples(request: Request) -> dict:
    host = request.url.hostname or "localhost"
    port = (request.scope.get("server") or ("", 8000))[1]
    base, ui = f"http://{host}:{port}", f"http://{request.url.netloc}"
    return dict(**demo_assets.examples(base), smtp=dict(host="localhost", port=smtp_port()), imap=None, sender=SENDER, applicant=APPLICANT,
                slack_webhook_url=f"{base}/demo/slack/hooks/{CHANNEL}", mailbox_ui=f"{ui}/demo/mail?to={APPLICANT}",
                slack_ui=f"{ui}/demo/slack", enabled=enabled())


def mount(app: FastAPI, store: Store) -> None:
    """Pages and the Slack receiver live outside /api; call before app.mount('/', ...)."""

    @app.get("/demo/mail", include_in_schema=False)
    async def mailbox(to: str = APPLICANT, id: int = 0) -> HTMLResponse:
        db, to = _db(store), to.strip().lower()
        boxes = [r[0] for r in db.execute("select distinct rcpt from sandbox_mails order by rcpt")]
        rows = db.execute("select id, at, mail_from, subject, body from sandbox_mails where rcpt = ? order by at desc", (to,)).fetchall()
        nav = "".join(f'<a class="{"on" if r[0] == id else ""}" href="?to={html.escape(to)}&id={r[0]}">{html.escape(r[3] or "(no subject)")}'
                      f'<small>{html.escape(r[2])}, {_when(r[1])}</small></a>' for r in rows) or '<div class="empty">No mail yet.</div>'
        cur = next((r for r in rows if r[0] == id), rows[0] if rows else None)
        if cur:
            subj = cur[3] if cur[3].lower().startswith("re:") else f"Re: {cur[3]}"
            main = (f'<h2>{html.escape(cur[3] or "(no subject)")}</h2><p class="meta">From {html.escape(cur[2])} to {html.escape(to)}, {_when(cur[1])}</p>'
                    f'<pre>{_links(cur[4])}</pre><form method="post" action="/demo/mail/reply"><input type="hidden" name="to" value="{html.escape(to)}">'
                    f'<input type="hidden" name="id" value="{cur[0]}"><p class="meta">Reply to {html.escape(cur[2])}: {html.escape(subj)}</p>'
                    f'<textarea name="text" placeholder="Ja, Freitag passt."></textarea><p><button>Reply</button></p></form>')
        else:
            main = '<div class="empty">Nothing here yet. Mails Findr sends to this address over SMTP (localhost:2525) show up here.</div>'
        pick = " ".join(f'<a href="?to={html.escape(b)}">{html.escape(b)}</a>' for b in boxes if b != to)
        sub = (f'Mailbox of <b>{html.escape(to)}</b>, sandbox SMTP localhost:{smtp_port()} '
               f'<form style="display:inline" method="get"><input name="to" value="{html.escape(to)}" size="28"></form> {pick}')
        return _page("Applicant mailbox", sub, f"<main><nav>{nav}</nav><section>{main}</section></main>",
                     "<script>setTimeout(()=>{if(!document.activeElement||document.activeElement.tagName!=='TEXTAREA'&&document.activeElement.tagName!=='INPUT')location.reload()},5000)</script>")

    @app.post("/demo/mail/reply", include_in_schema=False)
    async def reply(request: Request) -> RedirectResponse:
        form = await request.form()
        to, mid, text = str(form.get("to", APPLICANT)), int(form.get("id", 0) or 0), str(form.get("text", "")).strip()
        row = _db(store).execute("select mail_from, subject, body, message_id from sandbox_mails where id = ?", (mid,)).fetchone()
        if row and text:
            subj = row[1] if row[1].lower().startswith("re:") else f"Re: {row[1]}"
            quoted = "\n".join("> " + line for line in row[2].splitlines())
            payload = {"from": to, "to": parseaddr(row[0])[1] or SENDER, "subject": subj, "text": f"{text}\n\n{quoted}",
                       "message_id": f"<sandbox-{time.time_ns()}@applicant.example>", "in_reply_to": row[3]}
            base = _own(request)
            async with httpx.AsyncClient(timeout=60) as http:
                await http.post(f"{base}/api/suche/email/inbound", json=payload)
        return RedirectResponse(f"/demo/mail?to={to}&id={mid}", status_code=303)

    @app.post("/demo/slack/hooks/{channel}", include_in_schema=False)
    async def slack_hook(channel: str, request: Request) -> HTMLResponse:
        raw = await request.body()
        try:
            data = json.loads(raw or b"{}")
        except ValueError:
            data = {"text": raw.decode("utf-8", "replace")}
        if not isinstance(data, dict):
            data = {"text": str(data)}
        text = data.get("text") or ""
        if not text and data.get("blocks"):
            text = "\n".join(str((b.get("text") or {}).get("text", "")) for b in data["blocks"] if isinstance(b, dict))
        db = _db(store)
        db.execute("insert into sandbox_slack (at, channel, text, blocks) values (?, ?, ?, ?)",
                   (time.time(), channel, text, json.dumps(data.get("blocks") or [])))
        db.commit()
        return HTMLResponse("ok")  # like Slack

    @app.get("/demo/slack/messages", include_in_schema=False)
    async def slack_messages(channel: str = CHANNEL) -> dict:
        db = _db(store)
        chans = [dict(name=r[0], n=r[1]) for r in db.execute("select channel, count(*) from sandbox_slack group by channel order by channel")]
        msgs = [dict(id=r[0], at=r[1], text=r[2]) for r in db.execute("select id, at, text from sandbox_slack where channel = ? order by at", (channel,))]
        return dict(channels=chans, messages=msgs)

    @app.get("/demo/slack", include_in_schema=False)
    async def slack_page(channel: str = CHANNEL) -> HTMLResponse:
        ch = html.escape(channel)
        script = """<script>
const ch=%s;const esc=s=>s.replace(/[&<>]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;'}[c]));
const md=s=>esc(s).replace(/\\*([^*]+)\\*/g,'<b>$1</b>').replace(/&lt;(https?:[^|&]+)\\|([^&]+)&gt;/g,'<a href="$1" target=_blank>$2</a>');
async function load(){const r=await fetch('/demo/slack/messages?channel='+encodeURIComponent(ch));const d=await r.json();
const names=d.channels.map(c=>c.name);if(!names.includes(ch))names.unshift(ch);
document.querySelector('nav').innerHTML=names.map(n=>`<a class="${n===ch?'on':''}" href="?channel=${encodeURIComponent(n)}"># ${esc(n)}<small>${(d.channels.find(c=>c.name===n)||{n:0}).n} messages</small></a>`).join('');
const box=document.getElementById('msgs');const at=box.scrollHeight-box.scrollTop-box.clientHeight<40;
box.innerHTML=d.messages.length?d.messages.map(m=>`<div class="msg"><span class="who">Findr</span><span class="t">${new Date(m.at*1000).toLocaleTimeString()}</span><div>${md(m.text).replace(/\\n/g,'<br>')}</div></div>`).join(''):'<div class="empty">No messages yet. Findr posts here when its Slack webhook points at this channel.</div>';
if(at)box.scrollTop=box.scrollHeight}
load();setInterval(load,2000);</script>""" % json.dumps(channel)
        return _page("Slack sandbox", f"# {ch}, webhook POST /demo/slack/hooks/{ch}",
                     '<main><nav></nav><section id="msgs" style="max-height:calc(100vh - 50px)"></section></main>', script)


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/examples", operation_id="demo_examples", description="Connection values for the local demo sandbox (SMTP, Slack webhook, mailbox and Slack UIs).")
    async def demo_examples(request: Request) -> dict:
        return examples(request)

    @api.post("/sandbox/connect", operation_id="demo_sandbox_connect",
              description="Point Findr at the local sandbox: e-mail connection (SMTP localhost:2525) and a Slack hook for hires to #recruiting.")
    async def connect(request: Request) -> dict:
        ex = examples(request)
        out = {}
        if not any(c["kind"] == "email" and c["config"].get("smtp_host") in ("localhost", "127.0.0.1") for c in store.all("connections")):
            async with httpx.AsyncClient(timeout=30) as http:
                base = _own(request)
                r = await http.post(f"{base}/api/suche/connect", json=dict(kind="email", name="Demo sandbox mail", region="Singapore", secret="",
                                                                          config=dict(smtp_host="localhost", smtp_port=str(smtp_port()), user=SENDER, from_addr=SENDER)))
                out["email"] = r.json()
        if not any(h["url"] == ex["slack_webhook_url"] for h in store.all("hooks")):
            out["slack"] = await store.add("hooks", dict(name="Slack sandbox #recruiting", events=["candidate.hired", "candidate.invited"],
                                                          url=ex["slack_webhook_url"], preset="slack",
                                                          payload_template='{"text": "*{event}*: {data.name} ({data.role}, {data.region})"}'))
        return dict(ok=True, **ex, created=list(out))

    return api
