"""Minimal-app fixtures for TerraForge route tests.

Builds a FastAPI app including ONLY the terraforge router (mounted at
the effective ``/api/v1/game-engine/terraforge`` prefix) — never the full Backend
app. Follows the sibling ``app/modules/<name>/tests/`` pattern, with
flags enabled per-test via monkeypatch (staging defaults on).
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient


@pytest.fixture(autouse=True)
def _terraforge_enabled(monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "1")
    monkeypatch.setenv("TERRAFORGE_ENABLED", "1")
    monkeypatch.setenv("ENVIRONMENT", "staging")
    yield


@pytest.fixture()
def app() -> FastAPI:
    from app.modules.game_engine.routes import router as terraforge_router

    app = FastAPI()
    app.include_router(terraforge_router, prefix="/api/v1/game-engine/terraforge")
    return app


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c
