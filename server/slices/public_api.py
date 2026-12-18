"""Public API: API keys (stored hashed) and a small, stable set of endpoints under /api/v1.

/api/v1/* are aliases for the internal routes. Every call needs `Authorization: Bearer <key>`, without one it is 401.
Key management (/api/public_api/keys) stays out of the schema, so agents over MCP cannot mint keys.
"""

import hashlib
import secrets
import time
from collections.abc import Callable

import httpx
from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.responses import Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel

from server.models import Need
from server.store import Store

NAME = "public_api"
PREFIX = "fk_live_"


def _db(store: Store):
    store.db.execute("create table if not exists api_keys (id text primary key, name text, hint text, hash text, at real, last_used real, revoked real)")
    return store.db


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


def _row(r) -> dict:
    return {"id": r[0], "name": r[1], "hint": r[2], "created": r[3], "last_used": r[4], "revoked": r[5]}


def keys(store: Store) -> list[dict]:
    return [_row(r) for r in _db(store).execute("select id, name, hint, at, last_used, revoked from api_keys order by at desc")]


def create(store: Store, name: str) -> dict:
    key = PREFIX + secrets.token_urlsafe(24)
    kid = "key_" + secrets.token_hex(6)
    _db(store).execute("insert into api_keys values (?, ?, ?, ?, ?, null, null)", (kid, name or "API key", f"{key[:11]}…{key[-4:]}", _hash(key), time.time()))
    store.db.commit()
    return {**next(k for k in keys(store) if k["id"] == kid), "key": key}


def revoke(store: Store, kid: str) -> bool:
    cur = _db(store).execute("update api_keys set revoked = ? where id = ? and revoked is null", (time.time(), kid))
    store.db.commit()
    return cur.rowcount > 0


def check(store: Store, key: str) -> bool:
    row = _db(store).execute("select id from api_keys where hash = ? and revoked is null", (_hash(key),)).fetchone()
    if row:
        store.db.execute("update api_keys set last_used = ? where id = ?", (time.time(), row[0]))
        store.db.commit()
    return bool(row)


def router(store: Store) -> APIRouter:
    api = APIRouter()

    @api.get("/keys", include_in_schema=False)
    async def list_keys() -> list[dict]:
        return keys(store)

    @api.post("/keys", include_in_schema=False)
    async def add_key(body: dict) -> dict:
        return create(store, str(body.get("name", "")).strip()[:60])

    @api.delete("/keys/{kid}", include_in_schema=False)
    async def drop_key(kid: str) -> dict:
        if not revoke(store, kid):
            raise HTTPException(404, "no active key with this id")
        return {"id": kid, "revoked": True}

    return api


def listener(store: Store):
    async def on_change(kind: str, item: dict) -> None:
        return None

    return on_change


class Answer(BaseModel):
    chosen: int


class Kickoff(BaseModel):
    text: str
    url: str = ""


def v1(store: Store, inner: Callable[[], FastAPI]) -> APIRouter:
    """The public endpoints. Each one forwards to the internal route, so behaviour stays the same."""
    bearer = HTTPBearer(auto_error=False, description="Findr API key from Developers → API keys")

    async def auth(cred: HTTPAuthorizationCredentials | None = Depends(bearer)) -> None:
        if cred is None or not check(store, cred.credentials):
            raise HTTPException(401, "Missing or invalid API key. Send Authorization: Bearer <key>.", headers={"WWW-Authenticate": "Bearer"})

    api = APIRouter(dependencies=[Depends(auth)], tags=["Public API v1"])

    async def forward(method: str, path: str, request: Request | None = None, json=None) -> Response:
        params = dict(request.query_params) if request else None
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=inner()), base_url="http://findr") as c:
            r = await c.request(method, path, params=params, json=json, timeout=60)
        return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type", "application/json"))

    @api.get("/needs", operation_id="v1_list_needs", summary="List needs", description="Every hiring need: region, role, how many, from when.")
    async def needs(request: Request):
        return await forward("GET", "/api/needs", request)

    @api.post("/needs", operation_id="v1_create_need", summary="Create a need", description="Add a hiring need. Agents start working on it.")
    async def add_need(body: Need):
        return await forward("POST", "/api/needs", json=body.model_dump())

    @api.get("/candidates", operation_id="v1_list_candidates", summary="List candidates", description="Real people in the pipeline with stage and score.")
    async def candidates(request: Request):
        return await forward("GET", "/api/candidates", request)

    @api.get("/candidates/{id}", operation_id="v1_get_candidate", summary="Get a candidate", description="One candidate by id.")
    async def candidate(id: str) -> dict:
        c = store.get("candidates", id)
        if c is None:
            raise HTTPException(404, "no candidate with this id")
        return c

    @api.get("/pools", operation_id="v1_list_pools", summary="List talent pools", description="Places where suitable people are, found by the agents.")
    async def pools(request: Request):
        return await forward("GET", "/api/pools", request)

    @api.get("/decisions", operation_id="v1_list_decisions", summary="List decisions", description="Questions the agents asked. `chosen` is null while open.")
    async def decisions(request: Request):
        return await forward("GET", "/api/decisions", request)

    @api.post("/decisions/{id}/answer", operation_id="v1_answer_decision", summary="Answer a decision", description="Pick one option by index.")
    async def answer(id: str, body: Answer):
        return await forward("PATCH", f"/api/decisions/{id}", json={"chosen": body.chosen})

    @api.get("/activities", operation_id="v1_list_activities", summary="List activities", description="What the agents did, with cost.")
    async def activities(request: Request):
        return await forward("GET", "/api/activities", request)

    @api.get("/briefing", operation_id="v1_briefing", summary="Get a briefing", description="Everything Findr knows about one case. Query: region, role.")
    async def briefing(request: Request, region: str = "Singapore", role: str = ""):
        return await forward("GET", "/api/suche/briefing", request)

    @api.post("/kaltstart", operation_id="v1_kaltstart", summary="Cold start", description="One sentence in, a running search out. Runs in the background.")
    async def kaltstart(body: Kickoff):
        return await forward("POST", "/api/suche/kaltstart", json=body.model_dump())

    @api.get("/insights", operation_id="v1_insights", summary="List insights", description="What the company data says, with suggested hiring goals.")
    async def insights(request: Request):
        return await forward("GET", "/api/suche/insights", request)

    return api
