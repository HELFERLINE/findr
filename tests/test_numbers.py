"""The same numbers on every page: after a fresh start, after the decisions demo, and after one hire."""

from fastapi.testclient import TestClient

from server.main import build


def numbers(web) -> dict[str, dict[str, float]]:
    """number -> page -> value, read the way each page reads it."""
    def get(path):
        r = web.get(path)
        assert r.status_code == 200, (path, r.text[:200])
        return r.json()

    o, x, hire, people = get("/api/management/overview"), get("/api/management/expansion"), get("/api/auswertung/bedarf"), get("/api/candidates")
    health, value, acts = get("/api/management/chief/health"), get("/api/suche/value"), get("/api/activities")
    countries, regions = x["countries"], o["regions"]
    markets = [m for c in countries for m in c["markets"]]
    return {
        "missing": {"Dashboard": o["people"]["missing"], "Dashboard rows": sum(r["missing"] for r in regions), "Kiosk countries": sum(c["missing"] for c in o["countries"]),
                    "Offices": sum(r["open"] for r in hire), "Expansion": sum(c["open_roles"] for c in countries), "Expansion cities": sum(m["open_roles"] for m in markets)},
        "needed": {"Dashboard": o["people"]["needed"], "Offices": sum(r["needed"] for r in hire)},
        "hired": {"Dashboard": o["people"]["hired"], "Dashboard rows": sum(r["hired"] for r in regions), "Map": o["funnel"]["hired"], "Offices": sum(r["hired"] for r in hire),
                  "Expansion": sum(c["hired"] for c in countries), "Expansion people": sum(c["stage"] == "hired" for c in x["candidates"]),
                  "Pipeline": sum(p["stage"] == "hired" for p in people), "Data": value["hired"]},
        "candidates": {"Dashboard": o["people"]["found"], "Dashboard rows": sum(r["candidates"] for r in regions), "Map": o["funnel"]["found"], "Platforms": sum(p["found"] for p in o["platforms"]),
                       "Expansion": sum(c["candidates"] for c in countries), "Expansion people": len(x["candidates"]), "Pipeline": len(people), "Data": value["candidates"]},
        "approved": {"Dashboard": o["approved_eur"], "Budget rows": sum(r["approved_eur"] for r in regions), "Kiosk countries": sum(c["approved_eur"] for c in o["countries"])},
        "spent": {"Dashboard": o["spent_eur"], "by agent": round(sum(o["spent_by_agent"].values()), 2), "Team": round(sum(a["cost_eur"] for a in acts), 2)},
        "waiting": {"Dashboard": o["waiting"], "Chief Agent": health["waiting"]},
    }


def agree(web, when: str) -> dict[str, float]:
    seen = numbers(web)
    print(f"\n{when}")
    for name, pages in seen.items():
        print(f"  {name:<11}{next(iter(pages.values())):>9}  {'same on' if len(set(pages.values())) == 1 else 'DIFFERENT:'} {', '.join(pages) if len(set(pages.values())) == 1 else pages}")
    assert {k: v for k, v in seen.items() if len(set(v.values())) > 1} == {}
    return {k: next(iter(v.values())) for k, v in seen.items()}


def settle(web) -> None:
    """Waits until no slice is still reacting to a change."""
    async def idle():
        import asyncio
        store, deadline = web.app.state.store, asyncio.get_running_loop().time() + 60
        while (busy := [t for t in store.running if not t.done()]) and asyncio.get_running_loop().time() < deadline:
            await asyncio.wait(busy, timeout=5)
    web.portal.call(idle)


def test_every_page_shows_the_same_numbers(tmp_path, monkeypatch):
    for key in ("XAI_API_KEY", "OPENROUTER_API_KEY"):
        monkeypatch.setenv(key, "")
    monkeypatch.setenv("LLM_API", "0")
    monkeypatch.setenv("INBOUND_AUTO", "0")
    with TestClient(build(str(tmp_path / "t.db"))) as web:
        settle(web)
        fresh = agree(web, "after a fresh start")

        budget = next(d for d in web.get("/api/decisions").json() if d["kind"] == "budget" and d["chosen"] is None)
        assert web.patch(f"/api/decisions/{budget['id']}", json={"chosen": 0}).status_code == 200
        settle(web)
        chosen = agree(web, "after choosing a budget")
        assert chosen["approved"] == fresh["approved"] + budget["options"][0]["cost_eur"]

        assert web.post("/api/entscheiden/demo").status_code == 200
        settle(web)
        before = agree(web, "after the decisions demo")

        ask = next(d for d in web.get("/api/decisions").json() if d["kind"] == "hire" and d["chosen"] is None)
        assert web.patch(f"/api/decisions/{ask['id']}", json={"chosen": 0}).status_code == 200
        settle(web)
        after = agree(web, "after hiring one person at home")
        assert (after["hired"], after["missing"], after["needed"]) == (before["hired"] + 1, before["missing"] - 1, before["needed"])

        abroad = next(c for c in web.get("/api/candidates").json() if c["region"] == "Berlin" and c["stage"] == "interviewed")
        assert web.patch(f"/api/candidates/{abroad['id']}", json={"stage": "hired"}).status_code == 200
        settle(web)
        last = agree(web, "after hiring one person in Berlin")
        assert (last["hired"], last["missing"], last["needed"]) == (after["hired"] + 1, after["missing"] - 1, after["needed"])
