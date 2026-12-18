from datetime import date

from fastapi.testclient import TestClient

from server.main import build
from server.slices.management_health import health


def test_chief_health_counts_what_waits_and_what_is_urgent(tmp_path):
    with TestClient(build(str(tmp_path / "t.db"))) as web:
        store = web.app.state.store
        for d in web.get("/api/decisions").json():
            web.patch(f"/api/decisions/{d['id']}", json={"chosen": 0})
        calm = web.get("/api/management/chief/health").json()
        assert calm["waiting"] == 0 and calm["headline"] == "Nothing waiting for you"

        need = web.post("/api/needs", json={"region": "London", "role": "Rider", "required": 9, "available": 6, "start": "2027-01-11", "reason": "x"}).json()
        option = {"label": "Job ad", "cost_eur": 800, "weeks": 4, "detail": ""}
        web.post("/api/decisions", json={"kind": "budget", "question": "Budget for London?", "reason": "r", "options": [option, {**option, "weeks": 8}], "need_id": need["id"]})
        h = health(store, today=date(2026, 12, 10))
        assert h["waiting"] == 1 and h["urgent"] == 1 and h["items"][0]["deadline"] == "2026-12-14"
        assert "1 urgent: budget €800 for London by" in h["headline"]
        assert calm["stress"] < 0.35 < h["stress"]
        assert health(store, today=date(2026, 11, 1))["urgent"] == 0
        assert web.get("/api/management/overview").json()["chief"]["waiting"] == 1
