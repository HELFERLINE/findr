from fastapi.testclient import TestClient

from server.main import build


def budget(need_id, cost):
    return dict(kind="budget", question="How?", reason="", need_id=need_id, options=[dict(label="A", cost_eur=cost, weeks=2, detail="")], chosen=0)


def test_a_newer_budget_replaces_the_old_one_for_the_same_need(tmp_path):
    with TestClient(build(str(tmp_path / "t.db"))) as web:
        region = dict(role="Food-Rider", required=3, available=0, start="2027-01-11", reason="")
        one = web.post("/api/needs", json=dict(region="Linz", **region)).json()["id"]
        two = web.post("/api/needs", json=dict(region="Bern", **region)).json()["id"]
        for need_id, cost in [(one, 4230), (one, 2190), (two, 500)]:
            assert web.post("/api/decisions", json=budget(need_id, cost)).status_code == 200
        seen = web.get("/api/management/overview").json()
        rows = {r["region"]: r["approved_eur"] for r in seen["regions"]}
        assert (rows["Upper Austria"], rows["Bern"]) == (2190, 500)
        assert seen["approved_eur"] == sum(rows.values())
