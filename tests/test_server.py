from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

from server.main import build


def test_a_change_reaches_the_list_and_every_slice(tmp_path):
    app, seen = build(str(tmp_path / "t.db")), []

    async def listen(kind, item):
        seen.append((kind, item["chosen"]))

    with TestClient(app) as web:
        app.state.store.listeners.append(listen)
        decision = web.get("/api/decisions").json()[0]
        assert web.patch(f"/api/decisions/{decision['id']}", json={"chosen": 1}).json()["chosen"] == 1
        assert web.get("/api/decisions").json()[0]["chosen"] == 1
        assert seen == [("decisions", 1)]


def test_parallel_readers_all_get_an_answer(tmp_path):
    with TestClient(build(str(tmp_path / "t.db"))) as web, ThreadPoolExecutor(16) as pool:
        assert {r.status_code for r in pool.map(lambda _: web.get("/api/candidates"), range(200))} == {200}


def test_bad_input_is_refused(tmp_path):
    with TestClient(build(str(tmp_path / "t.db"))) as web:
        assert web.post("/api/candidates", json={"name": "X"}).status_code == 422
        assert web.patch("/api/candidates/nope", json={}).status_code == 404


def test_agents_get_the_same_functions_over_mcp(tmp_path):
    with TestClient(build(str(tmp_path / "t.db"))) as web:
        start = {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}}}
        head = {"accept": "application/json, text/event-stream"}
        first = web.post("/mcp/", json=start, headers=head)
        assert first.status_code == 200
        head["mcp-session-id"] = first.headers["mcp-session-id"]
        web.post("/mcp/", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers=head)
        tools = web.post("/mcp/", json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"}, headers=head).text
        assert "ask_decision" in tools and "list_candidates" in tools
        assert not any(f'"{name}"' in tools for name in ("update_decision", "update_mandate", "add_mandate", "update_candidate"))  # nur ein Mensch entscheidet und stellt ein
