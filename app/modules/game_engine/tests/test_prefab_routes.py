"""TerraForge prefab thin-route tests (ADR-0014 Stage 2 integration).

Minimal app + real PrefabJobService; the three_d seam is faked by
injecting a callable into the service instance the router's
``_prefab_service`` factory returns (monkeypatched — the established
``_genai_service`` pattern, here a tmp-manifest singleton-shaped
instance). No GPU / TRELLIS.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

BASE = "/api/v1/game-engine/terraforge"


def _fake_glb_factory(calls: list[dict] | None = None):
    def fake(prompt=None, image_path=None, workdir=None, seed=0):
        if calls is not None:
            calls.append(
                {
                    "prompt": prompt,
                    "image_path": image_path,
                    "workdir": workdir,
                    "seed": seed,
                }
            )
        out = Path(workdir) / f"raw_{abs(hash(prompt or '')) % 10**8}.glb"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"glTF-dummy-prefab")
        return {"status": "completed", "output_path": str(out), "duration_s": 0.01}

    return fake


@pytest.fixture()
def prefab_service(tmp_path, monkeypatch):
    import app.modules.game_engine.routes.terraforge_router as router_mod
    from common_lib.modules.game_engine.terraforge.assets.prefab_jobs import (
        PrefabJobService,
    )

    # Task pattern: fake three_d injected into the (singleton-shaped)
    # service the router uses — via its factory seam + attribute state.
    svc = PrefabJobService(
        three_d_callable=_fake_glb_factory(),
        jobs_port=None,
        manifest_dir=tmp_path / "prefabs",
    )
    monkeypatch.setattr(router_mod, "_prefab_service", lambda: svc)
    return svc


def test_queue_202_queued(client, prefab_service):
    resp = client.post(
        f"{BASE}/genai/prefabs",
        json={"prompt": "stone watchtower", "landmark_id": "lm-1", "approved": True},
    )
    assert resp.status_code == 202
    body = resp.json()
    assert body["status"] == "queued"
    assert body["id"].startswith("prefab_")
    assert body["output_path"] is None


def test_queue_approval_gate_403_no_job_created(client, prefab_service):
    resp = client.post(
        f"{BASE}/genai/prefabs",
        json={"prompt": "tavern", "landmark_id": "lm-1", "approved": False},
    )
    assert resp.status_code == 403
    detail = resp.json()["detail"]
    assert detail["error_type"] == "PrefabApprovalRequiredError"
    assert "approval" in detail["error"].lower()
    # Service raises at queue: no job was created.
    assert prefab_service.list_jobs() == []


def test_queue_empty_prompt_400(client, prefab_service):
    resp = client.post(
        f"{BASE}/genai/prefabs", json={"prompt": "   ", "approved": True}
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["error_type"] == "PrefabInvalidArgumentError"


def test_execute_then_get_status(client, prefab_service):
    queued = client.post(
        f"{BASE}/genai/prefabs", json={"prompt": "a rock", "approved": True}
    ).json()

    executed = client.post(f"{BASE}/genai/prefabs/{queued['id']}/execute")
    assert executed.status_code == 200
    body = executed.json()
    assert body["status"] == "succeeded"
    assert body["output_path"] is not None
    assert Path(body["output_path"]).is_file()
    assert Path(body["output_path"]).stat().st_size > 0

    fetched = client.get(f"{BASE}/genai/prefabs/{queued['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "succeeded"
    assert fetched.json()["id"] == queued["id"]


def test_get_unknown_404(client, prefab_service):
    resp = client.get(f"{BASE}/genai/prefabs/prefab_doesnotexist")
    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert detail["error_type"] == "PrefabJobNotFoundError"
    assert detail["details"]["job_id"] == "prefab_doesnotexist"


def test_execute_unknown_404(client, prefab_service):
    resp = client.post(f"{BASE}/genai/prefabs/prefab_nope/execute")
    assert resp.status_code == 404
    assert resp.json()["detail"]["error_type"] == "PrefabJobNotFoundError"


def test_prefabs_flag_off_503(client, prefab_service, monkeypatch):
    monkeypatch.setenv("TERRAFORGE_GENAI_PREFABS", "0")
    resp = client.post(
        f"{BASE}/genai/prefabs", json={"prompt": "tavern", "approved": True}
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "TERRAFORGE_GENAI_PREFABS"
    assert prefab_service.list_jobs() == []


def test_compound_queue_and_execute_manifest(client, prefab_service):
    resp = client.post(
        f"{BASE}/genai/prefabs/compound",
        json={
            "parent_prompt": "wayside tavern compound",
            "landmark_id": "lm-tavern",
            "approved": True,
            "children": [
                {"prompt": "timber tavern building", "local_pos": [0.0, 0.0, 0.0]},
                {"prompt": "wooden well", "local_pos": [3.0, 0.0, 1.5]},
            ],
        },
    )
    assert resp.status_code == 202
    parent = resp.json()
    assert parent["status"] == "queued"
    assert len(parent["children"]) == 2

    executed = client.post(f"{BASE}/genai/prefabs/{parent['id']}/execute")
    assert executed.status_code == 200
    body = executed.json()
    assert body["status"] == "succeeded"
    manifest_path = Path(body["output_path"])
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["parent_job_id"] == parent["id"]
    assert [c["prompt"] for c in manifest["children"]] == [
        "timber tavern building",
        "wooden well",
    ]
    assert all(Path(c["output_path"]).is_file() for c in manifest["children"])
