from functools import partial

from fastapi.testclient import TestClient

from server.main import build
from server.slices.management_orders import recruiting, snapshot


def test_orders_move_and_long_waits_call_for_riders(tmp_path):
    with TestClient(build(str(tmp_path / "t.db"))) as web:
        data = web.get("/api/management/orders").json()
        names = {r["name"] for r in data["regions"]}
        assert {"Singapore", "Vienna", "London", "Paris"} <= names
        assert data["totals"]["open"] > 100 and len(data["orders"]) > 100
        assert all(len(o) == len(data["fields"]) for o in data["orders"])

        store = web.app.state.store
        def at(now):  # in the server's thread, the database connection is not for two at once
            return web.portal.call(partial(snapshot, store, now=now))

        a, b = at(1_800_000_000), at(1_800_000_000 + 120)
        assert a == at(1_800_000_000)  # same time, same world
        ids_a, ids_b = {o[0] for o in a["orders"]}, {o[0] for o in b["orders"]}
        assert ids_b - ids_a and ids_a - ids_b  # new orders came in, old ones left the map

        home = next(r for r in a["regions"] if r["name"] == "Singapore")
        assert home["recruiting"]["need"]["role"] == "Food-Rider"
        fc = home["forecast"]
        assert fc["source"] == "forecast" and fc["shifts"] == 44 and fc["riders"] == 9 and fc["start"] == "2027-01-11"
        assert "44 shifts/week expected → 9 riders wanted" in fc["text"]

    region = {"promised": 35}
    calm = recruiting(region, avg_wait=22, satisfaction=4.6, late_share=0.02)
    busy = recruiting(region, avg_wait=41, satisfaction=3.4, late_share=0.3)
    assert calm["riders"] == 0 and calm["level"] == "steady"
    assert busy["riders"] >= 5 and busy["level"] == "up" and "+" in busy["text"]
