"""DAG device-gallery route tests (L2-ROUTES-10): minimal app, real services.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``TERRAFORGE_ENABLED=1``); the flag-off test sets
``TERRAFORGE_ENABLED=0`` -- the gallery service gates ONLY on that
master flag (``TerraForgeService.dag_device_gallery`` in
``terraforge/service.py`` as-read: no args, no ``TERRAFORGE_DEVICES``
check, no ``terraforge/schemas`` request model). The route therefore
carries a route-local empty ``DagDeviceGalleryRequest`` (extra=forbid,
the ``DagBakeRequest`` precedent) purely to keep the POST body uniform
with the other terraforge POSTs; bad input is thus FastAPI validation
(422), not a typed 400 -- the no-arg audit has no input for the
service to reject, and flag-off (503 via ``_http_error``) is its only
typed error path. Factory verdict: the handler goes through the
existing ``_service()`` factory (fresh stateless ``TerraForgeService``
per call, the ``/dag/run`` precedent) -- no singleton.

Live totals measured 2026-12-15: 119 routes total (118 before this
slice + 1), 98 POST (97 + 1), pinned below. (The L2-ROUTES-09
junction-geometry test pins the pre-slice 118/97 and needs the
parent's count bump; it is outside this slice's owned files.)
"""

from __future__ import annotations

BASE = "/api/v1/game-engine/terraforge"
NEW_PATH = "/dag/device-gallery"


def _post(client, payload=None):
    return client.post(f"{BASE}{NEW_PATH}", json={} if payload is None else payload)


def test_dag_device_gallery_registered_counts_and_no_duplicates():
    from app.modules.game_engine.routes.terraforge_router import router

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    # Measured live totals (118/97 pre-slice + 1) and no duplicate registration.
    assert len(router.routes) == 119
    assert len(post_paths) == 98
    assert len(paths) == len(post_paths)
    assert NEW_PATH in paths
    # DAG segment: run + bake pre-existing, + device-gallery here.
    assert {p for p in paths if p.startswith("/dag/")} == {
        "/dag/run",
        "/dag/bake",
        "/dag/device-gallery",
    }


def test_dag_device_gallery_complete_25_continuity(client):
    from common_lib.modules.game_engine.terraforge.service import TerraForgeService

    payload: dict = {}
    resp = _post(client, payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["complete"] is True
    assert body["counts"]["devices"] == 25
    assert body["counts"]["with_valid_sample"] == 25
    assert len(body["devices"]) == 25
    assert all(entry["problems"] == [] for entry in body["devices"])
    assert body["uncovered_device_functions"] == []

    # Stateless continuity: same fixture POSTed again yields the same
    # report, equal to the direct service result (route == service ==
    # @node surface), and the caller's fixture is never mutated.
    again = _post(client, payload)
    assert again.status_code == 200
    assert again.json() == body
    assert body == TerraForgeService().dag_device_gallery()
    assert payload == {}


def test_dag_device_gallery_flag_off_503_typed(client, monkeypatch):
    monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
    resp = _post(client)
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "TERRAFORGE_ENABLED" in detail["error"]
    assert detail["details"] == {"flag": "TERRAFORGE_ENABLED"}


def test_dag_device_gallery_bad_input_unknown_field_422(client):
    # Route-local model validates (extra=forbid): unknown keys are
    # refused by FastAPI validation before the handler runs. There is
    # no typed-400 path -- the service audit takes no input.
    resp = _post(client, {"bogus": 1})
    assert resp.status_code == 422
    errors = resp.json()["detail"]
    assert isinstance(errors, list) and errors
    assert any(err.get("type") == "extra_forbidden" for err in errors)
    assert any("bogus" in str(err.get("loc")) for err in errors)
