"""Suche, Connect: companies plug in their data sources, other agents plug into us.

Kinds (GET /api/suche/connect/kinds): database (read-only SQL), mcp (Streamable HTTP MCP server), notion (database via API),
sheet (CSV / Google Sheet via suche_feeds.connect_source, if that part exists), slack (incoming webhook, posts via an automations hook with the slack preset).

POST /api/suche/connect {kind, name, config, secret?, region?} stores a connection, tests it right away and, if ok, syncs it
in the background. Secrets (passwords in DB URLs, tokens) go to a separate SQLite table and are never returned by the API.

Database: strictly read-only (SQLite mode=ro + query_only, Postgres READ ONLY transaction), single SELECT/WITH statements only,
row limit, timeout. The agent reads the schema, proposes its own SELECTs (Grok with the scout system prompt, rule fallback),
runs them and writes the results as signals (kind company) plus a line in the company notes. Every query is an activity.

Python, for other parts:
    from server.slices import suche_connect
    await suche_connect.sync(store, connection_id)                       # re-read a source
    suche_connect.mcp_tools(store)                                       # [{connection_id, connection, tool, description}]
    await suche_connect.use_tool(store, connection_id, tool, args, mission=None)   # call a connected MCP tool -> signal
"""

import asyncio
import json
import re
import sqlite3
import time
import uuid
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from server import demo_assets
from server.models import Staff
from server.store import Store

ROOT = Path(__file__).resolve().parents[2]
DEMO_DB = demo_assets.COMPANY_DB  # Flinkbox demo company (demo/make.py)
ROW_LIMIT = 200
TIMEOUT_S = 5
MAX_QUERIES = 6
MAX_SIGNALS_PER_QUERY = 75
NOTION_VERSION = "2022-06-28"

KINDS = {
    "database": dict(label="Order database", status="ready",
                     fields=[dict(key="url", label="Database address", example=f"sqlite:///{DEMO_DB.relative_to(ROOT)}  or  postgresql://user:pass@host/db", secret_part=True)],
                     note="The agents only read, they never change your data: one question at a time, at most 200 rows, 5 seconds. Works with SQLite and Postgres."),
    "mcp": dict(label="Other tools", status="ready",
                fields=[dict(key="url", label="Server address", example="http://localhost:8000/mcp/"), dict(key="secret", label="Access token (optional)", secret=True)],
                note="Lets the agents use the tools of another system. What they find is kept as a hint for the search."),
    "notion": dict(label="Notion", status="ready",
                   fields=[dict(key="database_id", label="Database ID"), dict(key="secret", label="Access token", secret=True)],
                   note="Reads pages such as recruiting notes or locations, so the agents know them."),
    "sheet": dict(label="Planning sheet", status="ready",
                  fields=[dict(key="url", label="Link to the sheet")], note="Loads your company data from a CSV or a public Google Sheet."),
    "email": dict(label="Mail", status="ready",
                  fields=[dict(key="imap_host", label="Incoming mail server", example="imap.gmail.com"), dict(key="smtp_host", label="Outgoing mail server (optional)", example="smtp.gmail.com"),
                          dict(key="smtp_port", label="Outgoing port (optional)", example="587"),
                          dict(key="user", label="Mail address"), dict(key="from_addr", label="Send as (optional)"),
                          dict(key="secret", label="App password", secret=True)],
                  note="The mail agent reads new mails without marking them as read. It only sends mails after you say yes."),
    "slack": dict(label="Slack", status="ready",
                  fields=[dict(key="url", label="Webhook link", example="https://hooks.slack.com/services/T000/B000/XXXX")],
                  note="Findr posts hires, leavers and test messages to this channel. It only writes, it never reads your Slack."),
}


# ---------- Secrets (server only) ----------


def _secrets(store: Store) -> sqlite3.Connection:
    store.db.execute("create table if not exists connect_secrets (id text primary key, secret text)")
    return store.db


def _put_secret(store: Store, cid: str, secret: str) -> None:
    _secrets(store).execute("insert or replace into connect_secrets values (?, ?)", (cid, secret))
    store.db.commit()


def _secret(store: Store, cid: str) -> str:
    row = _secrets(store).execute("select secret from connect_secrets where id = ?", (cid,)).fetchone()
    return row[0] if row else ""


def _redact(url: str) -> tuple[str, str]:
    """(url without password, password or '')."""
    try:
        parts = urlsplit(url)
    except ValueError:
        return url, ""
    if parts.password:
        host = f"{parts.username}:***@{parts.hostname}" + (f":{parts.port}" if parts.port else "")
        return urlunsplit(parts._replace(netloc=host)), parts.password
    return url, ""


def _full_url(store: Store, c: dict) -> str:
    url = c["config"].get("url", "")
    return url.replace(":***@", f":{_secret(store, c['id'])}@") if ":***@" in url else url


# ---------- Helpers ----------


def _mod(name: str):
    try:
        return __import__(f"server.slices.{name}", fromlist=[name])
    except ImportError:
        return None


async def _activity(store: Store, text: str, cost: float = 0, region: str = "") -> None:
    brain = _mod("suche_brain")
    if brain is not None and cost > 0:
        try:
            await brain.book(store, region, cost, text)
            return
        except Exception as e:  # noqa: BLE001
            print(f"[suche_connect] book: {e!r}")
    await store.add("activities", dict(agent="suche", text=text, cost_eur=round(cost, 4)))


def _region(store: Store, c: dict) -> str:
    if c.get("region"):
        return c["region"]
    needs = [n for n in store.all("needs") if n["required"] > n["available"]]
    return needs[-1]["region"] if needs else "Singapore"


def _role(store: Store, region: str) -> str:
    hirn = _mod("suche_hirn")
    if hirn is not None:
        try:
            return hirn.default_role(store, region)
        except Exception:  # noqa: BLE001
            pass
    return ""


async def _grok(store: Store, region: str, task: str, user: str) -> tuple[dict | None, float]:
    brain, hirn = _mod("suche_brain"), _mod("suche_hirn")
    if brain is None:
        return None, 0.0
    system = task
    if hirn is not None:
        try:
            system = hirn.system_prompt("scout", store, region, _role(store, region)) + "\n\n# Task now\n" + task
        except Exception as e:  # noqa: BLE001
            print(f"[suche_connect] system_prompt: {e!r}")
    return await brain.grok_json(store, system, user)


# ---------- Database (read-only) ----------

FORBIDDEN = re.compile(r"\b(insert|update|delete|drop|alter|create|attach|detach|pragma|vacuum|grant|revoke|truncate|copy|lock|reindex)\b", re.I)


def safe_sql(sql: str) -> str:
    """Only one SELECT/WITH statement, nothing that writes. Raises ValueError otherwise."""
    s = sql.strip().rstrip(";").strip()
    if ";" in s:
        raise ValueError("only one statement allowed")
    if not re.match(r"^(select|with)\b", s, re.I):
        raise ValueError("only SELECT allowed")
    if FORBIDDEN.search(re.sub(r"'[^']*'", "''", s)):
        raise ValueError("statement contains a forbidden keyword")
    return s


class Database:
    """Read-only access to SQLite or Postgres."""

    def __init__(self, url: str):
        self.url = url
        if url.startswith("sqlite:///"):
            path = Path(url.removeprefix("sqlite:///"))
            path = path if path.is_absolute() else ROOT / path
            if not path.exists():
                raise FileNotFoundError(f"no SQLite file at {path}")
            self.flavor = "sqlite"
            self.conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, check_same_thread=False)
            self.conn.execute("pragma query_only = on")
        elif url.startswith(("postgresql://", "postgres://")):
            try:
                import psycopg  # type: ignore
            except ImportError as e:
                raise RuntimeError("Postgres needs psycopg (uv add 'psycopg[binary]')") from e
            self.flavor = "postgres"
            self.conn = psycopg.connect(url, connect_timeout=TIMEOUT_S, options=f"-c statement_timeout={TIMEOUT_S * 1000} -c default_transaction_read_only=on")
            self.conn.read_only = True
        else:
            raise ValueError("URL must start with sqlite:/// or postgresql://")

    def query(self, sql: str, limit: int = ROW_LIMIT) -> list[dict]:
        s = safe_sql(sql)
        wrapped = f"select * from ({s}) as q limit {int(limit)}"
        if self.flavor == "sqlite":
            deadline = time.monotonic() + TIMEOUT_S
            self.conn.set_progress_handler(lambda: 1 if time.monotonic() > deadline else 0, 10_000)
            cur = self.conn.execute(wrapped)
            cols = [d[0] for d in cur.description]
            rows = [dict(zip(cols, r, strict=False)) for r in cur.fetchall()]
            self.conn.set_progress_handler(None, 0)
            return rows
        with self.conn.transaction():
            cur = self.conn.execute(wrapped)
            cols = [d.name for d in cur.description]
            return [dict(zip(cols, r, strict=False)) for r in cur.fetchall()]

    def schema(self) -> dict[str, dict]:
        """{table: {columns: [(name, type)], rows: n, sample: [..]}}"""
        if self.flavor == "sqlite":
            tables = [r[0] for r in self.conn.execute("select name from sqlite_master where type in ('table','view') and name not like 'sqlite_%'")]
            cols = {t: [(r[1], r[2]) for r in self.conn.execute(f'pragma table_info("{t}")')] for t in tables}
        else:
            rows = self.query("select table_name, column_name, data_type from information_schema.columns where table_schema = 'public' order by table_name, ordinal_position", 2000)
            cols = {}
            for r in rows:
                cols.setdefault(r["table_name"], []).append((r["column_name"], r["data_type"]))
        out = {}
        for t, c in list(cols.items())[:30]:
            try:
                n = self.query(f'select count(*) as n from "{t}"')[0]["n"]
                sample = self.query(f'select * from "{t}"', 2)
            except Exception:  # noqa: BLE001
                n, sample = None, []
            out[t] = dict(columns=c, rows=n, sample=sample)
        return out

    def close(self) -> None:
        try:
            self.conn.close()
        except Exception:  # noqa: BLE001
            pass


def _col(cols: list[str], *words: str) -> str | None:
    for w in words:
        for c in cols:
            if c.lower() == w:
                return c
    for w in words:
        for c in cols:
            if w in c.lower():
                return c
    return None


def rule_queries(schema: dict[str, dict], flavor: str = "sqlite") -> list[dict]:
    """Without Grok: recruiting-relevant SELECTs guessed from table and column names."""
    week = (lambda c: f"strftime('%Y-W%W', {c})") if flavor == "sqlite" else (lambda c: f"to_char({c}::date, 'IYYY-\"W\"IW')")
    out = []
    for t, info in schema.items():
        cols = [c for c, _ in info["columns"]]
        name = t.lower()
        region = _col(cols, "region", "city", "ort", "location", "standort", "zone")
        when = _col(cols, "created_at", "date", "day", "datum", "ordered_at", "timestamp", "started_at")
        r = f"{region} as region" if region else "'' as region"
        g = "group by 1" if region else ""
        if any(w in name for w in ("order", "auftr", "job", "delivery", "einsatz")) and when:
            amount = next((c for c in cols if c.lower() in ("orders", "jobs", "deliveries")), None)  # one row can stand for an hour with several orders
            count = f"sum({amount})" if amount else "count(*)"
            out.append(dict(table=t, purpose="jobs per week and region", metric="jobs_per_week",
                            sql=f'select {r}, {week(when)} as period, {count} as jobs_per_week from "{t}" group by 1, 2 order by 2'))
        elif any(w in name for w in ("rider", "driver", "staff", "employee", "personal", "mitarbeit", "fahrer")):
            status = _col(cols, "status", "active", "state")
            left = _col(cols, "left_at", "end_date", "austritt", "terminated_at")
            parts = [f"count(*) as staff_total"]
            if status:
                parts.append(f"sum(case when {status} in ('active', 'aktiv', '1', 1) then 1 else 0 end) as available_staff")
            if left:
                parts.append(f"sum(case when {left} is not null then 1 else 0 end) as staff_left")
            hours = _col(cols, "hours_per_week", "hours", "stunden")
            if hours:
                parts.append(f"round(avg({hours}), 1) as avg_hours_per_week")
            out.append(dict(table=t, purpose="active staff and churn by region", metric="available_staff",
                            sql=f'select {r}, {", ".join(parts)} from "{t}" {g}'))
        elif "shift" in name or "schicht" in name:
            need, fill = _col(cols, "needed", "required", "soll"), _col(cols, "filled", "staffed", "ist")
            if need and fill and when:
                out.append(dict(table=t, purpose="unfilled shifts per week", metric="unfilled_shifts",
                                sql=f'select {r}, {week(when)} as period, sum({need} - {fill}) as unfilled_shifts, sum({need}) as shifts_needed from "{t}" group by 1, 2 order by 2'))
        elif any(w in name for w in ("rating", "review", "bewert", "feedback")):
            stars = _col(cols, "stars", "rating", "score", "sterne")
            if stars:
                if region:
                    out.append(dict(table=t, purpose="average rating by region", metric="avg_rating",
                                    sql=f'select {r}, round(avg({stars}), 2) as avg_rating, count(*) as ratings from "{t}" {g}'))
                else:
                    out.append(dict(table=t, purpose="average rating", metric="avg_rating",
                                    sql=f'select round(avg({stars}), 2) as avg_rating, sum(case when {stars} <= 2 then 1 else 0 end) as bad_ratings, count(*) as ratings from "{t}"'))
    return out[:MAX_QUERIES]


DB_TASK = (
    "You are connected read-only to a company database. Find recruiting-relevant facts: jobs/orders per week and region, "
    "active staff, churn, unfilled shifts, ratings, work locations. Propose up to 6 SQL queries (single SELECT, no writes, "
    "aggregate, group by region and week where possible, name the region column 'region' and the week column 'period'). "
    "Answer only JSON: {\"queries\": [{\"table\": main table, \"purpose\": short English phrase, \"sql\": \"select ...\"}], "
    "\"summary\": one English sentence on what this database tells a recruiter}."
)


def weekly_orders(store: Store, c: dict) -> list[dict]:
    """Orders per week as the connected database has them: [{since, orders}], since being its first day, empty if it has no such table."""
    db = Database(_full_url(store, c))
    try:
        for table, info in db.schema().items():
            cols = [col for col, _ in info["columns"]]
            when = _col(cols, "created_at", "date", "day", "datum", "ordered_at")
            if not when or not any(w in table.lower() for w in ("order", "auftr", "job", "deliver")):
                continue
            amount = f"sum({table})" if table in cols else "count(*)"  # one row per order, or a tally column named like its table
            week = f"strftime('%Y-W%W', {when})" if db.flavor == "sqlite" else f"to_char({when}::date, 'IYYY-\"W\"IW')"
            return [dict(since=str(r["since"])[:10], orders=int(r["orders"] or 0)) for r in db.query(f'select min({when}) as since, {amount} as orders from "{table}" group by {week} order by 1')]
        return []
    finally:
        db.close()


async def connect_demo_company(store: Store) -> None:
    """The demo company starts with its order database and its staff list connected, both read from the files in demo/."""
    import csv

    from server.slices import suche_outcomes

    c = await connect(store, "database", "Flinkbox orders", {"url": demo_assets.db_url()}, region="Singapore", background_sync=False)
    if c["status"] == "ok":
        weeks = weekly_orders(store, c)
        await store.update("connections", c["id"], dict(last_sync=time.time(), note=f"{sum(w['orders'] for w in weeks):,} orders over {len(weeks)} weeks"))
    with demo_assets.STAFF_CSV.open() as f:
        people = suche_outcomes.new_staff(store, list(csv.DictReader(f)), "staff.csv")
    now = time.time()  # in one go: one commit per person would double the time a fresh start takes
    store.db.executemany("insert into items (kind, id, at, body) values ('staff', ?, ?, ?)",
                         [(uuid.uuid4().hex[:8], now + i / 1e6, Staff(**p).model_dump_json()) for i, p in enumerate(people)])
    store.db.commit()


def _schema_text(schema: dict, flavor: str) -> str:
    lines = [f"Dialect: {flavor}"]
    for t, info in schema.items():
        cols = ", ".join(f"{c} {ty}" for c, ty in info["columns"])
        lines.append(f"- {t} ({info['rows']} rows): {cols}. Sample: {json.dumps(info['sample'][:1], default=str)[:300]}")
    return "\n".join(lines)


def rows_to_signals(rows: list[dict], source: str, purpose: str, default_region: str, role: str) -> list[dict]:
    out = []
    for row in rows[-MAX_SIGNALS_PER_QUERY:]:  # queries sort by week, so this keeps the newest
        region = str(row.get("region") or default_region)
        region = {"Wien": "Vienna"}.get(region, region)
        period = str(row.get("period") or "")
        for k, v in row.items():
            if k in ("region", "period") or isinstance(v, bool) or not isinstance(v, (int, float)):
                continue
            out.append(dict(source=source, kind="company", region=region, role=role, metric=k, value=float(v), period=period,
                            url="", note=f"Read-only DB query: {purpose}"))
    return out


def describe(rows: list[dict]) -> str:
    weeks = len({r.get("period") for r in rows if r.get("period")})
    regions = len({r.get("region") for r in rows if r.get("region")})
    parts = [f"{weeks} weeks" if weeks else "", f"{regions} regions" if regions else "", f"{len(rows)} rows" if not weeks else ""]
    return ", ".join(p for p in parts if p) or "no rows"


async def sync_database(store: Store, c: dict, mission: dict | None = None) -> dict:
    region = _region(store, c)
    role = _role(store, region)
    db = Database(_full_url(store, c))
    try:
        schema = db.schema()
        await _activity(store, f"Agent read schema of {c['name']}: {len(schema)} tables ({', '.join(list(schema)[:6])})")
        user = _schema_text(schema, db.flavor)
        if mission:
            user += f"\n\nMission: {mission.get('goal', '')}. {mission.get('instructions', '')}"
        data, cost = await _grok(store, region, DB_TASK, user)
        queries, how = [], "rule"
        if data and isinstance(data.get("queries"), list):
            queries = [q for q in data["queries"] if isinstance(q, dict) and q.get("sql")][:MAX_QUERIES]
            how = "grok"
        if not queries:
            queries = rule_queries(schema, db.flavor)
            how = "rule"
        if cost:
            await _activity(store, f"Agent planned {len(queries)} queries on {c['name']} (Grok)", cost, region)
        source = f"db:{c['name']}"
        done, facts = [], []
        for q in queries:
            try:
                rows = await asyncio.wait_for(asyncio.to_thread(db.query, q["sql"]), TIMEOUT_S + 1)
            except Exception as e:  # noqa: BLE001
                await _activity(store, f"Agent query on {q.get('table', '?')} rejected or failed: {type(e).__name__}: {str(e)[:80]}")
                continue
            signals = rows_to_signals(rows, source, q.get("purpose", ""), region, role)
            for s in signals:
                await store.add("signals", s)
            await _activity(store, f"Agent read table {q.get('table', '?')} ({q.get('purpose', '')}): {describe(rows)} → {len(signals)} signals")
            done.append(dict(table=q.get("table"), purpose=q.get("purpose"), sql=q["sql"], rows=len(rows), signals=len(signals), first=rows[:3]))
            facts.append(_fact(q.get("purpose", ""), rows))
        summary = (data or {}).get("summary") if how == "grok" else ""
        await _company_note(store, c, summary or "; ".join(f for f in facts if f))
        read = f"{sum(d['rows'] for d in done)} rows read from {', '.join(dict.fromkeys(str(d['table']) for d in done))}" if done else "Nothing useful found yet"
        weeks = weekly_orders(store, c)
        if weeks:
            read = f"{sum(w['orders'] for w in weeks):,} orders over {len(weeks)} weeks"
        return dict(how=how, tables=list(schema), queries=done, note=read)
    finally:
        db.close()


def _fact(purpose: str, rows: list[dict]) -> str:
    """Short line for company notes, e.g. 'jobs per week and region: latest 412 (Singapore)'."""
    if not rows:
        return ""
    last = rows[-1]
    nums = [(k, v) for k, v in last.items() if isinstance(v, (int, float)) and k not in ("region", "period")]
    if not nums:
        return ""
    where = f" ({last.get('region')}{', ' + str(last['period']) if last.get('period') else ''})" if last.get("region") else ""
    return f"{purpose}: " + ", ".join(f"{k} {v}" for k, v in nums[:3]) + where


async def _company_note(store: Store, c: dict, text: str) -> None:
    if not text:
        return
    companies = store.all("companies")
    line = f"[{c['name']}] {text}"[:600]
    if companies:
        co = companies[-1]
        notes = "\n".join(n for n in co.get("notes", "").split("\n") if not n.startswith(f"[{c['name']}]"))
        await store.update("companies", co["id"], {"notes": (notes + "\n" + line).strip()})


# ---------- MCP inbound ----------


def _mcp_client(url: str, token: str = ""):
    from fastmcp import Client
    from fastmcp.client.transports import StreamableHttpTransport

    headers = {"Authorization": f"Bearer {token}"} if token else None
    return Client(StreamableHttpTransport(url, headers=headers), timeout=20)


async def sync_mcp(store: Store, c: dict, mission: dict | None = None) -> dict:
    async with _mcp_client(c["config"]["url"], _secret(store, c["id"])) as client:
        tools = await client.list_tools()
    listed = [dict(name=t.name, description=(t.description or "")[:200]) for t in tools]
    await store.update("connections", c["id"], dict(tools=[t["name"] for t in listed], config={**c["config"], "tool_info": listed[:200]}))
    await _activity(store, f"Connected MCP server {c['name']}: {len(listed)} tools ({', '.join(t['name'] for t in listed[:5])}{'…' if len(listed) > 5 else ''})")
    return dict(tools=listed)


def mcp_tools(store: Store) -> list[dict]:
    """All tools of connected MCP servers, for search agents and the Search Lead."""
    out = []
    for c in store.all("connections"):
        if c["kind"] == "mcp" and c["status"] == "ok":
            for t in c["config"].get("tool_info", []) or [dict(name=n, description="") for n in c["tools"]]:
                out.append(dict(connection_id=c["id"], connection=c["name"], tool=t["name"], description=t.get("description", "")))
    return out


async def use_tool(store: Store, connection_id: str, tool: str, args: dict | None = None, mission: dict | None = None) -> dict:
    """Call a tool on a connected MCP server; the result is stored as a signal (kind company) and an activity."""
    c = store.get("connections", connection_id)
    if c is None or c["kind"] != "mcp":
        raise ValueError("no such MCP connection")
    async with _mcp_client(c["config"]["url"], _secret(store, c["id"])) as client:
        res = await client.call_tool(tool, args or {}, raise_on_error=False)
    text = " ".join(getattr(b, "text", "") for b in (res.content or []))
    data = res.structured_content if getattr(res, "structured_content", None) is not None else text
    short = json.dumps(data, ensure_ascii=False, default=str)[:900] if not isinstance(data, str) else data[:900]
    region = _region(store, c)
    await store.add("signals", dict(source=f"mcp:{c['name']}", kind="company", region=region, role=_role(store, region),
                                    metric=tool, value=None, period="", url=c["config"]["url"], note=short))
    why = f" for mission “{mission['goal']}”" if mission else ""
    await _activity(store, f"Agent used tool {tool} on {c['name']}{why}: {len(short)} chars{' (error)' if res.is_error else ''}")
    return dict(tool=tool, error=bool(res.is_error), result=data if not isinstance(data, str) else short)


# ---------- Notion ----------


def _plain(prop: dict) -> str:
    t = prop.get("type")
    v = prop.get(t)
    if t in ("title", "rich_text"):
        return "".join(x.get("plain_text", "") for x in v or [])
    if t in ("select", "status"):
        return (v or {}).get("name", "")
    if t == "multi_select":
        return ", ".join(x.get("name", "") for x in v or [])
    if t in ("number", "checkbox", "url", "email", "phone_number"):
        return "" if v is None else str(v)
    if t == "date":
        return (v or {}).get("start", "")
    return ""


async def sync_notion(store: Store, c: dict, mission: dict | None = None) -> dict:
    token = _secret(store, c["id"])
    if not token:
        raise ValueError("Notion integration token missing")
    async with httpx.AsyncClient(timeout=20) as http:
        r = await http.post(f"https://api.notion.com/v1/databases/{c['config']['database_id']}/query",
                            headers={"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION}, json={"page_size": 50})
        r.raise_for_status()
        pages = r.json().get("results", [])
    region = _region(store, c)
    lines = []
    for p in pages:
        props = {k: _plain(v) for k, v in (p.get("properties") or {}).items()}
        title = next((v for k, v in props.items() if (p["properties"][k].get("type") == "title")), "") or "untitled"
        rest = "; ".join(f"{k}: {v}" for k, v in props.items() if v and v != title)[:400]
        page_region = next((v for k, v in props.items() if k.lower() in ("region", "city", "ort", "standort", "location") and v), region)
        await store.add("signals", dict(source=f"notion:{c['name']}", kind="company", region=page_region, role=_role(store, region),
                                        metric=title[:80], value=None, url=p.get("url", ""), note=rest))
        lines.append(f"{title}: {rest[:120]}")
    await _company_note(store, c, f"{len(pages)} Notion pages: " + " | ".join(lines[:5]))
    await _activity(store, f"Agent read Notion database {c['name']}: {len(pages)} pages → signals")
    return dict(pages=len(pages))


# ---------- Sheet (suche_feeds) ----------


async def sync_sheet(store: Store, c: dict, mission: dict | None = None) -> dict:
    feeds = _mod("suche_feeds")
    if feeds is None or not hasattr(feeds, "connect_source"):
        raise RuntimeError("sheet import (suche_feeds.connect_source) not available yet")
    import inspect

    r = feeds.connect_source(store, c["config"]["url"]) if "store" in inspect.signature(feeds.connect_source).parameters else feeds.connect_source(c["config"]["url"])
    r = await r if inspect.isawaitable(r) else r
    if not isinstance(r, dict):
        return {"result": str(r)[:300]}
    return {**r, "note": f"{r['rows']} rows read"} if "rows" in r else r


# ---------- Test, sync ----------


async def test(store: Store, c: dict) -> str:
    """Quick check without writing anything. Returns a note; raises on failure."""
    if c["kind"] == "database":
        db = Database(_full_url(store, c))
        try:
            schema = await asyncio.to_thread(db.schema)
        finally:
            db.close()
        return f"Read-only {db.flavor}: {len(schema)} tables ({', '.join(list(schema)[:6])})"
    if c["kind"] == "mcp":
        async with _mcp_client(c["config"]["url"], _secret(store, c["id"])) as client:
            tools = await client.list_tools()
        return f"{len(tools)} tools"
    if c["kind"] == "notion":
        token = _secret(store, c["id"])
        if not token:
            raise ValueError("Notion integration token missing")
        async with httpx.AsyncClient(timeout=15) as http:
            r = await http.get(f"https://api.notion.com/v1/databases/{c['config']['database_id']}",
                               headers={"Authorization": f"Bearer {token}", "Notion-Version": NOTION_VERSION})
            r.raise_for_status()
            title = "".join(x.get("plain_text", "") for x in r.json().get("title", []))
        return f"Notion database “{title or c['config']['database_id']}”"
    if c["kind"] == "sheet":
        if _mod("suche_feeds") is None:
            raise RuntimeError("sheet import (suche_feeds) not available yet")
        return "Sheet URL stored"
    if c["kind"] == "email" and (mail := _mod("suche_email")) is not None:
        return await mail.test_connection(store, c)
    if c["kind"] == "slack":
        return await slack_test(store, c)
    raise ValueError(f"{c['kind']} is coming soon")


SLACK_EVENTS = ["candidate.hired", "employee.left"]


async def slack_hook(store: Store, c: dict) -> dict:
    """The automations hook (preset slack) that posts this connection's events; created once per connection."""
    hook = next((h for h in store.all("hooks") if h.get("name") == f"Slack: {c['name']} ({c['id']})"), None)
    return hook or await store.add("hooks", dict(name=f"Slack: {c['name']} ({c['id']})", events=SLACK_EVENTS, url=c["config"]["url"], preset="slack"))


async def slack_test(store: Store, c: dict) -> str:
    """Posts a real test message through the slack hook preset; raises if Slack (or the sandbox) does not answer 2xx."""
    auto = _mod("suche_automations")
    if auto is None:
        raise RuntimeError("automations (suche_automations) not available")
    if not str(c["config"].get("url", "")).startswith(("http://", "https://")):
        raise ValueError("Incoming webhook URL missing")
    hook = await slack_hook(store, c)
    d = await auto.deliver(store, hook, {"event": "findr.test", "at": time.time(),
                                         "data": dict(name="Findr is connected", role="", region=c.get("region") or "", stage="test message")})
    if d["status"] != "ok":
        raise RuntimeError(d["error"] or f"HTTP {d['http_code']}")
    return f"Test message sent (HTTP {d['http_code']}); posts {', '.join(SLACK_EVENTS)}"


async def sync_email(store: Store, c: dict, mission: dict | None = None) -> dict:
    mail = _mod("suche_email")
    if mail is None:
        raise RuntimeError("mailroom (suche_email) not available")
    return await mail.sync_imap(store, c, mission)


SYNC = {"database": sync_database, "mcp": sync_mcp, "notion": sync_notion, "sheet": sync_sheet, "email": sync_email}
_busy: set[str] = set()


async def sync(store: Store, connection_id: str, mission: dict | None = None) -> dict:
    c = store.get("connections", connection_id)
    if c is None:
        raise KeyError(connection_id)
    if c["kind"] not in SYNC:
        return {"status": c["status"], "note": c["note"]}
    if connection_id in _busy:
        return {"status": "busy"}
    _busy.add(connection_id)
    try:
        result = await SYNC[c["kind"]](store, c, mission)
        await store.update("connections", connection_id, dict(status="ok", last_sync=time.time(), **({"note": result["note"]} if result.get("note") else {})))
        return {"status": "ok", **result}
    except Exception as e:  # noqa: BLE001
        note = f"Sync failed: {type(e).__name__}: {str(e)[:160]}"
        await store.update("connections", connection_id, dict(status="error", note=note))
        await _activity(store, f"{c['name']}: {note}")
        return {"status": "error", "note": note}
    finally:
        _busy.discard(connection_id)


async def connect(store: Store, kind: str, name: str, config: dict | None = None, secret: str = "", region: str = "",
                  background_sync: bool = True) -> dict:
    """Store a connection, test it now, sync it in the background if ok. Never returns secrets."""
    if kind not in KINDS:
        raise ValueError(f"unknown kind {kind}")
    config = dict(config or {})
    if KINDS[kind]["status"] == "coming_soon":
        return await store.add("connections", dict(kind=kind, name=name, config={}, status="coming_soon", note=KINDS[kind]["note"], region=region))
    for k in ("secret", "token", "password", "api_key"):
        if k in config:
            secret = secret or str(config.pop(k))
    if "url" in config:
        config["url"], pw = _redact(str(config["url"]))
        secret = secret or pw
    c = await store.add("connections", dict(kind=kind, name=name, config=config, status="testing", region=region))
    if secret:
        _put_secret(store, c["id"], secret)
    try:
        note = await test(store, c)
        c = await store.update("connections", c["id"], dict(status="ok", note=note))
        await _activity(store, f"Connected {KINDS[kind]['label']} “{name}”: {note}")
    except Exception as e:  # noqa: BLE001
        c = await store.update("connections", c["id"], dict(status="error", note=f"Test failed: {type(e).__name__}: {str(e)[:160]}"))
        await _activity(store, f"Connection “{name}” failed: {c['note']}")
        return c
    if background_sync:
        task = asyncio.create_task(sync(store, c["id"]))
        store.running.add(task)
        task.add_done_callback(store.running.discard)
    return c


# ---------- API ----------


class ConnectBody(BaseModel):
    kind: str
    name: str
    config: dict = {}
    secret: str = ""
    region: str = ""


class ToolBody(BaseModel):
    tool: str
    args: dict = {}


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/connect/kinds", operation_id="connect_kinds", description="What a company can connect (database, MCP server, Notion, sheet, Slack) and which fields each needs.")
    async def kinds() -> dict:
        return {**KINDS, "demo": {"kind": "database", "name": "Flinkbox", "config": {"url": f"sqlite:///{DEMO_DB.relative_to(ROOT)}"}}}

    @api.get("/connect", operation_id="list_connections", description="All connected data sources with status and last sync. Secrets are never returned.")
    async def connections() -> list[dict]:
        return store.all("connections")

    @api.post("/connect", operation_id="connect_data_source",
              description="Connect a data source (kind database, mcp, notion, sheet). Tests it immediately and syncs in the background. Databases are read-only.")
    async def add(body: ConnectBody) -> dict:
        try:
            return await connect(store, body.kind, body.name, body.config, body.secret, body.region)
        except ValueError as e:
            raise HTTPException(400, str(e)) from None

    @api.post("/connect/demo", operation_id="connect_demo_database", description="Connect the database of the Flinkbox demo company (food delivery in Singapore, Vienna, Linz) and sync it now.")
    async def demo() -> dict:
        c = await connect(store, "database", "Flinkbox", {"url": f"sqlite:///{DEMO_DB.relative_to(ROOT)}"}, region="Singapore", background_sync=False)
        return {"connection": c, "sync": await sync(store, c["id"]) if c["status"] == "ok" else None}

    @api.get("/connect/{id}/weeks", operation_id="connected_orders_per_week", description="Orders per week in a connected database: [{since, orders}].")
    async def weeks(id: str) -> list[dict]:
        c = store.get("connections", id)
        if c is None or c["kind"] != "database":
            raise HTTPException(404, "database connection not found")
        try:
            return await asyncio.to_thread(weekly_orders, store, c)
        except Exception as e:  # noqa: BLE001
            raise HTTPException(502, f"Could not read the database: {type(e).__name__}") from None

    @api.post("/connect/{id}/test", operation_id="test_connection", description="Test a connection again; for Slack this sends a test message.")
    async def retest(id: str) -> dict:
        c = store.get("connections", id)
        if c is None:
            raise HTTPException(404, "connection not found")
        try:
            note = await test(store, c)
            return await store.update("connections", id, dict(status="ok", note=note))
        except Exception as e:  # noqa: BLE001
            return await store.update("connections", id, dict(status="error", note=f"Test failed: {type(e).__name__}: {str(e)[:160]}"))

    @api.post("/connect/{id}/sync", operation_id="sync_connection", description="Read a connected source again; the agent writes what it finds as signals.")
    async def resync(id: str) -> dict:
        try:
            return await sync(store, id)
        except KeyError:
            raise HTTPException(404, "connection not found") from None

    @api.get("/connect/tools", operation_id="connected_mcp_tools", description="Tools of all connected MCP servers that search agents can use.")
    async def tools() -> list[dict]:
        return mcp_tools(store)

    @api.post("/connect/{id}/tool", operation_id="use_connected_tool", description="Call a tool on a connected MCP server; the result becomes a signal.")
    async def tool(id: str, body: ToolBody) -> dict:
        try:
            return await use_tool(store, id, body.tool, body.args)
        except ValueError as e:
            raise HTTPException(404, str(e)) from None

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change
