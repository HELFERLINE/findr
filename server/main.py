"""One server for all parts: REST under /api, the same functions as MCP tools under /mcp."""

import asyncio
import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.responses import Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastmcp import FastMCP
from fastmcp.server.providers.openapi import MCPType, RouteMap

from server import demo_assets, reset, seed
from server.models import KINDS
from server.slices import auswertung, chief_history, demo_sandbox, entscheiden, expansion, gespraech, management, public_api, spur, suche, suche_mcp
from server.store import Store, as_events

SLICES = [auswertung, suche, gespraech, management, entscheiden, chief_history, expansion, spur, demo_sandbox, public_api]


async def stop_background(store: Store, timeout: float = 3) -> None:
    """Beim Shutdown (auch --reload): alle Hintergrund-Tasks der Teile canceln und Grok-CLI-Prozesse killen,
    damit der alte Prozess nicht in „Shutting down“ hängen bleibt."""
    here = os.path.dirname(os.path.abspath(__file__))
    me = asyncio.current_task()

    def ours(t: asyncio.Task) -> bool:
        code = getattr(t.get_coro(), "cr_code", None)
        return code is not None and code.co_filename.startswith(here)

    tasks = {t for t in asyncio.all_tasks() if t is not me and not t.done() and ours(t)} | {t for t in store.running if not t.done()}
    try:
        from server.slices import suche_llm

        suche_llm.kill_all()
    except Exception:  # noqa: BLE001
        pass
    for t in tasks:
        t.cancel()
    if tasks:
        await asyncio.wait(tasks, timeout=timeout)
    print(f"[server] shutdown: cancelled {len(tasks)} background tasks")


# Was nur ein Mensch darf, in der Web-App: Fragen beantworten, Mandate geben, Anzeigen schalten, Gespräche bewerten, Leute einstellen oder absagen, alles zurücksetzen.
# Agents fragen über MCP mit ask_decision und warten mit wait_for_decision.
HUMAN_ONLY = [RouteMap(methods=["POST", "PATCH", "DELETE"], pattern=r"^/api/(decisions|mandates|candidates|channels|interviews|reset|entscheiden/zuruecknehmen|entscheiden/rueckgaengig)(/|$)", mcp_type=MCPType.EXCLUDE)]


def crud(store: Store, kind: str) -> APIRouter:
    router, model, one = APIRouter(tags=[kind]), KINDS[kind], kind.rstrip("s") if kind != "activities" else "activity"

    @router.get(f"/{kind}", response_model=list[dict], operation_id=f"list_{kind}", description=f"All {kind}. {model.__doc__}")
    async def items() -> Response:
        return Response(store.all_json(kind), media_type="application/json")

    async def add(body) -> dict:
        return await store.add(kind, body.model_dump())

    add.__annotations__["body"] = model
    router.post(f"/{kind}", operation_id=f"add_{one}", description=model.__doc__)(add)

    @router.patch(f"/{kind}/{{id}}", operation_id=f"update_{one}", description=f"Change single fields. {model.__doc__}")
    async def update(id: str, changes: dict) -> dict:
        try:
            return await store.update(kind, id, changes)
        except KeyError:
            raise HTTPException(404, f"{kind}/{id} gibt es nicht") from None

    return router


def build(db: str = "hacker-tom.db") -> FastAPI:
    store = Store(db)
    api = FastAPI(title="Findr")
    for kind in KINDS:
        api.include_router(crud(store, kind), prefix="/api")
    for part in SLICES:
        api.include_router(part.router(store), prefix=f"/api/{part.NAME}", tags=[part.NAME])
        store.listeners.append(part.listener(store))
    mcp = FastMCP.from_fastapi(api, name="Findr", route_maps=HUMAN_ONLY).http_app(path="/")
    mcp_suche = suche_mcp.http_app(store)  # kuratierter Server der Suche unter /mcp/suche/
    api.include_router(public_api.v1(store, lambda: api), prefix="/api/v1")  # after MCP: the key-protected aliases are not tools
    api.openapi_schema = None

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async with mcp.lifespan(app), mcp_suche.lifespan(app):
            if not store.all("needs"):
                await seed.fill(store)
            for part in SLICES:
                if hasattr(part, "startup"):
                    await part.startup(store)
            try:
                yield
            finally:
                await demo_sandbox.shutdown()
                await stop_background(store)

    app = FastAPI(title="Findr", lifespan=lifespan, openapi_url=None)  # /docs comes from `api`, which has the routes
    app.state.store = store

    @app.get("/api/stream", include_in_schema=False)
    async def stream() -> StreamingResponse:
        queue: asyncio.Queue = asyncio.Queue()
        store.streams.add(queue)

        async def changes():
            try:
                yield "data: ready\n\n"
                while True:
                    batch = [await queue.get()]
                    while not queue.empty():
                        batch.append(queue.get_nowait())
                    yield as_events(batch)
            finally:
                store.streams.discard(queue)

        return StreamingResponse(changes(), media_type="text/event-stream")

    store.start_over = lambda: reset.start_over(store, lambda: [part.listener(store) for part in SLICES])

    @app.post("/api/reset", include_in_schema=False)
    async def start_over() -> dict:
        await store.start_over()
        return {"ok": True}

    @app.get("/healthz", include_in_schema=False)
    async def healthz() -> dict:
        return {"ok": True}

    demo_sandbox.mount(app, store)  # /demo/mail, /demo/slack (local mail and Slack sandbox)
    demo_assets.mount(app)  # demo/company-website under /demo-company/, demo files under /demo/
    app.mount("/mcp/suche", mcp_suche)
    app.mount("/mcp", mcp)
    # Built web app (Docker / production). Mounted on the API app so /api stays reachable;
    # /mcp and /healthz are already registered on the outer app.
    web_dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    if web_dist.is_dir():
        api.mount("/", StaticFiles(directory=web_dist, html=True), name="web")
    app.mount("/", api)
    return app


app = build(os.environ.get("HACKER_TOM_DB", "hacker-tom.db"))
