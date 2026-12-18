"""Demo data per industry, so that the search runs without keys in every case.

`pick(region, role)` finds the matching case by keyword, else Food-Rider Singapore (the demo case).
Each case: company data as CSV, candidates, competitors and signals in `demo/cases/` (`<csv>` and `<id>.json`).
"""

import json
from pathlib import Path

from server import demo_assets
from server.store import Store

ROOT = Path(__file__).resolve().parents[2] / "data"

CASES = [
    dict(id="singapore_rider", label="Food-Rider Singapore", region="Singapore", role="Food-Rider", csv="demo_firma_singapore_rider.csv",
         roles=["rider", "food", "essen", "liefer", "foodora", "wolt", "grab", "foodpanda", "fahrradbote", "kurier", "bote"], regions=["singapore"]),
    dict(id="singapore_pv", label="PV installer Singapore", region="Singapore", role="PV-Monteur", csv="demo_firma_singapore_pv.csv",
         roles=["pv", "photovolt", "solar", "elektr", "monteur", "montage", "dach"], regions=["singapore", "jurong", "tampines"]),
    dict(id="wien_rider", label="Food-Rider Vienna", region="Vienna", role="Food-Rider", csv="demo_firma_wien_rider.csv",
         roles=["rider", "food", "essen", "liefer", "foodora", "wolt", "grab", "foodpanda", "fahrradbote", "kurier", "bote"], regions=["wien", "vienna", "favoriten", "leopoldstadt", "fünfhaus"]),
    dict(id="wien_rettung", label="Paramedic ambulance Vienna", region="Vienna", role="Sanitäter", csv="demo_firma_wien_rettung.csv",
         roles=["sanit", "rettung", "notfall", "nfs", "krankentransport", "rotes kreuz", "samariter"], regions=["wien", "vienna"]),
    dict(id="waldviertel_zustellung", label="Delivery driver Waldviertel", region="Waldviertel", role="Zusteller", csv="demo_firma_waldviertel_zustellung.csv",
         roles=["zustell", "paket", "post", "dhl", "fahrer", "depot", "logistik"], regions=["waldviertel", "zwettl", "gmünd", "horn", "waidhofen", "krems", "niederösterreich"]),
]
DEFAULT = "singapore_rider"


def _score(case: dict, region: str, role: str) -> int:
    region, role = region.lower(), role.lower()
    return 3 * any(k in role for k in case["roles"]) + any(k in region for k in case["regions"])


def _load(case: dict) -> dict:
    data = demo_assets.case(case["id"])
    if "signals" not in data:  # Singapore-PV: Signale liegen in fallback_signals.json
        data["signals"] = json.loads((ROOT / "inbound" / "fallback_signals.json").read_text())
    return {**{k: case[k] for k in ("id", "label", "region", "role")}, **data, "csv": demo_assets.CASES / case["csv"]}


def _from_mission(region: str, role: str, mission: dict | None) -> tuple[str, str]:
    """Missions-Kontext vom Chef (goal, instructions, budget_eur, optional region/role/case): ergänzt fehlende Angaben."""
    if not mission:
        return region or "", role or ""
    text = f"{mission.get('goal', '')} {mission.get('instructions', '')}"
    return region or mission.get("region") or text, f"{role or mission.get('role') or ''} {text}"


def pick(region: str = "", role: str = "", mission: dict | None = None) -> dict:
    """Bester Fall für region/role: dict mit id, label, region, role, candidates, competitors, signals{market,jobs}, csv (Path).

    mission (optional, vom Chef-Agent): goal/instructions werden mit nach Stichworten durchsucht; mission["case"] wählt
    einen Fall direkt (id aus list_cases()). Demo-Daten kosten nichts, budget_eur wird nicht gebraucht.
    """
    if mission and (case := next((c for c in CASES if c["id"] == mission.get("case")), None)):
        return _load(case)
    region, role = _from_mission(region, role, mission)
    best = max(CASES, key=lambda c: _score(c, region, role))
    if _score(best, region, role) == 0:
        best = next(c for c in CASES if c["id"] == DEFAULT)
    return _load(best)


def list_cases() -> list[dict]:
    return [{k: c[k] for k in ("id", "label", "region", "role")} for c in CASES]


NEEDS = {
    "singapore_rider": dict(required=9, available=6, start="2027-01-11", reason="Orders in Tanjong Pagar, Jurong East and Bugis rise to about 44 shifts a week, 6 riders cover 30."),
    "singapore_pv": dict(required=6, available=1, start="2027-02-01", reason="40 installations a week, one person does 7."),
    "wien_rider": dict(required=14, available=8, start="2027-01-11", reason="Evening peaks in Vienna 2, 10 and 15 need about 70 shifts a week, 8 riders cover 40."),
    "wien_rettung": dict(required=30, available=23, start="2027-02-01", reason="About 63 shifts a week around the clock, 23 paramedics do not cover every night."),
    "waldviertel_zustellung": dict(required=15, available=11, start="2027-01-04", reason="About 45 routes a week from the Zwettl and Gmünd depots, 11 drivers cover 33."),
}


async def ensure_demo_need(store: Store, mission: dict | None = None) -> dict:
    """Legt den Demo-Bedarf des passenden Falls an (ohne mission: Food-Rider Singapore), falls es keinen mit Region und Rolle gibt."""
    case = pick(mission=mission) if mission else pick()
    for n in store.all("needs"):
        if n.get("region") == case["region"] and n.get("role", "").lower() == case["role"].lower():
            return n
    return await store.add("needs", dict(region=case["region"], role=case["role"], **NEEDS[case["id"]]))
