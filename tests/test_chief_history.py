from fastapi.testclient import TestClient

from server.main import build


def test_chief_chat_survives_a_reload_until_a_new_conversation(tmp_path, monkeypatch):
    monkeypatch.setenv("XAI_API_KEY", "")
    with TestClient(build(str(tmp_path / "t.db"))) as web:
        r = web.post("/api/management/chat", json={"audience": "board", "messages": [{"role": "user", "content": "Where do we stand?"}]})
        assert r.status_code == 200
        h = web.get("/api/chief/history?audience=board").json()
        assert [m["role"] for m in h["messages"]] == ["user", "assistant"]
        assert h["messages"][1]["text"] == r.json()["reply"]
        assert web.get("/api/chief/history?audience=operator").json()["messages"] == []

        web.post("/api/chief/history", json={"audience": "board", "role": "user", "text": "spoken elsewhere"})
        assert len(web.get("/api/chief/history?audience=board").json()["messages"]) == 3

        new = web.post("/api/chief/history/new?audience=board").json()
        h = web.get("/api/chief/history?audience=board").json()
        assert h["conversation_id"] == new["conversation_id"] and h["messages"] == []
