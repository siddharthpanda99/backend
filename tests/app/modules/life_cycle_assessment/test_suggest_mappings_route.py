"""Route tests for ``POST /life-cycle-assessment/mappings/suggest``.

Pins the transport contract of the formerly orphaned route handler: it
called ``LCAService.suggest_mappings``, which did not exist, so every call
raised ``AttributeError`` and surfaced as a 500 via ``http_error``. The
service method now exists (common_lib ``service.py``); these tests pin
the HTTP shape, the persistence guard, and typed-error translation.

Pattern mirrors ``tests/app/modules/skills/test_skill_routes.py`` (bare
router mounted on a minimal FastAPI app) with the tmp-engine + demo-seed
fixture from ``tests/test_flow20_lca_daytoday2.py``: the route's
sessionless ``LCAService`` singleton resolves its session through the DB
port, so the port is monkeypatched at the tmp engine. Tmp engines only;
no dev-DB writes.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, create_engine

from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core import (
    models as M,
)
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.service import (
    ensure_seed_data,
)

_LCA_ENV = {
    "LIFE_CYCLE_ASSESSMENT__ENABLED": "1",
    "LIFE_CYCLE_ASSESSMENT__PERSISTENCE": "1",
}

_SUGGEST_PATH = "/life-cycle-assessment/mappings/suggest"


def _make_engine() -> Any:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(bind=engine, tables=list(M.lca_table_objects()))
    return engine


@pytest.fixture()
def lca_tmp_engine(monkeypatch: pytest.MonkeyPatch):
    """Tmp engine + production demo seed; DB ports pointed at it."""
    for key, value in _LCA_ENV.items():
        monkeypatch.setenv(key, value)

    engine = _make_engine()
    seed_counts = ensure_seed_data(engine)
    assert seed_counts["demo_product_systems"] == 1, seed_counts

    import common_lib.modules.integration.adapters.database_adapter as adapter
    import common_lib.modules.integration.ports.data_storage.data_storage_port as dsp

    class _FakePort:
        def get_engine(self) -> Any:
            return engine

    monkeypatch.setattr(adapter, "get_db_port", lambda: _FakePort())
    monkeypatch.setattr(dsp, "get_data_storage_engine", lambda: engine)
    return engine


@pytest.fixture()
def client(lca_tmp_engine):
    from app.modules.life_cycle_assessment.routes import router as lca_router

    app = FastAPI()
    app.include_router(lca_router, prefix="/life-cycle-assessment")
    return TestClient(app, raise_server_exceptions=False)


def test_suggest_mappings_200_with_suggestions_shape(client):
    """Demo-seed CO2 suggestion over HTTP: 200, resolution dict shape,
    top candidate is the demo CO2 flow (name/synonym signals, unresolved).

    Uses the exact demo flow name via query params. (The ``synonyms``
    parameter is a JSON-body field under the route's current FastAPI
    signature — pre-existing, out of scope here; synonyms plumbing is
    covered at service level in
    ``test_service_suggest_mappings.py``.)
    """
    resp = client.post(
        _SUGGEST_PATH,
        params={
            "source_name": "Demo carbon dioxide",
            "target_type": "flow",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source_id"] == "Demo carbon dioxide"
    assert body["source_type"] == "flow"
    assert body["resolved"] is False
    assert body["target_id"] is None
    assert body["candidates"], body
    top = body["candidates"][0]
    assert top["target_id"] == "flow_demo_co2"
    assert top["target_type"] == "flow"
    assert top["confidence"] == pytest.approx(0.6)
    assert top["signals"]["synonym"] is True
    assert top["signals"]["lexical"] is True


def test_suggest_mappings_persistence_off_is_guarded(
    client, monkeypatch: pytest.MonkeyPatch
):
    """Route guard fires before the service: 503 naming the flag."""
    monkeypatch.setenv("LIFE_CYCLE_ASSESSMENT__PERSISTENCE", "0")
    resp = client.post(_SUGGEST_PATH, params={"source_name": "CO2"})
    assert resp.status_code == 503, resp.text
    assert "life_cycle_assessment.persistence" in resp.json()["detail"]


def test_suggest_mappings_unknown_target_type_is_typed_400(client):
    """Unknown target type → typed LCAInvalidRequest → http_error 400
    (never the old 500-from-AttributeError)."""
    resp = client.post(
        _SUGGEST_PATH,
        params={"source_name": "CO2", "target_type": "wizardry"},
    )
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert detail["code"] == "lca_invalid_request"
