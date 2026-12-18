"""Demo assets: every example input lives in `demo/` (see demo/README.md), nothing is hard-coded in the slices.

Paths and loaders for the slices, static mounts (/demo-company/, /demo/...) and examples(), the asset values behind
the "Use example" buttons in onboarding (served with the sandbox values by GET /api/demo/examples in demo_sandbox).
"""

import json
from email import policy
from email.parser import BytesParser
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo"
WEBSITE = DEMO / "company-website"
COMPANY_DB = DEMO / "company.sqlite"
STAFF_CSV = DEMO / "staff.csv"
SHEET_CSV = DEMO / "sheet.csv"
TALENTS = DEMO / "talents.json"
INBOX = DEMO / "inbox"
CASES = DEMO / "cases"
SERVED = {"sheet.csv": SHEET_CSV, "staff.csv": STAFF_CSV, "talents.json": TALENTS}


def db_url(path: Path = COMPANY_DB) -> str:
    """sqlite URL relative to the repo root (the server runs from there), as the connectors expect it."""
    return f"sqlite:///{path.relative_to(ROOT)}"


def talents() -> dict:
    return json.loads(TALENTS.read_text())


def case(name: str) -> dict:
    return json.loads((CASES / f"{name}.json").read_text())


def _text(part) -> str:
    return part.get_content() if part.get_content_maintype() == "text" else ""


def inbox() -> list[dict]:
    """The demo inbox (demo/inbox/*.eml) as {from, to, subject, text, attachments[{name, text}]}."""
    out = []
    for path in sorted(INBOX.glob("*.eml")):
        msg = BytesParser(policy=policy.default).parsebytes(path.read_bytes())
        body = msg.get_body(preferencelist=("plain",))
        atts = [dict(name=a.get_filename() or "attachment", text=_text(a).rstrip("\n")) for a in msg.iter_attachments()]
        out.append({"from": str(msg["from"]), "to": str(msg["to"]), "subject": str(msg["subject"]),
                    "text": _text(body).strip() if body else "", **({"attachments": atts} if atts else {})})
    return out


def examples(base: str) -> dict:
    """Onboarding example values for the demo assets; demo_sandbox adds the mail and Slack sandbox (GET /api/demo/examples)."""
    base = base.rstrip("/")
    return dict(company="Flinkbox", website=f"{base}/demo-company/", database=f"sqlite:///{COMPANY_DB}",
                sheet=f"{base}/demo/sheet.csv", staff_csv=f"{base}/demo/staff.csv", mcp=f"{base}/mcp/suche/",
                goal="Hire 12 food riders in Singapore by February")


def mount(app: FastAPI) -> None:
    """Call before mounting "/": serves the demo website and the demo files."""
    app.mount("/demo-company", StaticFiles(directory=WEBSITE, html=True))
    for name, path in SERVED.items():  # one route per file, so /demo/mail and /demo/slack stay free for the sandbox
        app.add_api_route(f"/demo/{name}", lambda path=path: FileResponse(path), methods=["GET"], include_in_schema=False)
    app.add_api_route("/demo/inbox.json", inbox, methods=["GET"], include_in_schema=False)


# ---------- Flinkbox markets from the company database ----------

MARKETS = {  # live Flinkbox markets in demo/company.sqlite: country code, country, coordinates
    "Singapore": ("SG", "Singapore", (1.2903, 103.8520)), "Vienna": ("AT", "Austria", (48.2082, 16.3738)),
    "Berlin": ("DE", "Germany", (52.52, 13.405)), "London": ("GB", "United Kingdom", (51.5072, -0.1276)),
    "New York": ("US", "United States", (40.7128, -74.006)),
}


def markets() -> dict[str, dict]:
    """Per city from demo/company.sqlite: riders (active, total), open evening shifts in the last week, applications,
    restaurants (partners), revenue of the last 4 weeks in EUR, last day with data."""
    import sqlite3

    db = sqlite3.connect(f"file:{COMPANY_DB}?mode=ro", uri=True)
    try:
        last = db.execute("select max(day) from orders").fetchone()[0]
        q = lambda sql, *a: dict(db.execute(sql, a).fetchall())  # noqa: E731
        active = q("select city, sum(status = 'active') from riders group by city")
        total = q("select city, count(*) from riders group by city")
        unfilled = q("select city, sum(unfilled) from shifts where day > date(?, '-7 days') group by city", last)
        shifts = q("select city, sum(needed) from shifts where day > date(?, '-7 days') group by city", last)
        apps = q("select city, count(*) from applications group by city")
        partners = q("select city, sum(status = 'partner') from restaurants group by city")
        revenue = q("select city, round(sum(orders * avg_value_eur)) from orders where day > date(?, '-28 days') group by city", last)
    finally:
        db.close()
    return {c: dict(city=c, code=m[0], country=m[1], ll=list(m[2]), riders_active=int(active.get(c) or 0), riders=int(total.get(c) or 0),
                    open_shifts_week=int(unfilled.get(c) or 0), shifts_week=int(shifts.get(c) or 0), applications=int(apps.get(c) or 0), partners=int(partners.get(c) or 0),
                    revenue_eur_4w=int(revenue.get(c) or 0), last_day=last)
            for c, m in MARKETS.items()}


def open_roles(m: dict) -> int:
    """Riders missing in a market: open shifts of the last week, one rider covers 5."""
    return max(1, round(m["open_shifts_week"] / 5))


def need_numbers(city: str) -> dict | None:
    """required, available, jobs per week and reason for a seed need, from the company database (None if no data)."""
    m = markets().get(city)
    if m is None:
        return None
    return dict(required=m["riders_active"] + open_roles(m), available=m["riders_active"], jobs=m["shifts_week"],
                reason=f"{m['shifts_week']} shifts last week, {m['open_shifts_week']} stayed open; {m['riders_active']} active riders, every 5 open shifts need one more.")
