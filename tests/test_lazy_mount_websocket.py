"""TF-NET-05 — LazyMountMiddleware must hot-mount on websocket scope too.

Live defect TF-NET-03b: the first-ever WebSocket handshake to a
lazily-mounted (deferred) route got HTTP 403 until an HTTP request
hot-mounted it, because ``LazyMountMiddleware.__call__`` only mounted
when ``scope["type"] == "http"`` (``app/core/lazy_mount.py:63``).

Pin: a websocket handshake as the VERY FIRST request mounts the
deferred router and succeeds; HTTP first-request behaviour is
unchanged; unknown paths still 404 / disconnect on both scopes.

Uses a minimal FastAPI app + the real ``LazyMountMiddleware`` +
``router_hot_mount`` registry helpers (no mocks of the mount path),
following the sibling ``test_router_hot_mount.py`` pattern of a real
``TestClient`` against a real app.
"""

from __future__ import annotations

import pytest
from fastapi import APIRouter, FastAPI, WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.core.lazy_mount import LazyMountMiddleware
from app.core.router_hot_mount import remember_definitions

API_PREFIX = "/api/v1"
ENTRY_PREFIX = "/deferred-test"
HTTP_PATH = f"{API_PREFIX}{ENTRY_PREFIX}/ping"
WS_PATH = f"{API_PREFIX}{ENTRY_PREFIX}/ws"


def _build_app() -> tuple[FastAPI, list]:
    """Minimal app whose only router is a DEFERRED (lazy) entry."""
    router = APIRouter()

    @router.get("/ping")
    async def ping() -> dict:
        return {"ok": True, "kind": "http"}

    @router.websocket("/ws")
    async def ws_endpoint(websocket: WebSocket) -> None:
        await websocket.accept()
        await websocket.send_json({"kind": "welcome", "ok": True})
        await websocket.close()

    entry = {
        "prefix": ENTRY_PREFIX,
        "router": router,
        "tags": ["DeferredTest"],
        "auth": False,
    }
    entries = [entry]

    app = FastAPI()
    remember_definitions(app, entries)
    app.add_middleware(
        LazyMountMiddleware,
        api_prefix=API_PREFIX,
        global_deps=[],
        get_entries=lambda: entries,
        target_app=app,
    )
    return app, entries


def _route_paths(app: FastAPI) -> list[str]:
    return [getattr(route, "path", "") for route in app.routes]


# ── (a) Regression pin: websocket handshake as the VERY FIRST request ──


def test_websocket_first_request_mounts_deferred_router():
    """TF-NET-03b red/green: first-ever request is a WS handshake.

    Before the fix this raised the 403 handshake rejection because the
    deferred router was never mounted for websocket scope.
    """
    app, _entries = _build_app()
    assert not any(ENTRY_PREFIX in p for p in _route_paths(app))

    with TestClient(app) as client:
        with client.websocket_connect(WS_PATH) as ws:
            welcome = ws.receive_json()
        assert welcome == {"kind": "welcome", "ok": True}

    assert HTTP_PATH in _route_paths(app)
    assert WS_PATH in _route_paths(app)


def test_websocket_mount_is_idempotent_on_second_handshake():
    app, _entries = _build_app()
    with TestClient(app) as client:
        with client.websocket_connect(WS_PATH) as ws:
            assert ws.receive_json()["kind"] == "welcome"
        with client.websocket_connect(WS_PATH) as ws:
            assert ws.receive_json()["kind"] == "welcome"
    assert _route_paths(app).count(WS_PATH) == 1


# ── (b) HTTP first-request behaviour unchanged ─────────────────────────


def test_http_first_request_still_mounts_and_returns_200():
    app, _entries = _build_app()
    assert HTTP_PATH not in _route_paths(app)

    with TestClient(app) as client:
        resp = client.get(HTTP_PATH)
        assert resp.status_code == 200, resp.text
        assert resp.json() == {"ok": True, "kind": "http"}

        # And the websocket route is live on the same mount.
        with client.websocket_connect(WS_PATH) as ws:
            assert ws.receive_json() == {"kind": "welcome", "ok": True}


# ── (c) Unknown paths still 404 / disconnect on both scopes ────────────


def test_unknown_http_path_still_404_and_does_not_mount():
    app, _entries = _build_app()
    with TestClient(app) as client:
        resp = client.get(f"{API_PREFIX}/nope")
        assert resp.status_code == 404
    assert HTTP_PATH not in _route_paths(app)


def test_unknown_websocket_path_still_disconnects_and_does_not_mount():
    app, _entries = _build_app()
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(f"{API_PREFIX}/nope/ws"):
                pass
    assert WS_PATH not in _route_paths(app)
