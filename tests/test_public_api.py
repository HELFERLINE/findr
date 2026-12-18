from fastapi.testclient import TestClient
from server.main import build


def test_public_api_needs_a_key(tmp_path):
    with TestClient(build(str(tmp_path / "t.db"))) as web:
        assert web.get("/api/v1/needs").status_code == 401
        key = web.post("/api/public_api/keys", json={"name": "ci"}).json()
        h = {"Authorization": f"Bearer {key['key']}"}
        assert web.get("/api/v1/needs", headers=h).status_code == 200
        assert "key" not in web.get("/api/public_api/keys").json()[0]
        assert "/api/v1/needs" in web.get("/openapi.json").json()["paths"]
        d = web.get("/api/v1/decisions", headers=h).json()[0]
        assert web.post(f"/api/v1/decisions/{d['id']}/answer", json={"chosen": 0}, headers=h).json()["chosen"] == 0
        web.delete(f"/api/public_api/keys/{key['id']}")
        assert web.get("/api/v1/needs", headers=h).status_code == 401
