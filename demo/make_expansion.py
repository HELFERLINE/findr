"""Puts the live Flinkbox markets from demo/company.sqlite into data/expansion/europe.json (deterministic).

Live markets (Vienna, Berlin, London, New York, Singapore) take hired, candidates, open roles and revenue from the company
database via server.demo_assets.markets(); all other markets stay "planned"/roll-out examples without data.
Run from the repo root: uv run python demo/make_expansion.py
"""

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server import demo_assets  # noqa: E402

OUT = ROOT / "data" / "expansion" / "europe.json"
DONE = [dict(name=n, date=d, done=True) for n, d in [("Market study", "2025-09-01"), ("Local lead hired", "2025-10-15"),
                                                      ("First 10 people hired", "2025-12-01"), ("Go-live", "2026-01-15")]]
NEW = {"SG": dict(code="SG", name="Singapore", owner="Wei Ling Tan", launch="2026-11-02"),
       "US": dict(code="US", name="United States", owner="Maya Brooks", launch="2025-06-01")}


def main() -> None:
    data = json.loads(OUT.read_text())
    by_code = {c["code"]: c for c in data["countries"]}
    for code, info in NEW.items():
        if code not in by_code:
            by_code[code] = dict(**info, status="live", progress=100, revenue_eur=0, open_roles=0, candidates=0, hired=0, markets=[])
    live = demo_assets.markets()
    for city, m in live.items():
        c = by_code[m["code"]]
        mk = next((x for x in c["markets"] if x["city"] == city), None)
        if mk is None:
            mk = dict(id=f"{m['code']}-{len(c['markets'])}", country=m["code"], city=city, ll=m["ll"], milestones=DONE)
            c["markets"].insert(0, mk)
        mk.update(status="live", progress=100, hired=m["riders_active"], candidates=m["applications"],
                  open_roles=demo_assets.open_roles(m), source="company.sqlite")
    for code in {m["code"] for m in live.values()}:
        c = by_code[code]
        db = [x for x in c["markets"] if x.get("source") == "company.sqlite"]
        c.update(status="live", progress=max(c.get("progress", 0), 100 if len(db) == len(c["markets"]) else c.get("progress", 0)),
                 hired=sum(x["hired"] for x in db), candidates=sum(x["candidates"] for x in db), open_roles=sum(x["open_roles"] for x in db),
                 revenue_eur=sum(live[x["city"]]["revenue_eur_4w"] for x in db))
    order = ["SG", "AT", "US", "GB", "DE"]
    data["countries"] = sorted(by_code.values(), key=lambda c: order.index(c["code"]) if c["code"] in order else len(order))
    OUT.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print({c: (m["riders_active"], m["applications"]) for c, m in live.items()})


if __name__ == "__main__":
    main()
