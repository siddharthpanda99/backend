"""L2-ROUTES-14 route tests: assets acceptance rows (EXP-P2-56).

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_melee_sequence_route pattern). Flag-on comes from
the conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

Rows (verified verbatim as-read in ``mechanics/assets/service_api.py``,
EXP-P2-56): 4 methods on the new ``assets`` segment —
``evaluate_acceptance`` / ``evaluate_fixture_harness`` /
``validate_manifest`` / ``preset_catalogue`` over
``AssetsMechanicsService``, bound to ``EvaluateAcceptanceRequest``
(``manifest`` / ``tenant_id``), ``FixtureHarnessRequest`` (``manifests``
/ ``tenant_id``), ``ValidateManifestRequest`` (``manifest`` /
``tenant_id``, imported aliased as ``AssetsValidateManifestRequest``
because ``mods.ValidateManifestRequest`` already occupies the bare
name — the existing ``mods/validate-manifest`` row keeps its binding)
and ``PresetCatalogueRequest`` (``tenant_id`` only). Every request
field is accepted by its service signature. The router loop convention
as-read is ``/<segment>/<method_name with "-" for "_">``, so the
effective paths are ``/assets/evaluate-acceptance`` etc.
Live imported count measured 2026-12-15: 255 routes total
(251 before this slice + 4), pinned in ``test_mechanics_routes``
(WAVE0-2/6-ROUTES later raised the live total to 344; both pins
moved with that slice).

Collision audit (as-read, live): the ``assets`` segment did not exist
before this slice (0 ``/assets/`` rows in the imported router), the 4
new kebab paths are disjoint from every pre-existing path, no
duplicate routes are registered, and ``/mods/validate-manifest``
survives the aliased import untouched.

Singleton decision (evidence-based): ``assets`` stays per-request and
deliberately does NOT join ``_STATEFUL_SEGMENTS``.
``AssetsMechanicsService`` defines no ``__init__`` (``object.__init__``
as-read) and no method assigns instance state — the only ``self`` use
is the static ``_run`` logging helper; acceptance evaluation is pure
over the caller's manifest dict(s), deep-copied per call and never
mutated. The continuity test pins this: each POST is a fresh service
instance, so an identical repeat returns an identical body.

Malformed-shape vs gate-failure distinction (EXP-P2-56 contract,
pinned here): a *malformed* manifest (e.g. ``meshes=[]`` or an unknown
key) is a caller bug and raises typed ``InvalidArgumentError`` -> HTTP
400 with the foundation ``field`` preserved; a well-formed manifest
that fails a section 4.2 gate (e.g. ``provenance=None``) is *data* —
HTTP 200 with ``verdict="quarantined"``, never an exception.
"""

from __future__ import annotations

import copy
from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
NEW_PATHS = (
    "/assets/evaluate-acceptance",
    "/assets/evaluate-fixture-harness",
    "/assets/validate-manifest",
    "/assets/preset-catalogue",
)
GATE_NAMES = [
    "materials",
    "animations",
    "lods",
    "collision",
    "compression",
    "provenance",
]


@pytest.fixture()
def app() -> FastAPI:
    from app.modules.game_engine.routes.mechanics_router import router

    application = FastAPI()
    application.include_router(router, prefix=BASE)
    return application


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def _fixture_dicts():
    """EXP-P2-47 fixture manifests (character / prop / scatter) as dicts."""
    from common_lib.modules.game_engine.mechanics.assets import fixture_manifests

    character, prop, scatter = fixture_manifests()
    return character, prop, scatter


def test_assets_registered_counts_and_no_collisions(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    # Measured live total (251 pre-slice + 4; WAVE0-2/6-ROUTES later
    # added 89 rows -> 344, pin moved with that slice) and no
    # duplicate registration.
    assert len(post_paths) == 344 == len(router.routes)
    assert len(paths) == len(post_paths)
    # New segment in full, nothing else under /assets/.
    assert {p for p in paths if p.startswith("/assets/")} == set(NEW_PATHS)
    # Alias audit: the mods row that already owned the bare
    # ValidateManifestRequest name is intact and distinct.
    assert "/mods/validate-manifest" in paths
    # Singleton decision: stateless — per-request instances.
    assert "assets" not in _STATEFUL_SEGMENTS


def test_validate_then_acceptance_continuity_on_fixture_manifest(client):
    character, _prop, _scatter = _fixture_dicts()
    canonical = character.to_dict()
    payload = copy.deepcopy(canonical)

    validated = client.post(
        f"{BASE}/assets/validate-manifest", json={"manifest": payload}
    )
    assert validated.status_code == 200
    vbody = validated.json()
    assert payload == canonical  # caller dict untouched
    assert vbody["status"] == "ok"
    # Strict round-trip: the canonical manifest equals the fixture dict.
    assert vbody["manifest"] == canonical

    # Continuity: feed the validated manifest straight into acceptance.
    accepted = client.post(
        f"{BASE}/assets/evaluate-acceptance", json={"manifest": vbody["manifest"]}
    )
    assert accepted.status_code == 200
    abody = accepted.json()
    assert abody["status"] == "ok"
    assert abody["asset_id"] == canonical["asset_id"] == "hero-character"
    assert abody["preset"] == "character"
    assert abody["verdict"] == "accepted"
    assert abody["passed"] is True
    assert [g["name"] for g in abody["gates"]] == GATE_NAMES
    assert all(g["passed"] is True for g in abody["gates"])

    # Stateless continuity: identical repeat POST (fresh service
    # instance per request) returns an identical body.
    repeat = client.post(
        f"{BASE}/assets/evaluate-acceptance",
        json={"manifest": copy.deepcopy(canonical)},
    )
    assert repeat.status_code == 200
    assert repeat.json() == abody


def test_fixture_harness_default_explicit_and_preset_catalogue(client):
    character, _prop, scatter = _fixture_dicts()

    # Default harness: the three EXP-P2-47 fixtures, all accepted.
    default = client.post(f"{BASE}/assets/evaluate-fixture-harness", json={})
    assert default.status_code == 200
    dbody = default.json()
    assert dbody["status"] == "ok"
    assert (dbody["total"], dbody["accepted"], dbody["quarantined"]) == (3, 3, 0)
    assert dbody["presets"] == ["character", "prop", "scatter"]

    # Explicit manifests thread through FixtureHarnessRequest.manifests.
    picked = [character.to_dict(), scatter.to_dict()]
    explicit = client.post(
        f"{BASE}/assets/evaluate-fixture-harness", json={"manifests": picked}
    )
    assert explicit.status_code == 200
    ebody = explicit.json()
    assert (ebody["total"], ebody["accepted"], ebody["quarantined"]) == (2, 2, 0)
    assert ebody["presets"] == ["character", "scatter"]

    # Preset catalogue: section 4.3 rows in spec order.
    catalogue = client.post(f"{BASE}/assets/preset-catalogue", json={})
    assert catalogue.status_code == 200
    cbody = catalogue.json()
    assert cbody["status"] == "ok"
    assert [p["name"] for p in cbody["presets"]] == [
        "character",
        "prop",
        "scatter",
        "terrain",
    ]
    assert cbody["presets"][0] == {
        "name": "character",
        "skinned": True,
        "collision_kind": "hull_capsule",
        "lod_levels": 3,
        "simplify": True,
    }
    assert cbody["presets"][-1]["simplify"] is False


def test_gate_failure_is_quarantine_data_200_not_error(client):
    # Well-formed shape, failing gate (provenance dropped): quarantine
    # is data — HTTP 200, verdict="quarantined", never an exception.
    character, _prop, _scatter = _fixture_dicts()
    broken = character.to_dict()
    broken["provenance"] = None

    resp = client.post(f"{BASE}/assets/evaluate-acceptance", json={"manifest": broken})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["verdict"] == "quarantined"
    assert body["passed"] is False
    provenance_gate = next(g for g in body["gates"] if g["name"] == "provenance")
    assert provenance_gate["passed"] is False
    assert provenance_gate["reasons"]


def test_malformed_manifest_400_typed(client):
    # Malformed shapes are caller bugs -> typed 400 with the foundation
    # field preserved (the 200-quarantine distinction above).
    character, _prop, _scatter = _fixture_dicts()

    empty_meshes = character.to_dict()
    empty_meshes["meshes"] = []
    resp = client.post(
        f"{BASE}/assets/evaluate-acceptance", json={"manifest": empty_meshes}
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "meshes"
    assert detail["details"]["foundation_error"] == "AssetsImportError"

    bogus = character.to_dict()
    bogus["bogus_key"] = 1
    resp = client.post(f"{BASE}/assets/validate-manifest", json={"manifest": bogus})
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "bogus_key"
    assert detail["details"]["foundation_error"] == "AssetsImportError"


def test_flag_off_503_typed(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(f"{BASE}/assets/preset-catalogue", json={})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail["error"] == "TerraForge feature GAME_ENGINE_ENABLED is disabled"
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}
