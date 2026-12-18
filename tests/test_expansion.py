from fastapi.testclient import TestClient

from server.main import build


def test_expansion_mixes_live_data_over_the_seed(tmp_path, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "")
    with TestClient(build(str(tmp_path / "t.db"))) as web:
        web.post("/api/needs", json={"region": "Wien", "role": "Rider", "required": 10, "available": 4, "start": "2027-01-11", "reason": "x"})
        web.post("/api/candidates", json={"name": "Eva Test", "role": "Rider", "region": "Wien", "source": "x", "source_url": "", "why": "", "stage": "hired"})
        x = web.get("/api/management/expansion").json()
        vienna = next(m for c in x["countries"] for m in c["markets"] if m["city"] == "Vienna")
        assert vienna["source"] == "live" and vienna["open_roles"] == 6 + 5  # 5 offen aus dem Seed (Vienna 14/9) and vienna["hired"] >= 1
        assert any(c["source"] == "live" and c["market"] == "Vienna" for c in x["candidates"])
        assert next(c for c in x["countries"] if c["code"] == "ES")["source"] == "seed"

        r = web.post("/api/management/expansion/plan", json={"country": "CZ", "city": "Plzeň", "role": "Courier", "start": "2027-05-01", "budget": 3000})
        assert r.status_code == 200 and r.json()["plan"]["region"] == "Plzeň"
        cz = next(c for c in web.get("/api/management/expansion").json()["countries"] if c["code"] == "CZ")
        plzen = next(m for m in cz["markets"] if m["city"] == "Plzeň")
        assert plzen["source"] == "live" and plzen["monthly_budget_eur"] == 3000
        assert web.post("/api/management/expansion/plan", json={"country": "Atlantis", "city": "X"}).status_code == 400
