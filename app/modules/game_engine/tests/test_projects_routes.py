"""Projects CRUD + splatmap color-preview route tests (real paths).

The projects store singleton is monkeypatched to a tmp root via the
service module's ``get_project_store`` factory (the established
``_genai_service`` seam pattern); the color test drives the real
``POST /dag/run`` with a DAG ending in ``splatmap_packer``.
"""

import pytest

from common_lib.modules.game_engine.terraforge.projects_store import ProjectStore

BASE = "/api/v1/game-engine/terraforge"


@pytest.fixture()
def projects_root(tmp_path, monkeypatch):
    from common_lib.modules.game_engine.terraforge import service as service_mod

    store = ProjectStore(tmp_path / "projects")
    monkeypatch.setattr(service_mod, "get_project_store", lambda: store)
    return store


def _project_body(name: str = "Route World", seed: str = "42") -> dict:
    return {"name": name, "semantic_world": {"seed": seed}}


def test_projects_crud_flow(client, projects_root):
    # POST assigns slug+hash id, 201 with stored document.
    created = client.post(f"{BASE}/projects", json=_project_body())
    assert created.status_code == 201
    body = created.json()
    pid = body["id"]
    assert pid.startswith("route-world-")
    assert body["project"]["name"] == "Route World"
    assert (projects_root.root / f"{pid}.gengine").is_file()

    # GET list summary.
    listed = client.get(f"{BASE}/projects")
    assert listed.status_code == 200
    listing = listed.json()
    assert listing["count"] == 1
    assert listing["projects"][0]["id"] == pid
    assert listing["projects"][0]["name"] == "Route World"
    assert listing["projects"][0]["seed"] == "42"

    # GET one returns the bare ProjectFile.
    fetched = client.get(f"{BASE}/projects/{pid}")
    assert fetched.status_code == 200
    assert fetched.json()["name"] == "Route World"

    # PUT replaces atomically.
    updated = client.put(
        f"{BASE}/projects/{pid}", json=_project_body(name="Route World v2")
    )
    assert updated.status_code == 200
    assert updated.json()["project"]["name"] == "Route World v2"
    assert client.get(f"{BASE}/projects/{pid}").json()["name"] == "Route World v2"

    # DELETE -> 204, then GET -> 404 typed.
    deleted = client.delete(f"{BASE}/projects/{pid}")
    assert deleted.status_code == 204
    gone = client.get(f"{BASE}/projects/{pid}")
    assert gone.status_code == 404
    assert gone.json()["detail"]["details"]["project_id"] == pid


def test_get_missing_project_404_typed(client, projects_root):
    resp = client.get(f"{BASE}/projects/nope")
    assert resp.status_code == 404
    assert resp.json()["detail"]["details"]["project_id"] == "nope"


def test_traversal_id_400_typed(client, projects_root):
    resp = client.get(f"{BASE}/projects/..%2Fevil")
    assert resp.status_code in (400, 404)
    put = client.put(f"{BASE}/projects/..%2Fevil", json=_project_body())
    assert put.status_code in (400, 404)
    assert projects_root.list() == []


def test_invalid_project_document_400(client, projects_root):
    resp = client.post(
        f"{BASE}/projects", json={"semantic_world": {"cells": "not-a-list"}}
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "project"


def test_create_project_flag_off_503(client, projects_root, monkeypatch):
    monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
    resp = client.post(f"{BASE}/projects", json=_project_body())
    assert resp.status_code == 503
    assert projects_root.list() == []


def _splatmap_dag_body() -> dict:
    return {
        "nodes": [
            {
                "id": "src",
                "device_type": "ridged_multifractal",
                "params": {"seed": 5, "device": "cpu"},
            },
            {
                "id": "elev",
                "device_type": "select_elevation",
                "params": {"low": 0.55, "high": 0.95},
            },
            {
                "id": "slope",
                "device_type": "select_slope",
                "params": {"max_slope": 0.06},
            },
            {"id": "pack", "device_type": "splatmap_packer", "params": {}},
        ],
        "edges": [
            {
                "id": "e1",
                "source_node": "src",
                "source_port": "height",
                "target_node": "elev",
                "target_port": "height",
            },
            {
                "id": "e2",
                "source_node": "src",
                "source_port": "height",
                "target_node": "slope",
                "target_port": "height",
            },
            {
                "id": "e3",
                "source_node": "elev",
                "source_port": "mask",
                "target_node": "pack",
                "target_port": "mask0",
            },
            {
                "id": "e4",
                "source_node": "slope",
                "source_port": "mask",
                "target_node": "pack",
                "target_port": "mask1",
            },
        ],
    }


def test_dag_run_splatmap_color_preview(client):
    resp = client.post(
        f"{BASE}/dag/run",
        json={"dag": _splatmap_dag_body(), "width": 32, "height": 32},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["preview_kind"] == "color"
    assert body["preview"] == []
    assert body["preview_width"] == 32 and body["preview_height"] == 32
    rgba = body["preview_rgba"]
    assert len(rgba) == 32 * 32 * 4
    assert all(0 <= v <= 255 for v in rgba)
    # Channel 0 (elevation mask) and channel 1 (slope mask) both carry
    # weight somewhere; the packed field is not constant.
    ch0 = rgba[0::4]
    ch1 = rgba[1::4]
    assert sum(ch0) > 0
    assert sum(ch1) > 0
    assert len(set(rgba)) > 1
