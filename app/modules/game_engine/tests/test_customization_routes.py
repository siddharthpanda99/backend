"""Customization thin-route tests: minimal app, real service paths.

Builds a local app mounting ONLY the customization router at
``/api/v1/game-engine/customization`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — no conftest edit). Flag-on comes from the conftest autouse
fixture (``GAME_ENGINE_ENABLED=1`` staging).
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/customization"


@pytest.fixture()
def app() -> FastAPI:
    from app.modules.game_engine.routes.customization_router import router

    application = FastAPI()
    application.include_router(router, prefix=BASE)
    return application


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def _rifle_installed(**overrides: str) -> dict:
    installed = {
        "receiver": "parts:rifle_receiver_standard",
        "barrel": "parts:rifle_barrel_standard",
        "trigger_group": "parts:rifle_trigger_group_standard",
        "grip": "parts:rifle_grip_standard",
        "stock": "parts:rifle_stock_standard",
        "magazine": "parts:rifle_magazine_standard",
        "optic": "parts:rifle_optic_iron",
        "muzzle": "parts:rifle_muzzle_none",
        "underbarrel": "parts:rifle_underbarrel_none",
        "paint": "parts:rifle_paint_solid_graphite",
        "accessory": "parts:rifle_accessory_none",
    }
    installed.update(overrides)
    return installed


# ----------------------------------------------------------------------
# Catalogues
# ----------------------------------------------------------------------


def test_weapon_catalogue_200_counts(client):
    resp = client.get(f"{BASE}/weapons/catalogue")
    assert resp.status_code == 200
    body = resp.json()
    assert body["archetype_names"] == ["pistol", "rifle", "sniper", "shotgun"]
    assert body["archetypes"]["rifle"]["item_id"] == "parts:rifle_545"
    assert body["archetypes"]["rifle"]["mod_count"] == 37
    assert body["archetypes"]["pistol"]["mod_count"] == 31


def test_vehicle_catalogue_200_counts(client):
    resp = client.get(f"{BASE}/vehicles/catalogue")
    assert resp.status_code == 200
    body = resp.json()
    assert len(body["slots"]) == 10
    assert body["part_count"] == 38
    assert "stock-only" in body["preset_builds"]


def test_outfit_catalogue_200(client):
    resp = client.get(f"{BASE}/character/outfits/catalogue")
    assert resp.status_code == 200
    body = resp.json()
    ids = {d["id"] for d in body["defs"]}
    assert "knight_helm" in ids
    assert len(body["slots"]) == 11


# ----------------------------------------------------------------------
# Weapons resolve / validate
# ----------------------------------------------------------------------


def test_weapon_resolve_200_stats_present(client):
    resp = client.post(
        f"{BASE}/weapons/resolve",
        json={
            "item_id": "rifle",
            "installed": _rifle_installed(receiver="parts:rifle_receiver_heavy"),
            "affix_ids": ["equipment:mighty"],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    # (33 + 5 heavy receiver) x 1.25 Mighty = 47.5
    assert body["stats"]["damage"] == 47.5
    assert body["display_name"] == "Mighty rifle"
    assert body["archetype"] == "rifle"


def test_weapon_resolve_invalid_build_400_reasons(client):
    resp = client.post(
        f"{BASE}/weapons/resolve",
        json={
            "item_id": "rifle",
            "installed": _rifle_installed(
                receiver="parts:rifle_receiver_conversion",  # 762
                barrel="parts:rifle_barrel_standard",  # 545 -> mismatch
            ),
        },
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    reasons = detail["details"]["reasons"]
    assert any(r.startswith("caliber_mismatch:barrel") for r in reasons)


def test_weapon_validate_is_advisory_200(client):
    resp = client.post(
        f"{BASE}/weapons/validate",
        json={
            "item_id": "rifle",
            "installed": _rifle_installed(
                receiver="parts:rifle_receiver_conversion",
                barrel="parts:rifle_barrel_standard",
            ),
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["valid"] is False
    assert body["reasons"]


# ----------------------------------------------------------------------
# Character appearance / preset / outfits
# ----------------------------------------------------------------------


def test_appearance_validate_clamps_200(client):
    resp = client.post(
        f"{BASE}/character/appearance/validate",
        json={"blob": {"body": {"morphs": {"body.height": 300}}}},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["blob"]["body"]["morphs"]["body.height"] == 255
    assert "clamped:body.height" in body["report"]


def test_preset_encode_decode_roundtrip_and_crc_400(client):
    enc = client.post(f"{BASE}/character/appearance/preset/encode", json={"blob": {}})
    assert enc.status_code == 200
    code = enc.json()["code"]
    assert code.startswith("CHAR1.HMN001.")

    dec = client.post(f"{BASE}/character/appearance/preset/decode", json={"code": code})
    assert dec.status_code == 200
    assert dec.json()["blob"]["profile_id"] == "hmn001"

    tag, token, payload, checksum = code.split(".")
    bad_checksum = ("0" if checksum[0] != "0" else "1") + checksum[1:]
    tampered = client.post(
        f"{BASE}/character/appearance/preset/decode",
        json={"code": f"{tag}.{token}.{payload}.{bad_checksum}"},
    )
    assert tampered.status_code == 400
    detail = tampered.json()["detail"]
    assert detail["details"]["reason"] == "checksum_mismatch"


def test_randomize_deterministic_200(client):
    first = client.post(f"{BASE}/character/appearance/randomize", json={"seed": 42})
    second = client.post(f"{BASE}/character/appearance/randomize", json={"seed": 42})
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["blob"] == second.json()["blob"]


def test_outfits_preview_and_dye_200(client):
    state = {
        "agent_id": "hero",
        "equipped": {},
        "instances": {
            "cuirass_i": {"instance_id": "cuirass_i", "def_id": "knight_cuirass"}
        },
    }
    prev = client.post(
        f"{BASE}/character/outfits/preview-equip",
        json={"state": state, "slot": "torso_outer", "item_id": "cuirass_i"},
    )
    assert prev.status_code == 200
    body = prev.json()
    assert body["ok"] is True
    resulting = body["resulting_state"]
    assert resulting["equipped"]["torso_outer"] == "cuirass_i"

    dye = client.post(
        f"{BASE}/character/outfits/dye-resolve",
        json={"state": resulting, "slot": "torso_outer", "dye": {"primary": "crimson"}},
    )
    assert dye.status_code == 200
    assert dye.json()["dye"]["primary"] == "crimson"

    apply_resp = client.post(
        f"{BASE}/character/outfits/apply-equip",
        json={"state": state, "slot": "torso_outer", "item_id": "cuirass_i"},
    )
    assert apply_resp.status_code == 200
    assert (
        apply_resp.json()["resulting_state"]["equipped"]["torso_outer"] == "cuirass_i"
    )


# ----------------------------------------------------------------------
# Vehicles
# ----------------------------------------------------------------------


def test_vehicle_pi_ladder_via_catalogue_presets(client):
    catalogue = client.get(f"{BASE}/vehicles/catalogue").json()
    presets = catalogue["preset_builds"]
    pis = {}
    for name in ("stock-only", "street-custom", "race-tuned"):
        resp = client.post(
            f"{BASE}/vehicles/performance-index",
            json={"vehicle": None, "installed": presets[name], "preset": "simcade"},
        )
        assert resp.status_code == 200
        pis[name] = resp.json()["pi"]
    assert pis["stock-only"] < pis["street-custom"] < pis["race-tuned"]


def test_vehicle_paint_and_repair_200(client):
    paint = client.post(
        f"{BASE}/vehicles/paint/resolve",
        json={"paintjob": {"finish": "gloss", "base_color_rgb": [255, 0, 0]}},
    )
    assert paint.status_code == 200
    body = paint.json()
    assert body["metallic"] == 0.0
    assert "mu_road" not in body and "power_factor" not in body

    quote = client.post(
        f"{BASE}/vehicles/repair-quote",
        json={"hull": 0.5, "damaged_zones_count": 2, "kind": "garage"},
    )
    assert quote.status_code == 200
    assert quote.json()["cost_credits"] == 2500.0
    assert quote.json()["time_s"] == 180.0


def test_vehicle_invalid_paint_400(client):
    resp = client.post(
        f"{BASE}/vehicles/paint/resolve",
        json={"paintjob": {"finish": "bogus", "base_color_rgb": [1, 2, 3]}},
    )
    assert resp.status_code == 400


# ----------------------------------------------------------------------
# Flag gate (existing monkeypatch env toggle pattern from test_routes)
# ----------------------------------------------------------------------


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.get(f"{BASE}/vehicles/catalogue")
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()


# ----------------------------------------------------------------------
# Creature GLB ingest
# ----------------------------------------------------------------------


def _valid_ingest_glb() -> bytes:
    import base64 as _b64
    import json as _json
    import struct as _struct

    import numpy as _np

    positions = _np.array(
        [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [1.0, 1.0, 0.0]],
        dtype=_np.float32,
    )
    indices = _np.array([0, 1, 2, 2, 1, 3], dtype=_np.uint16)
    gltf = {
        "asset": {"version": "2.0"},
        "meshes": [
            {
                "name": "body",
                "primitives": [
                    {
                        "attributes": {"POSITION": 0},
                        "indices": 1,
                    }
                ],
            }
        ],
        "accessors": [
            {
                "bufferView": 0,
                "componentType": 5126,
                "count": 4,
                "type": "VEC3",
            },
            {
                "bufferView": 1,
                "componentType": 5123,
                "count": 6,
                "type": "SCALAR",
            },
        ],
        "bufferViews": [
            {"buffer": 0, "byteOffset": 0, "byteLength": int(positions.nbytes)},
            {
                "buffer": 0,
                "byteOffset": int(positions.nbytes),
                "byteLength": int(indices.nbytes),
            },
        ],
        "buffers": [{"byteLength": int(positions.nbytes + indices.nbytes)}],
        "materials": [],
        "nodes": [{"mesh": 0}],
        "extras": {"targetNames": []},
    }
    raw = _json.dumps(gltf).encode()
    raw += b" " * ((4 - len(raw) % 4) % 4)
    bin_pad = positions.tobytes() + indices.tobytes()
    bin_pad += b"\x00" * ((4 - len(bin_pad) % 4) % 4)
    total = 12 + 8 + len(raw) + 8 + len(bin_pad)
    return (
        _struct.pack("<4sII", b"glTF", 2, total)
        + _struct.pack("<I4s", len(raw), b"JSON")
        + raw
        + _struct.pack("<I4s", len(bin_pad), b"BIN\x00")
        + bin_pad
    )


def test_ingest_creature_glb_200(client):
    glb_bytes = _valid_ingest_glb()
    resp = client.post(
        f"{BASE}/character/creatures/ingest",
        json={"glb_b64": __import__("base64").b64encode(glb_bytes).decode()},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    manifest = body["manifest"]
    assert manifest["total_vertex_count"] == 4
    assert manifest["total_triangle_count"] == 2
    assert manifest["mesh_count"] == 1
    assert manifest["compatibility_class"] == "STRUCTURAL"
    assert any(
        "structural reconstruction" in r for r in manifest["compatibility_reasons"]
    )
    assert manifest["validation_report"]["code"] == "ok"
    assert manifest["source_hash"]


def test_ingest_creature_glb_bad_b64_400(client):
    resp = client.post(
        f"{BASE}/character/creatures/ingest",
        json={"glb_b64": "not-valid-base64!!!"},
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"]["details"]["code"] == "ASSET_FORMAT_UNSUPPORTED"


def test_ingest_creature_glb_nonglb_400(client):
    import base64 as _b64

    resp = client.post(
        f"{BASE}/character/creatures/ingest",
        json={"glb_b64": _b64.b64encode(b"not a glb file at all").decode()},
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"]["details"]["code"] == "ASSET_FORMAT_UNSUPPORTED"


def test_ingest_creature_glb_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    glb_bytes = _valid_ingest_glb()
    resp = client.post(
        f"{BASE}/character/creatures/ingest",
        json={"glb_b64": __import__("base64").b64encode(glb_bytes).decode()},
    )
    assert resp.status_code == 503, resp.text


# ----------------------------------------------------------------------
# Creature transfer + coverage-gated register
# ----------------------------------------------------------------------


def _identity_transfer_payload(base_body_id: str = "transfer_target") -> dict:
    """Identity transfer: source == target, so coverage = 1.0."""
    positions = [[0.0, 0.0, 0.0], [1.0, 0.0, 0.0], [0.0, 1.0, 0.0], [1.0, 1.0, 0.0]]
    indices = [[0, 1, 2], [2, 1, 3]]
    deltas = {
        "smile": [[0.1, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.1, 0.0, 0.0]],
    }
    return {
        "target_base_body_id": base_body_id,
        "target_positions": positions,
        "target_indices": indices,
        "source_positions": positions,
        "source_indices": indices,
        "morph_deltas": deltas,
        "gate": 0.6,
        "align": True,
        "tenant_id": "transfer-test-tenant",
        "operator_id": "route-test",
    }


def test_transfer_and_register_creature_morphs_200(
    client, morph_route_service, tmp_path, monkeypatch
):
    # Register a target base body in the test DB.
    morph_route_service.register_base_body(
        id="transfer_target",
        sex="unknown",
        vertex_count=4,
        tenant_id="transfer-test-tenant",
    )

    # Monkeypatch the route's service factory to use the same test DB.
    from common_lib.modules.game_engine.mechanics.character.morph_library.creature_construction import (
        CreatureConstructionService,
    )
    import importlib

    router_module = importlib.import_module(
        "app.modules.game_engine.routes.customization_router"
    )
    svc = CreatureConstructionService(
        db_url=f"sqlite:///{tmp_path / 'morph.db'}", root=tmp_path / "bodies"
    )
    monkeypatch.setattr(router_module, "_construction_service", lambda: svc)

    resp = client.post(
        f"{BASE}/character/creatures/transfer-and-register",
        json=_identity_transfer_payload(),
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["report"]["passed"] is True
    assert body["report"]["coverage"] == 1.0
    assert len(body["registered"]) == 1
    assert body["registered"][0]["morph_id"] == "smile"
    assert body["skipped"] == []


def test_transfer_and_register_creature_morphs_below_gate_200_skipped(
    client, morph_route_service, tmp_path, monkeypatch
):
    """Target mesh too different from source → coverage below gate → nothing
    registered, structured compatibility report returned."""
    morph_route_service.register_base_body(
        id="transfer_target_b",
        sex="unknown",
        vertex_count=4,
        tenant_id="transfer-test-tenant",
    )
    from common_lib.modules.game_engine.mechanics.character.morph_library.creature_construction import (
        CreatureConstructionService,
    )
    import importlib

    router_module = importlib.import_module(
        "app.modules.game_engine.routes.customization_router"
    )
    svc = CreatureConstructionService(
        db_url=f"sqlite:///{tmp_path / 'morph.db'}", root=tmp_path / "bodies"
    )
    monkeypatch.setattr(router_module, "_construction_service", lambda: svc)

    payload = _identity_transfer_payload("transfer_target_b")
    # Move the target far from the source with alignment OFF → nearest-neighbour
    # distances exceed the 2%-of-diagonal threshold, coverage drops below gate.
    payload["target_positions"] = [
        [100.0, 0.0, 0.0],
        [101.0, 0.0, 0.0],
        [100.0, 1.0, 0.0],
        [101.0, 1.0, 0.0],
    ]
    payload["align"] = False
    resp = client.post(
        f"{BASE}/character/creatures/transfer-and-register",
        json=payload,
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["report"]["passed"] is False
    assert body["report"]["coverage"] < 0.6
    assert body["registered"] == []
    assert len(body["skipped"]) == 1
    assert body["skipped"][0]["reason"] == "below_coverage_gate"


def test_transfer_and_register_creature_morphs_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/character/creatures/transfer-and-register",
        json=_identity_transfer_payload(),
    )
    assert resp.status_code == 503, resp.text


# ----------------------------------------------------------------------
# Body-builder completion: generated characters + asset ingest + seed
# ----------------------------------------------------------------------


def _mini_glb(label: str = "route_mesh") -> bytes:
    import json as _json
    import struct as _struct

    js = {
        "asset": {"version": "2.0"},
        "meshes": [
            {
                "name": label,
                "primitives": [{"attributes": {"POSITION": 0}, "indices": 1}],
            }
        ],
        "accessors": [{"count": 3, "type": "VEC3"}, {"count": 3}],
    }
    raw = _json.dumps(js).encode()
    raw += b" " * ((4 - len(raw) % 4) % 4)
    return (
        _struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(raw))
        + _struct.pack("<I4s", len(raw), b"JSON")
        + raw
    )


@pytest.fixture()
def morph_route_service(tmp_path, monkeypatch):
    from common_lib.modules.game_engine.mechanics.character.morph_library.service import (
        MorphLibraryService,
    )

    svc = MorphLibraryService(
        db_url=f"sqlite:///{tmp_path / 'morph.db'}", root=tmp_path / "bodies"
    )
    import importlib

    customization_router = importlib.import_module(
        "app.modules.game_engine.routes.customization_router"
    )

    monkeypatch.setattr(customization_router, "_morph_service", lambda: svc)
    return svc


def test_generated_character_routes_and_seed(client, morph_route_service, tmp_path):
    created = client.post(
        f"{BASE}/character/generated-characters",
        json={"prompt": "route hero", "seed": 11},
    )
    assert created.status_code == 200
    gen = created.json()["generated_character"]
    assert gen["status_axes"]["generation"] == "created"

    mesh = tmp_path / "route_hero.glb"
    mesh.write_bytes(_mini_glb())
    art = client.post(
        f"{BASE}/character/generated-characters/{gen['id']}/artifacts",
        json={"stage": "shape_glb", "file_path": str(mesh)},
    )
    assert art.status_code == 200
    assert art.json()["artifact"]["vertex_count"] == 3

    val = client.post(f"{BASE}/character/generated-characters/{gen['id']}/validate")
    assert val.status_code == 200
    assert val.json()["ok"] is True

    listed = client.get(f"{BASE}/character/generated-characters")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    seed = client.post(f"{BASE}/character/morph-library/taxonomy/seed")
    assert seed.status_code == 200
    assert seed.json()["published"] is False
    assert seed.json()["counts"]["by_tier"]["tier1"] == 82


def test_generate_and_run_stage_routes_202_and_quota_429(
    client, morph_route_service, tmp_path
):
    from types import SimpleNamespace

    class _FakeJobs:
        def __init__(self):
            self.submits = []
            self._n = 0

        def register_executor(self, *, kind, fn, device="cpu", timeout=300.0, **_kw):
            self.registered = {
                "kind": kind,
                "fn": fn,
                "device": device,
                "timeout": timeout,
            }

        def submit(self, *, kind, params=None, user_id="", timeout=None):
            self._n += 1
            job_id = f"job_route_{self._n}"
            self.submits.append(
                {"id": job_id, "kind": kind, "params": dict(params or {})}
            )
            return SimpleNamespace(id=job_id)

    svc = morph_route_service
    jobs = _FakeJobs()
    svc._generation_jobs_service = jobs
    svc._generation_workdir_root = tmp_path / "gen_work"

    resp = client.post(
        f"{BASE}/character/generated-characters/generate",
        json={"input_mode": "prompt", "prompt": "route hero", "seed": 5},
    )
    assert resp.status_code == 202, resp.text
    body = resp.json()
    assert body["status"] == "queued"
    assert body["generation_status"] == "queued"
    assert body["job_id"] == jobs.submits[0]["id"]
    gen_id = body["generated_character_id"]

    polled = client.get(f"{BASE}/character/generated-characters/{gen_id}")
    assert polled.status_code == 200
    assert polled.json()["generated_character"]["generation_status"] == "queued"

    stage = client.post(
        f"{BASE}/character/generated-characters/{gen_id}/run-stage",
        json={"stage": "texture", "params": {}},
    )
    assert stage.status_code == 202, stage.text
    assert stage.json()["generated_character_id"] == gen_id
    assert stage.json()["job_id"]

    resume = client.post(
        f"{BASE}/character/generated-characters/{gen_id}/resume",
        json={"selections": {}, "stop_after_stage": "shape"},
    )
    assert resume.status_code == 202, resume.text
    assert resume.json()["generated_character_id"] == gen_id

    # Quota: 1 queued lineage above + 4 direct queued rows = 5 active (default tenant).
    for _ in range(4):
        svc.create_generated_character(generation_status="queued")
    over = client.post(
        f"{BASE}/character/generated-characters/generate",
        json={"input_mode": "prompt", "prompt": "over quota"},
    )
    assert over.status_code == 429, over.text


def test_asset_upload_route_dedup_and_caps(client, morph_route_service):
    data = _mini_glb("upload_route")
    up = client.post(
        f"{BASE}/character/character-assets/upload",
        files={"file": ("hero.glb", data, "model/gltf-binary")},
        data={"kind": "mesh", "display_name": "Route Upload"},
    )
    assert up.status_code == 200, up.text
    assert up.json()["asset"]["kind"] == "mesh"

    dupe = client.post(
        f"{BASE}/character/character-assets/upload",
        files={"file": ("hero.glb", data, "model/gltf-binary")},
        data={"kind": "mesh"},
    )
    assert dupe.status_code == 409

    big = client.post(
        f"{BASE}/character/character-assets/upload",
        files={"file": ("shader.glsl", b"x" * (3 * 1024 * 1024), "text/plain")},
        data={"kind": "shader_material"},
    )
    assert big.status_code == 413


# ----------------------------------------------------------------------
# Outfit fit (compute-only conform transfer)
# ----------------------------------------------------------------------


def _cylinder_flat(
    radius: float, n_rings: int = 5, n_sectors: int = 10, height: float = 1.2
):
    import math as _math

    positions: list[float] = []
    for r in range(n_rings):
        y = height * r / (n_rings - 1)
        for s in range(n_sectors):
            a = 2.0 * _math.pi * s / n_sectors
            positions.extend([radius * _math.cos(a), y, radius * _math.sin(a)])
    indices: list[int] = []
    for r in range(n_rings - 1):
        for s in range(n_sectors):
            a0 = r * n_sectors + s
            a1 = r * n_sectors + (s + 1) % n_sectors
            b0 = (r + 1) * n_sectors + s
            b1 = (r + 1) * n_sectors + (s + 1) % n_sectors
            indices.extend([a0, b0, a1, a1, b0, b1])
    return positions, indices


def _outfit_fit_payload(**overrides) -> dict:
    outfit_pos, outfit_idx = _cylinder_flat(0.36)
    base_pos, base_idx = _cylinder_flat(0.3)
    payload = {
        "outfit_positions": outfit_pos,
        "outfit_indices": outfit_idx,
        "base_positions": base_pos,
        "base_indices": base_idx,
        "kind": "tight",
    }
    payload.update(overrides)
    return payload


def test_outfit_fit_route_200_exact_keys(client, morph_route_service):
    resp = client.post(f"{BASE}/character/outfits/fit", json=_outfit_fit_payload())
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body.keys()) == {"vertexCount", "baseIndices", "weights", "offsets"}
    assert body["vertexCount"] == 50
    assert len(body["baseIndices"]) == 50
    assert len(body["weights"][0]) == 3
    assert len(body["offsets"][0]) == 3


def test_outfit_fit_route_bad_kind_400_typed(client, morph_route_service):
    resp = client.post(
        f"{BASE}/character/outfits/fit", json=_outfit_fit_payload(kind="baggy")
    )
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "kind"
    assert detail["details"]["reason"] == "invalid_kind"


def test_outfit_fit_route_flag_off_503(client, morph_route_service):
    from common_lib.modules.game_engine.feature_flags import (
        GAME_ENGINE_TEXT_TO_3D_GENERATION,
        clear_flag_override,
        set_flag_override,
    )

    tenant = "outfit-fit-route-tenant"
    set_flag_override(tenant, GAME_ENGINE_TEXT_TO_3D_GENERATION.name, False)
    try:
        resp = client.post(
            f"{BASE}/character/outfits/fit",
            json=_outfit_fit_payload(tenant_id=tenant),
        )
    finally:
        clear_flag_override(tenant)
    assert resp.status_code == 503, resp.text
    assert "GAME_ENGINE_TEXT_TO_3D_GENERATION" in resp.json()["detail"]["error"]


# ----------------------------------------------------------------------
# MPFB groom conversion (plain-parse lane, file-based)
# ----------------------------------------------------------------------

_GROOM_RIBBON_MHOBJ = """\
# MakeHuman style fixture card
v -0.1 0.0 0.0
v 0.1 0.0 0.0
v -0.1 0.0 0.5
v 0.1 0.0 0.5
v -0.1 0.0 1.0
v 0.1 0.0 1.0
vt 0.0 0.0
vt 1.0 0.0
vt 0.0 0.5
vt 1.0 0.5
vt 0.0 1.0
vt 1.0 1.0
usemtl hair_alpha
f 1/1 2/2 4/4 3/3
f 3/3 4/4 6/6 5/5
"""


def test_groom_convert_route_200(client, morph_route_service, tmp_path):
    asset = tmp_path / "hair_short.mhobj"
    asset.write_text(_GROOM_RIBBON_MHOBJ, encoding="utf-8")
    resp = client.post(
        f"{BASE}/character/morph-library/grooms/convert",
        json={"asset_path": str(asset), "out_json": str(tmp_path / "groom.json")},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["lane"] == "plain-parse"
    assert body["format"] == "mhobj"
    assert body["strand_count"] == 1
    assert body["card_count"] == 1
    assert body["bounds"] == {"min": [-0.1, 0.0, 0.0], "max": [0.1, 0.0, 1.0]}


def test_groom_convert_route_flag_off_503(client, morph_route_service, tmp_path):
    from common_lib.modules.game_engine.feature_flags import (
        MORPH_LIBRARY_GROOM_CONVERT,
        clear_flag_override,
        set_flag_override,
    )

    tenant = "groom-convert-route-tenant"
    set_flag_override(tenant, MORPH_LIBRARY_GROOM_CONVERT.name, False)
    try:
        resp = client.post(
            f"{BASE}/character/morph-library/grooms/convert",
            json={"asset_path": str(tmp_path / "hair.mhobj"), "tenant_id": tenant},
        )
    finally:
        clear_flag_override(tenant)
    assert resp.status_code == 503, resp.text
    assert "MORPH_LIBRARY_GROOM_CONVERT" in resp.json()["detail"]["error"]


# ----------------------------------------------------------------------
# Clip compat-report: target bones probed from the indexed target GLB
# (existing apply-report lane untouched).
# ----------------------------------------------------------------------


def _rig_glb_named_bytes(bone_names):
    import json as _json
    import struct as _struct

    nodes = [
        {"name": name, **({"children": [i + 1]} if i + 1 < len(bone_names) else {})}
        for i, name in enumerate(bone_names)
    ]
    js = {
        "asset": {"version": "2.0"},
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [{"count": 3, "type": "VEC3"}, {"count": 3}],
        "nodes": nodes,
        "skins": [{"joints": list(range(len(bone_names))), "inverseBindMatrices": 1}],
        "animations": [{"name": "Walk", "channels": [], "samplers": []}],
    }
    raw = _json.dumps(js).encode()
    raw += b" " * ((4 - len(raw) % 4) % 4)
    return (
        _struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(raw))
        + _struct.pack("<I4s", len(raw), b"JSON")
        + raw
    )


def _compat_fixture(morph_route_service, tmp_path, bones):
    import json as _json

    values = {b: [0.0, 0.0, 0.0] for b in bones}
    clip_file = tmp_path / "compat_wave.json"
    clip_file.write_text(
        _json.dumps(
            {
                "duration_s": 1.0,
                "fps": 30.0,
                "loop": "once",
                "keyframes": [
                    {"t": 0.0, "bone_values": values},
                    {"t": 1.0, "bone_values": values},
                ],
            }
        ),
        encoding="utf-8",
    )
    clip_id = morph_route_service.import_animation_clip(
        canonical_file=str(clip_file), display_name="Compat Wave"
    )["clip"]["id"]
    return clip_id


def test_clip_compat_report_route_ok_and_mismatch(
    client, morph_route_service, tmp_path
):
    clip_id = _compat_fixture(morph_route_service, tmp_path, ["hips", "head"])
    full_id = morph_route_service.upload_character_asset(
        data=_rig_glb_named_bytes(["hips", "head"]),
        filename="full.glb",
        kind="rigged_mesh",
        display_name="Compat Full",
    )["asset"]["id"]
    resp = client.post(
        f"{BASE}/character/animation-clips/{clip_id}/compat-report",
        json={"target_asset_id": full_id},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok" and body["ok"] is True
    assert body["coverage"] == {"level": "full", "mapped": 2, "dropped": 0}
    assert body["retarget_report"]["ok"] is True

    thin_id = morph_route_service.upload_character_asset(
        data=_rig_glb_named_bytes(["hips", "neck"]),
        filename="thin.glb",
        kind="rigged_mesh",
        display_name="Compat Thin",
    )["asset"]["id"]
    resp = client.post(
        f"{BASE}/character/animation-clips/{clip_id}/compat-report",
        json={"target_asset_id": thin_id},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["ok"] is False
    assert body["coverage"] == {"level": "partial", "mapped": 1, "dropped": 1}


def test_clip_compat_report_route_flag_off_503(client, morph_route_service, tmp_path):
    from common_lib.modules.game_engine.feature_flags import (
        GAME_ENGINE_ANIMATION_CLIPS,
        clear_flag_override,
        set_flag_override,
    )

    clip_id = _compat_fixture(morph_route_service, tmp_path, ["hips"])
    target_id = morph_route_service.upload_character_asset(
        data=_rig_glb_named_bytes(["hips"]),
        filename="flag.glb",
        kind="rigged_mesh",
        display_name="Compat Flag Rig",
    )["asset"]["id"]
    tenant = "compat-report-route-tenant"
    set_flag_override(tenant, GAME_ENGINE_ANIMATION_CLIPS.name, False)
    try:
        resp = client.post(
            f"{BASE}/character/animation-clips/{clip_id}/compat-report",
            json={"target_asset_id": target_id, "tenant_id": tenant},
        )
    finally:
        clear_flag_override(tenant)
    assert resp.status_code == 503, resp.text
    assert "GAME_ENGINE_ANIMATION_CLIPS" in resp.json()["detail"]["error"]


# ----------------------------------------------------------------------
# Creature anatomy + rig registry routes
# ----------------------------------------------------------------------


def test_register_and_get_anatomy_plan(
    client, morph_route_service, tmp_path, monkeypatch
):
    from common_lib.modules.game_engine.mechanics.creatures.anatomy_registry.service import (
        AnatomyRegistryService,
    )
    import importlib

    router_module = importlib.import_module(
        "app.modules.game_engine.routes.customization_router"
    )
    svc = AnatomyRegistryService()
    monkeypatch.setattr(router_module, "_anatomy_service", lambda: svc)

    resp = client.post(
        f"{BASE}/character/anatomy/plans",
        json={
            "id": "humanoid.v1",
            "version": "1.0.0",
            "body_plan": "humanoid",
            "parts": [
                {
                    "id": "pelvis",
                    "required": True,
                    "size_class": "major",
                    "functions": ["locomotion", "vital"],
                },
                {
                    "id": "spine",
                    "required": True,
                    "parent_part": "pelvis",
                    "size_class": "major",
                    "functions": ["vital"],
                },
                {
                    "id": "head",
                    "required": True,
                    "parent_part": "spine",
                    "size_class": "small",
                    "functions": ["perception", "vital"],
                },
            ],
            "landmarks": [
                {
                    "id": "hips",
                    "type": "joint_center",
                    "part_id": "pelvis",
                    "position": [0.0, 0.9, 0.0],
                },
                {
                    "id": "head_top",
                    "type": "point",
                    "part_id": "head",
                    "position": [0.0, 1.7, 0.0],
                },
            ],
            "symmetry": {},
            "articulation": {"neck": "ball", "spine": "ball"},
            "rig_requirements": ["hips", "spine_base", "head_top"],
            "tenant_id": "anatomy-test-tenant",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["anatomy_id"] == "humanoid.v1"
    assert body["version"] == "1.0.0"

    resp = client.get(
        f"{BASE}/character/anatomy/plans/humanoid.v1?tenant_id=anatomy-test-tenant"
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["plan"]["id"] == "humanoid.v1"
    assert body["plan"]["version"] == "1.0.0"
    assert body["plan"]["body_plan"] == "humanoid"
    assert len(body["plan"]["parts"]) == 3
    assert len(body["plan"]["landmarks"]) == 2


def test_list_anatomy_plans(client, morph_route_service, tmp_path, monkeypatch):
    from common_lib.modules.game_engine.mechanics.creatures.anatomy_registry.service import (
        AnatomyRegistryService,
    )
    import importlib

    router_module = importlib.import_module(
        "app.modules.game_engine.routes.customization_router"
    )
    svc = AnatomyRegistryService()
    monkeypatch.setattr(router_module, "_anatomy_service", lambda: svc)

    resp = client.get(
        f"{BASE}/character/anatomy/plans", params={"tenant_id": "anatomy-test-tenant"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    ids = {p["id"] for p in body["plans"]}
    assert "humanoid.v1" in ids
    assert "quadruped.v1" in ids
    assert body["count"] >= 2

    resp = client.get(
        f"{BASE}/character/anatomy/plans",
        params={"body_plan": "quadruped", "tenant_id": "anatomy-test-tenant"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert all(p["body_plan"] == "quadruped" for p in body["plans"])


def test_register_and_get_rig_template(
    client, morph_route_service, tmp_path, monkeypatch
):
    from common_lib.modules.game_engine.mechanics.creatures.anatomy_registry.service import (
        AnatomyRegistryService,
    )
    import importlib

    router_module = importlib.import_module(
        "app.modules.game_engine.routes.customization_router"
    )
    svc = AnatomyRegistryService()
    monkeypatch.setattr(router_module, "_anatomy_service", lambda: svc)

    resp = client.post(
        f"{BASE}/character/anatomy/rigs",
        json={
            "id": "humanoid_biped.rig",
            "version": "1.0.0",
            "anatomy_id": "humanoid.v1",
            "family": "biped",
            "joints": [
                {"id": "hips", "semantic_name": "hips", "joint_type": "ball"},
                {
                    "id": "spine",
                    "parent_joint": "hips",
                    "semantic_name": "spine",
                    "joint_type": "ball",
                },
                {
                    "id": "head",
                    "parent_joint": "spine",
                    "semantic_name": "head",
                    "joint_type": "ball",
                },
            ],
            "bind_pose": {
                "hips": [0.0, 0.0, 0.0, 1.0, 0.0, 0.9, 0.0],
                "spine": [0.0, 0.0, 0.0, 1.0, 0.0, 0.05, 0.0],
                "head": [0.0, 0.0, 0.0, 1.0, 0.0, 0.08, 0.0],
            },
            "semantic_map": {"hips": "hips", "spine": "spine_base", "head": "head_top"},
            "tenant_id": "anatomy-test-tenant",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["rig_id"] == "humanoid_biped.rig"
    assert body["version"] == "1.0.0"

    resp = client.get(
        f"{BASE}/character/anatomy/rigs/humanoid_biped.rig?tenant_id=anatomy-test-tenant"
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["template"]["id"] == "humanoid_biped.rig"
    assert body["template"]["version"] == "1.0.0"
    assert body["template"]["anatomy_id"] == "humanoid.v1"
    assert body["template"]["family"] == "biped"
    assert body["template"]["joint_count"] == 3


def test_list_rig_templates(client, morph_route_service, tmp_path, monkeypatch):
    from common_lib.modules.game_engine.mechanics.creatures.anatomy_registry.service import (
        AnatomyRegistryService,
    )
    import importlib

    router_module = importlib.import_module(
        "app.modules.game_engine.routes.customization_router"
    )
    svc = AnatomyRegistryService()
    monkeypatch.setattr(router_module, "_anatomy_service", lambda: svc)

    resp = client.get(
        f"{BASE}/character/anatomy/rigs", params={"tenant_id": "anatomy-test-tenant"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    ids = {t["id"] for t in body["templates"]}
    assert "humanoid_biped.rig" in ids
    assert "quadruped_quadruped.rig" in ids
    assert body["count"] >= 2

    resp = client.get(
        f"{BASE}/character/anatomy/rigs",
        params={"family": "quadruped", "tenant_id": "anatomy-test-tenant"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert all(t["family"] == "quadruped" for t in body["templates"])


def test_map_mesh_to_anatomy(client, morph_route_service, tmp_path, monkeypatch):
    from common_lib.modules.game_engine.mechanics.creatures.anatomy_registry.service import (
        AnatomyRegistryService,
    )
    import importlib

    router_module = importlib.import_module(
        "app.modules.game_engine.routes.customization_router"
    )
    svc = AnatomyRegistryService()
    monkeypatch.setattr(router_module, "_anatomy_service", lambda: svc)

    resp = client.post(
        f"{BASE}/character/anatomy/map",
        json={
            "anatomy_id": "humanoid.v1",
            "source_joints": ["mixamoro:Pelvis", "mixamoro:Spine", "mixamoro:Head"],
            "tenant_id": "anatomy-test-tenant",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    m = body["mapping"]
    assert m["anatomy_id"] == "humanoid.v1"
    assert m["plan_version"] == "1.0.0"
    assert m["overall_confidence"] > 0
    assert m["passes_gate"] is True
    assert "pelvis" in m["part_maps"]
    assert "provenance" in m


def test_adapt_rig(client, morph_route_service, tmp_path, monkeypatch):
    from common_lib.modules.game_engine.mechanics.creatures.anatomy_registry.service import (
        AnatomyRegistryService,
    )
    import importlib

    router_module = importlib.import_module(
        "app.modules.game_engine.routes.customization_router"
    )
    svc = AnatomyRegistryService()
    monkeypatch.setattr(router_module, "_anatomy_service", lambda: svc)

    resp = client.post(
        f"{BASE}/character/anatomy/rigs/humanoid_biped.rig/adapt",
        json={
            "scale_factors": {"global": 1.5},
            "tenant_id": "anatomy-test-tenant",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    ar = body["adapted_rig"]
    assert ar["rig_id"] == "humanoid_biped.rig"
    assert ar["source_template"] == "humanoid_biped.rig"
    assert ar["scale_factors"]["global"] == 1.5
    assert ar["adapted_bind_pose"]["hips"][5] == 1.35
    assert "scaled" in str(ar.get("notes", []))


def test_anatomy_routes_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/character/anatomy/plans",
        json={"id": "test.v1", "body_plan": "humanoid"},
    )
    assert resp.status_code == 503, resp.text
    assert "GAME_ENGINE_MORPH_LIBRARY" in resp.json()["detail"]["error"]
