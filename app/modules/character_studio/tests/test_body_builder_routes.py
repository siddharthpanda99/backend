"""Body-builder preset route tests (thin transport, tmp sqlite).

Mounts ONLY the aggregated character-studio router at
``/api/v1/character-studio``; preset DB comes from
``CHARACTER_STUDIO_DB_URL`` (tmp) and the fail-closed flag from
``CHARACTER_BODY_BUILDER_ENABLED`` env.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/character-studio/body-builder"


@pytest.fixture()
def client(tmp_path, monkeypatch) -> Generator[TestClient, None, None]:
    monkeypatch.setenv(
        "CHARACTER_STUDIO_DB_URL", f"sqlite:///{tmp_path / 'presets.db'}"
    )
    monkeypatch.setenv("CHARACTER_BODY_BUILDER_ENABLED", "1")
    from app.modules.character_studio.routes import router

    app = FastAPI()
    app.include_router(router, prefix="/api/v1/character-studio")
    with TestClient(app) as c:
        yield c


def test_preset_crud_routes(client):
    created = client.post(
        f"{BASE}/presets",
        json={
            "name": "Route Hero",
            "character_id": "aria_01",
            "profile_id": "hmnv01",
            "sliders": {"body.build": 0.5},
        },
    )
    assert created.status_code == 201, created.text
    preset = created.json()["preset"]
    assert preset["sliders"] == {"body.build": 0.5}

    by_char = client.get(f"{BASE}/presets/by-character/aria_01")
    assert by_char.status_code == 200
    assert by_char.json()["count"] == 1

    exported = client.get(f"{BASE}/presets/{preset['preset_id']}/export?format=json")
    assert exported.status_code == 200
    assert exported.json()["document"]["sliders"] == {"body.build": 0.5}

    char1 = client.get(f"{BASE}/presets/{preset['preset_id']}/export?format=char1")
    assert char1.status_code == 501

    patched = client.patch(
        f"{BASE}/presets/{preset['preset_id']}", json={"name": "Route Heroine"}
    )
    assert patched.status_code == 200
    assert patched.json()["preset"]["name"] == "Route Heroine"

    deleted = client.delete(f"{BASE}/presets/{preset['preset_id']}")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True

    gone = client.get(f"{BASE}/presets/{preset['preset_id']}")
    assert gone.status_code == 404


def test_preset_routes_flag_off_is_404(client, monkeypatch):
    monkeypatch.setenv("CHARACTER_BODY_BUILDER_ENABLED", "0")
    resp = client.get(f"{BASE}/presets")
    assert resp.status_code == 404
