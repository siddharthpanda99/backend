"""Wave B3 (B-3): ControlNet route delegation tests (no server/GPU).

The executor boundary (``_run_controlnet_yaml``) is stubbed; assertions
cover mode gating per MODEL_CAPABILITIES §7 (canny/depth delegate to the
comfy_hub_zimage_cn_<mode> YAMLs, pose delegates to the Flux RefControl
YAML, other modes return honest 501), request validation, and the success
envelope shape.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import HTTPException

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_ROOT.parents[1]
for _p in (
    str(_BACKEND_ROOT),
    str(_REPO_ROOT / "Backend Monorepo" / "Python Libs" / "common_lib" / "src"),
):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _router_module():
    # vision/routes/router.py imports pytesseract at module top (pre-existing,
    # only used by the OCR handler). Stub it when the optional dep is absent
    # so the route-delegation tests stay import-level/CPU-only.
    try:
        import pytesseract  # noqa: F401
    except ImportError:
        import types

        stub = types.ModuleType("pytesseract")
        stub.tesseract_cmd = ""  # type: ignore[attr-defined]
        stub.image_to_string = lambda *a, **k: ""  # type: ignore[attr-defined]
        sys.modules["pytesseract"] = stub
    # NOTE: routes/__init__.py re-exports the APIRouter as ``router``, which
    # shadows the submodule attribute — import_module resolves sys.modules.
    import importlib

    return importlib.import_module("app.modules.vision.routes.router")


def test_controlnet_route_registered() -> None:
    mod = _router_module()
    paths = {
        (route.path, method)
        for route in mod.router.routes
        for method in (getattr(route, "methods", set()) or set())
    }
    assert ("/controlnet", "POST") in paths


@pytest.mark.parametrize(
    ("mode", "yaml_name", "node_id"),
    [
        ("canny", "comfy_hub_zimage_cn_canny", "canny"),
        ("depth", "comfy_hub_zimage_cn_depth", "depth"),
    ],
)
def test_canny_depth_delegate_to_executor(mode, yaml_name, node_id) -> None:
    mod = _router_module()
    calls: dict = {}

    def fake_run(yaml_path, initial_inputs, run_mode):
        calls["yaml_path"] = Path(yaml_path)
        calls["inputs"] = dict(initial_inputs)
        calls["mode"] = run_mode
        return {
            "image_b64": "QUJD",
            "metadata": {"steps": 8},
            "hint_b64": "REVG",
            "status": "completed",
            "error": None,
        }

    req = mod.ControlNetRequest(
        mode=mode,
        image_b64="data:image/png;base64,QUJD",
        prompt="warrior woman in ornate golden armor",
        seed=6201,
        strength=0.9,
    )
    with patch.object(mod, "_run_controlnet_yaml", side_effect=fake_run):
        result = asyncio.run(mod.vision_controlnet(req))

    assert calls["mode"] == mode
    assert calls["yaml_path"].name == f"{yaml_name}.yaml"
    assert calls["yaml_path"].exists()  # landed Gate B YAML on disk
    assert calls["inputs"]["source_image"] == "QUJD"  # data: prefix stripped
    assert calls["inputs"]["controlnet_strength"] == 0.9
    assert calls["inputs"]["seed"] == 6201
    assert result["status"] == "success"
    assert result["mode"] == mode
    assert result["workflow_id"] == yaml_name
    assert result["image_b64"] == "QUJD"
    assert result["hint_b64"] == "REVG"


@pytest.mark.parametrize("mode", ["openpose", "inpaint", "mlsd", "segmentation"])
def test_unsupported_modes_return_honest_501(mode) -> None:
    mod = _router_module()
    req = mod.ControlNetRequest(mode=mode, image_b64="QUJD", prompt="x")
    with patch.object(mod, "_run_controlnet_yaml") as runner:
        with pytest.raises(HTTPException) as excinfo:
            asyncio.run(mod.vision_controlnet(req))
    runner.assert_not_called()
    assert excinfo.value.status_code == 501
    assert "not available" in excinfo.value.detail


def _fake_pose_run(calls: dict):
    def fake_run(yaml_path, initial_inputs, run_mode):
        calls["yaml_path"] = Path(yaml_path)
        calls["inputs"] = dict(initial_inputs)
        calls["mode"] = run_mode
        return {
            "image_b64": "RkxVWw==",
            "metadata": {"mechanism": "klein_refcontrol"},
            "hint_b64": None,
            "status": "completed",
            "error": None,
        }

    return fake_run


def test_pose_delegates_to_flux_refcontrol_with_golden_defaults() -> None:
    mod = _router_module()
    calls: dict = {}
    # Blank prompt → YAML trigger default (key omitted); no seed/lora/steps/
    # cfg → golden defaults seed 4301 / lora 0.8, steps+cfg omitted (YAML
    # 20 / cfg 5 apply). Explicit pose_image_b64 wins over the frozen file.
    req = mod.ControlNetRequest(
        mode="pose",
        image_b64="data:image/png;base64,SURFTlRJVFk=",
        prompt="",
        pose_image_b64="data:image/png;base64,UE9TRQ==",
    )
    with patch.object(mod, "_run_controlnet_yaml", side_effect=_fake_pose_run(calls)):
        result = asyncio.run(mod.vision_controlnet(req))

    assert calls["mode"] == "pose"
    assert calls["yaml_path"].name == "comfy_hub_flux_klein_refcontrol_pose.yaml"
    assert calls["yaml_path"].exists()  # landed Gate B YAML on disk
    assert calls["inputs"]["identity_ref"] == "SURFTlRJVFk="  # data: stripped
    assert calls["inputs"]["pose_ref"] == "UE9TRQ=="  # explicit b64, stripped
    assert "prompt" not in calls["inputs"]
    assert "steps" not in calls["inputs"]
    assert "cfg" not in calls["inputs"]
    assert calls["inputs"]["lora_strength"] == 0.8
    assert calls["inputs"]["seed"] == 4301
    assert result["status"] == "success"
    assert result["mode"] == "pose"
    assert result["workflow_id"] == "comfy_hub_flux_klein_refcontrol_pose"
    assert result["image_b64"] == "RkxVWw=="
    assert result["hint_b64"] is None
    assert result["seed"] == 4301


def test_pose_overrides_and_lora_precedence() -> None:
    mod = _router_module()

    # Explicit everything: prompt/seed/steps/cfg forwarded; lora_strength
    # wins over the legacy strength field.
    calls: dict = {}
    req = mod.ControlNetRequest(
        mode="pose",
        image_b64="SURFTlRJVFk=",
        prompt="custom trigger",
        seed=7,
        strength=0.5,
        lora_strength=0.6,
        steps=25,
        cfg=4.0,
        pose_image_b64="UE9TRQ==",
    )
    with patch.object(mod, "_run_controlnet_yaml", side_effect=_fake_pose_run(calls)):
        result = asyncio.run(mod.vision_controlnet(req))
    assert calls["inputs"]["prompt"] == "custom trigger"
    assert calls["inputs"]["seed"] == 7
    assert calls["inputs"]["lora_strength"] == 0.6
    assert calls["inputs"]["steps"] == 25
    assert calls["inputs"]["cfg"] == 4.0
    assert result["seed"] == 7

    # No lora_strength: legacy strength is the fallback.
    calls2: dict = {}
    req2 = mod.ControlNetRequest(
        mode="pose",
        image_b64="SURFTlRJVFk=",
        prompt="x",
        strength=0.5,
        pose_image_b64="UE9TRQ==",
    )
    with patch.object(mod, "_run_controlnet_yaml", side_effect=_fake_pose_run(calls2)):
        asyncio.run(mod.vision_controlnet(req2))
    assert calls2["inputs"]["lora_strength"] == 0.5


def test_pose_default_ref_resolves_under_resources_root(tmp_path) -> None:
    mod = _router_module()
    frozen = tmp_path / mod.POSE_REF_RELATIVE_PATH
    frozen.parent.mkdir(parents=True)
    frozen.write_bytes(b"\x89PNG")
    calls: dict = {}
    req = mod.ControlNetRequest(mode="pose", image_b64="SURFTlRJVFk=", prompt="")
    import common_lib.paths as paths_mod

    with (
        patch.object(paths_mod, "RESOURCES_ROOT", tmp_path),
        patch.object(mod, "_run_controlnet_yaml", side_effect=_fake_pose_run(calls)),
    ):
        asyncio.run(mod.vision_controlnet(req))
    assert calls["inputs"]["pose_ref"] == str(frozen)


def test_pose_missing_frozen_ref_returns_honest_501(tmp_path) -> None:
    mod = _router_module()
    req = mod.ControlNetRequest(mode="pose", image_b64="SURFTlRJVFk=", prompt="")
    import common_lib.paths as paths_mod

    with (
        patch.object(paths_mod, "RESOURCES_ROOT", tmp_path),
        patch.object(mod, "_run_controlnet_yaml") as runner,
    ):
        with pytest.raises(HTTPException) as excinfo:
            asyncio.run(mod.vision_controlnet(req))
    runner.assert_not_called()
    assert excinfo.value.status_code == 501
    assert "pose_ref_studio.png" in excinfo.value.detail


def test_pose_missing_image_rejected_422_blank_prompt_allowed() -> None:
    mod = _router_module()
    req = mod.ControlNetRequest(
        mode="pose", image_b64="  ", prompt="", pose_image_b64="UE9TRQ=="
    )
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(mod.vision_controlnet(req))
    assert excinfo.value.status_code == 422


def test_missing_image_or_prompt_rejected_422() -> None:
    mod = _router_module()
    req = mod.ControlNetRequest(mode="canny", image_b64="  ", prompt="x")
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(mod.vision_controlnet(req))
    assert excinfo.value.status_code == 422

    req2 = mod.ControlNetRequest(mode="canny", image_b64="QUJD", prompt="  ")
    with pytest.raises(HTTPException) as excinfo2:
        asyncio.run(mod.vision_controlnet(req2))
    assert excinfo2.value.status_code == 422


def test_executor_failure_surfaces_500() -> None:
    mod = _router_module()
    req = mod.ControlNetRequest(mode="canny", image_b64="QUJD", prompt="x")
    with patch.object(
        mod, "_run_controlnet_yaml", side_effect=RuntimeError("flag OFF (stub)")
    ):
        with pytest.raises(HTTPException) as excinfo:
            asyncio.run(mod.vision_controlnet(req))
    assert excinfo.value.status_code == 500
    assert "flag OFF" in excinfo.value.detail


def test_empty_result_surfaces_500() -> None:
    mod = _router_module()
    req = mod.ControlNetRequest(mode="depth", image_b64="QUJD", prompt="x")
    fake = {
        "image_b64": None,
        "metadata": {},
        "hint_b64": None,
        "status": "failed",
        "error": "boom",
    }
    with patch.object(mod, "_run_controlnet_yaml", return_value=fake):
        with pytest.raises(HTTPException) as excinfo:
            asyncio.run(mod.vision_controlnet(req))
    assert excinfo.value.status_code == 500
    assert "no image" in excinfo.value.detail
