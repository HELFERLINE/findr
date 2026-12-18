"""What is coming up for hiring: plans that were entered, the need in the other places, holidays and exam periods."""

import json
from datetime import date
from pathlib import Path

from server.store import Store

DATA = Path(__file__).resolve().parents[2] / "data"
CALENDAR = json.loads((DATA / "research" / "calendar.json").read_text())
HORIZON_DAYS = 365


def coming(store: Store) -> list[dict]:
    """Nach Datum. `people` sind fehlende Leute, null wenn unbekannt."""
    today, places, out = date.today(), set(), []
    for p in store.all("plans"):
        need = next((n for n in reversed(store.all("needs")) if n["region"] == p["region"] and p.get("role", "") in ("", n["role"])), None)
        start = p["start"] or (need["start"] if need else "")
        if not start or start[:10] in ("", None):
            continue
        places.add(p["region"].lower())
        out.append(dict(id=p["id"], kind="plan", title=p["text"], place=p["region"], start=start[:10], end="", note="", example=False, people=need and max(0, need["required"] - need["available"])))
    return sorted([x for x in out if x["start"] >= today.isoformat()] + examples(today, places, store.all("needs")), key=lambda x: x["start"])


def examples(today: date, taken: set[str], needs: list[dict]) -> list[dict]:
    def ahead(day: str) -> bool:
        return 0 <= (date.fromisoformat(day) - today).days <= HORIZON_DAYS

    def entry(kind: str, title: str, place: str, start: str, end: str = "", note: str = "", people: int | None = None) -> dict:
        return dict(id=f"{kind}-{place}-{start}", kind=kind, title=title, place=place, start=start, end=end, note=note, example=True, people=people)

    out = [entry("market", f"{n['role']}s for {n['region']}", n["region"], n["start"], people=max(0, n["required"] - n["available"]))
           for n in needs if n["start"] and ahead(n["start"]) and n["region"].lower() not in taken]
    out += [entry("event", name, "Singapore", start, end, "More orders") for start, end, name in CALENDAR["events"]["Singapore"] if ahead(start)]
    for start, end in CALENDAR["university_by_region"]["Singapore"]["exam_ranges"]:
        days = next((f"{y}-{start}", f"{y}-{end}") for y in (today.year, today.year + 1) if f"{y}-{start}" >= today.isoformat())
        out.append(entry("exams", "University exams", "Singapore", *days, "Fewer students ride"))
    return out
