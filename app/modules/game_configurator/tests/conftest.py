"""Minimal-app fixtures for Game Configurator route tests.

Builds a FastAPI app including ONLY the game_configurator router
(mounted at ``/api/v1/game-configurator``) — never the full Backend
app. Each test gets a fresh in-memory service (singleton reset).
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _enabled_and_fresh_service(monkeypatch):
    monkeypatch.setenv("GAME_CONFIGURATOR_ENABLED", "1")
    monkeypatch.setenv("GAME_CONFIGURATOR_SYNC_MECHANICS_ON_INIT", "0")
    monkeypatch.setenv("GAME_CONFIGURATOR_DB_URL", "sqlite:///:memory:")
    monkeypatch.setenv("ENVIRONMENT", "staging")
    # NOTE: importlib, not `import ... as` — the routes package
    # re-exports the APIRouter as ``router``, shadowing the submodule.
    import importlib

    gc_router_module = importlib.import_module(
        "app.modules.game_configurator.routes.router"
    )

    gc_router_module._SERVICE = None
    yield
    gc_router_module._SERVICE = None


@pytest.fixture()
def app() -> FastAPI:
    from app.modules.game_configurator.routes import router

    app = FastAPI()
    app.include_router(router, prefix="/api/v1/game-configurator")
    return app


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c
