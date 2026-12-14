"""Vision Routes — Thin API layer delegating to common_lib services."""

from __future__ import annotations

import os
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from pydantic import BaseModel, Field
import io
import shutil
import pytesseract
from PIL import Image

# Auto-detect Tesseract binary on Windows when not on PATH
if not shutil.which("tesseract"):
    for candidate in [
        r"C:\Program Files\Tesseract-OCR\tesseract.exe",
        r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    ]:
        if os.path.isfile(candidate):
            pytesseract.tesseract_cmd = candidate
            break

from common_lib.modules.image_processing.vision.schemas import (
    VisionGenerateRequest,
    VisionGenerateResponse,
    VisionWorkflowRequest,
    VisionWorkflowResponse,
    VisionGalleryResponse,
    VisionPromptPreviewRequest,
    VisionPromptPreviewResponse,
    RuntimeLoadRequest,
    RuntimeLoadResponse,
    RuntimeUnloadRequest,
    RuntimeUnloadResponse,
    RuntimeGenerateRequest,
    RuntimeGenerateResponse,
    RuntimeListResponse,
    RuntimeFamiliesResponse,
    RuntimeModelInfo,
    RuntimeFamilyInfo,
)
from common_lib.modules.image_processing.vision.runtime_service import (
    list_loaded_models,
    list_supported_families,
    load_model,
    unload_model,
    generate_image,
)
from common_lib.modules.image_processing.native_stacks import get_all_native_stacks
from common_lib.modules.image_processing.controllers.vision_task_controller import (
    VisionTaskController,
)
from common_lib.modules.image_processing.vision.enhanced_service import (
    scan_checkpoints,
    discover_vision_nodes,
    scan_gallery,
    expand_prompt_preview,
    list_samplers_with_metadata,
    list_schedulers_with_metadata,
    list_workflow_presets,
    get_workflow_preset,
    list_models_from_db,
    list_checkpoints_from_db,
    load_prompt_configs,
)
from common_lib.modules.data_storage.database.connection import get_session
from common_lib.paths import GENERATED_CONTENT

from app.modules.jobs.actor import capture_job_actor, owned_job_service
from app.modules.vision.routes.ops_router import router as ops_router
from app.modules.vision.routes.qwen21_router import router as qwen21_router
from app.modules.vision.routes.sota_generation import router as sota_generation_router

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(capture_job_actor)])
router.include_router(ops_router)
router.include_router(qwen21_router)
router.include_router(sota_generation_router)
controller = VisionTaskController()


@router.get("/prompts/configs/legacy")
async def get_prompt_configs():
    config_path = os.path.join(os.path.dirname(__file__), "prompts_config.json")
    return load_prompt_configs(config_path)


@router.post("/prompts/preview", response_model=VisionPromptPreviewResponse)
async def preview_prompts(request: VisionPromptPreviewRequest):
    result = expand_prompt_preview(
        template=request.template,
        limit=request.limit or 10,
        combinatorial=request.combinatorial or False,
        seed=request.seed,
    )
    if result["status"] == "error":
        return VisionPromptPreviewResponse(
            status="error", prompts=[], count=0, message=result.get("message")
        )
    return VisionPromptPreviewResponse(
        status="success", prompts=result["prompts"], count=result["count"]
    )


@router.post("/generate", response_model=VisionGenerateResponse)
async def generate(request: VisionGenerateRequest):
    try:
        response = controller.generate_image_via_runtime(
            prompt=request.prompt,
            negative_prompt=request.negative_prompt,
            model_name=request.model_name,
            upscale_by=request.upscale_by,
            denoise=request.denoise,
            seed=request.seed,
        )
        return VisionGenerateResponse(
            status="success",
            file_path=response.file_path,
            metadata=response.metadata,
        )
    except Exception as e:
        return VisionGenerateResponse(status="error", message=str(e))


@router.get("/models", response_model=List[Dict[str, Any]])
async def list_models():
    with next(get_session()) as session:
        return list_models_from_db(session)


@router.get("/models/list", response_model=List[Dict[str, Any]])
async def list_models_by_category(category: str = "sd15"):
    with next(get_session()) as session:
        return list_models_from_db(session, category=category)


@router.get("/samplers", response_model=List[Dict[str, Any]])
async def list_samplers(implementation: str = "diffusers"):
    return list_samplers_with_metadata(implementation)


@router.get("/schedulers", response_model=List[Dict[str, Any]])
async def list_schedulers(provider: str = "diffusers"):
    return list_schedulers_with_metadata(provider)


@router.get("/checkpoints", response_model=List[Dict[str, Any]])
async def list_checkpoints(category: str = None):
    with next(get_session()) as session:
        return list_checkpoints_from_db(session, category)


@router.get("/swap-models", response_model=List[str])
async def list_swap_models():
    from common_lib.modules.image_processing.nodes.reactor.base import (
        get_insightface_models,
    )

    return get_insightface_models()


@router.get("/face-restore-models", response_model=List[str])
async def list_face_restore_models():
    from common_lib.modules.integration.ports.image_processing.image_processing import (
        get_facerestore_models,
    )

    return get_facerestore_models()


@router.get("/workflow-presets", response_model=List[Dict[str, Any]])
async def list_workflow_presets_endpoint():
    return list_workflow_presets()


@router.get("/workflow-presets/{id}", response_model=Dict[str, Any])
async def get_workflow_preset_endpoint(id: str):
    workflow = get_workflow_preset(id)
    if not workflow:
        raise HTTPException(status_code=404, detail=f"Workflow '{id}' not found")
    return workflow


@router.get("/nodes", response_model=List[Dict[str, Any]])
async def list_nodes():
    from common_lib.modules.image_processing.nodes_registry.discovery import (
        get_all_nodes,
    )

    return get_all_nodes()


@router.post("/execute", response_model=VisionWorkflowResponse)
async def execute_workflow(request: VisionWorkflowRequest):
    try:
        from common_lib.modules.workflows.standard.builder import WorkflowBuilder
        from common_lib.modules.workflows.standard.registry.workflow_registry import (
            get_workflow_registry,
        )
        from common_lib.modules.workflows.standard.executor import WorkflowExecutor
        from common_lib.modules.workflows.standard.state import WorkflowStatus

        builder = WorkflowBuilder()
        registry = get_workflow_registry()

        workflow_id = request.workflow_id
        execution_state = request.state or {}
        if request.parameters:
            execution_state.update(request.parameters)
        if request.config:
            execution_state.update(request.config)

        workflow_def = None
        if workflow_id:
            workflow_def = registry.get_workflow(workflow_id)

        if not workflow_def and request.nodes:
            workflow_def = {
                "id": workflow_id or "adhoc",
                "nodes": request.nodes,
                "edges": request.edges or request.connections or [],
            }

        if not workflow_def:
            raise ValueError(
                f"Workflow '{workflow_id}' not found and no ad-hoc nodes provided."
            )

        workflow_data = {
            "id": workflow_def.get("id"),
            "nodes": workflow_def.get("nodes", []),
            "edges": workflow_def.get("edges", [])
            or workflow_def.get("connections", []),
        }

        workflow = builder.load_from_dict(workflow_data)
        executor = WorkflowExecutor()
        state = executor.execute(workflow, execution_state)

        result_images = []
        for node_id, node_outputs in state.data.items():
            if isinstance(node_outputs, dict):
                img = (
                    node_outputs.get("image")
                    or node_outputs.get("images")
                    or node_outputs.get("output")
                )
                if img:
                    if isinstance(img, list):
                        result_images.extend(i for i in img if isinstance(i, str))
                    elif isinstance(img, str):
                        result_images.append(img)

        for var_name in ["image", "images", "output"]:
            val = state.state_vars.get(var_name)
            if val:
                if isinstance(val, list):
                    result_images.extend(
                        i for i in val if isinstance(i, str) and i not in result_images
                    )
                elif isinstance(val, str) and val not in result_images:
                    result_images.append(val)

        return VisionWorkflowResponse(
            status="success" if state.status == WorkflowStatus.COMPLETED else "error",
            message=f"Workflow completed with status: {state.status.value}",
            metadata={
                "execution_id": state.execution_id,
                "workflow_id": workflow_id,
                "steps_completed": len(state.steps),
                "nodes_executed": list(state.data.keys()),
            },
            images=result_images,
        )
    except Exception as e:
        logger.exception(f"Error executing vision workflow: {e}")
        return VisionWorkflowResponse(status="error", message=str(e))


@router.post("/ocr")
async def perform_ocr(file: UploadFile = File(...)):
    try:
        content = await file.read()
        image = Image.open(io.BytesIO(content))
        text = pytesseract.image_to_string(image)
        return {"status": "success", "text": text.strip()}
    except Exception as e:
        logger.exception(f"OCR Error: {e}")
        return {"status": "error", "message": str(e)}


@router.get("/gallery", response_model=VisionGalleryResponse)
async def list_gallery():
    if not GENERATED_CONTENT.exists():
        return VisionGalleryResponse(folders=[])

    gallery_folders = scan_gallery()
    from common_lib.modules.image_processing.vision.schemas import (
        VisionGalleryFolder,
        VisionGalleryItem,
    )

    return VisionGalleryResponse(
        folders=[
            VisionGalleryFolder(
                name=f["name"],
                images=[VisionGalleryItem(**img) for img in f["images"]],
            )
            for f in gallery_folders
        ]
    )


# ---------------------------------------------------------------------------
# Diffusers Runtime endpoints
# ---------------------------------------------------------------------------


@router.get("/runtime/models")
async def runtime_list_models():
    """List all currently loaded diffusion models."""
    models = list_loaded_models()
    return RuntimeListResponse(models=[RuntimeModelInfo(**m) for m in models])


@router.get("/runtime/families")
async def runtime_list_families():
    """List all supported model families with capabilities."""
    families = list_supported_families()
    return RuntimeFamiliesResponse(families=[RuntimeFamilyInfo(**f) for f in families])


@router.get("/native-stacks")
async def vision_native_stacks():
    """Report file readiness for all native image stacks (zimage, ernie, qwen21, moss).

    Returns per-stack readiness based on the native loaders' exact path constants
    (checkpoints/<stack>/...), which differ from the registry's file_path layout.
    """
    return get_all_native_stacks()


# ── Wave B3 (B-3): ControlNet route ────────────────────────────────────────
# POST /api/v1/vision/controlnet — the route the legacy VisionStudio panel
# always pointed at (LINKAGE_AUDIT V4/A8; never mounted until now). Thin
# delegate only: mode gating follows MODEL_CAPABILITIES.md §7 —
# cn-canny/cn-depth ✅ zimage-turbo (Fun Union lite) delegate to the landed
# native YAMLs (comfy_hub_zimage_cn_<mode>); pose ✅ routes to the proven
# Flux.2-Klein RefControl pose workflow
# (comfy_hub_flux_klein_refcontrol_pose, pose-lora row §7 — NOT the zimage
# cn-pose ⚠️ T2I-mechanics branch); every other mode returns an honest 501
# (cn-other is untested — never faked).

CONTROLNET_MODES: dict[str, str] = {
    "canny": "comfy_hub_zimage_cn_canny",
    "depth": "comfy_hub_zimage_cn_depth",
    "pose": "comfy_hub_flux_klein_refcontrol_pose",
}
CONTROLNET_GENERATE_NODE_IDS: dict[str, str] = {
    "canny": "zimage_cn_canny",
    "depth": "zimage_cn_depth",
    # Flux RefControl pose generate seat (outputs image_b64 + metadata).
    "pose": "apply_pose_control",
}
CONTROLNET_UNSUPPORTED_REASONS: dict[str, str] = {
    "openpose": (
        "The zimage cn-pose branch is ⚠️ mechanics only (identity not "
        "preserved on the T2I graph, MODEL_CAPABILITIES §7). Use mode "
        "'pose' instead — it delegates to the proven flux2-klein "
        "RefControl pose workflow (comfy_hub_flux_klein_refcontrol_pose)."
    ),
    "inpaint": (
        "ControlNet inpaint is not wired natively yet (MODEL_CAPABILITIES §7: "
        "zimage inpaint ❌ proven-broken). Use the qwen21 inpaint route instead."
    ),
    "default": (
        "Only canny/depth (zimage-turbo Fun, §7 cn-canny/cn-depth ✅) and "
        "pose (flux2-klein RefControl, §7 pose-lora ✅) are proven on this "
        "route; other modes are untested (cn-other ⏳) and are not faked here."
    ),
}

# Pose (Flux RefControl) golden defaults — mirror of
# comfy_hub_flux_klein_refcontrol_pose.yaml parameters (seed 4301 fixed,
# refcontrol_v2_poses LoRA @0.8, trigger-only prompt, 20 steps cfg5).
POSE_DEFAULT_SEED = 4301
POSE_DEFAULT_LORA_STRENGTH = 0.8
# Frozen golden v3 pose reference (the YAML's pose_ref default), resolved
# under the RESOURCES_ROOT SSOT (common_lib.paths) at request time — the
# same file the proven Gate B config consumed. Callers may override per
# request with pose_image_b64; without one, a missing frozen file fails
# closed with an honest 501 (never a substituted pose).
POSE_REF_RELATIVE_PATH = (
    "workflows_hub/golden/runcomfy-qwen21/"
    "qwen-image-2-1-vnccs-pose-control/v3/pose_ref_studio.png"
)


class ControlNetRequest(BaseModel):
    """ControlNet generation request (VisionStudio ControlNetPanel contract).

    Per-mode defaults resolve in the handler when a field is omitted (None):
    canny/depth → seed 6201 / strength 0.9 / steps 8 / cfg 1.0 (golden
    zimage-cn); pose → seed 4301 / lora_strength 0.8, with steps/cfg/prompt
    omitted so the Flux RefControl YAML defaults apply (20 steps, cfg 5,
    trigger prompt). Explicit values always win.
    """

    mode: str = Field(
        description="ControlNet mode: canny | depth | pose (others → 501)"
    )
    image_b64: str = Field(
        description=(
            "Source/control image (canny/depth) or identity/source photo "
            "(pose), raw or data-URL base64"
        )
    )
    prompt: str = Field(
        default="",
        description=(
            "Text prompt (required for canny/depth). Pose: blank = the YAML "
            "RefControl trigger-prompt default; non-blank overrides it."
        ),
    )
    seed: Optional[int] = Field(
        default=None,
        description="Random seed (None → 6201 canny/depth, 4301 pose)",
    )
    strength: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=2.0,
        description=(
            "Fun ControlNet strength (None → 0.9). Pose: legacy fallback for "
            "lora_strength when lora_strength is omitted."
        ),
    )
    negative_prompt: str = ""
    steps: Optional[int] = Field(
        default=None,
        ge=1,
        le=150,
        description="Denoising steps (None → 8 canny/depth, YAML 20 pose)",
    )
    cfg: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=20.0,
        description="CFG scale (None → 1.0 canny/depth, YAML 5 pose)",
    )
    pose_image_b64: Optional[str] = Field(
        default=None,
        description=(
            "Pose mode only: optional pose-reference image (raw or data-URL "
            "base64). None → the server-side frozen golden pose_ref_studio.png "
            "resolved under RESOURCES_ROOT (see POSE_REF_RELATIVE_PATH)."
        ),
    )
    lora_strength: Optional[float] = Field(
        default=None,
        ge=0.0,
        le=2.0,
        description=(
            "Pose mode only: RefControl pose LoRA strength "
            "(None → strength if given, else the 0.8 golden)."
        ),
    )


def _strip_data_url_prefix(value: str) -> str:
    """Strip a ``data:`` URL prefix, leaving raw base64 (nodes accept both)."""
    if value.startswith("data:"):
        return value.split(",", 1)[-1]
    return value


def _run_controlnet_yaml(
    yaml_path: Any, initial_inputs: Dict[str, Any], mode: str
) -> Dict[str, Any]:
    """Delegate to WorkflowExecutor over a comfy_hub controlnet YAML.

    Isolated as a module-level helper so route tests can stub the executor
    boundary without GPU/server. Returns the generate node's
    ``{image_b64, metadata}`` plus the hint b64 passthrough (pose has no
    hint output — ``hint_b64`` is None there, mirroring the canny/depth
    envelope shape).
    """
    from common_lib.modules.workflows.standard.executor import WorkflowExecutor
    from common_lib.modules.workflows.standard.loader import WorkflowLoader

    wf = WorkflowLoader().load_from_file(str(yaml_path))
    state = WorkflowExecutor().execute(wf, initial_inputs)
    node_id = CONTROLNET_GENERATE_NODE_IDS.get(mode, "")
    node = wf.get_node(node_id) if node_id else None
    node_outputs: Dict[str, Any] = {}
    if node is not None and isinstance(getattr(node, "outputs", None), dict):
        node_outputs = node.outputs
    elif isinstance(getattr(state, "outputs", None), dict):
        node_outputs = state.outputs
    status = getattr(state, "status", "")
    status_str = status.value if hasattr(status, "value") else str(status)
    return {
        "image_b64": node_outputs.get("image_b64"),
        "metadata": node_outputs.get("metadata") or {},
        "hint_b64": node_outputs.get("hint_b64"),
        "status": status_str,
        "error": getattr(state, "error", None),
    }


@router.post("/controlnet")
async def vision_controlnet(request: ControlNetRequest):
    """ControlNet generation — canny/depth (Z-Image) and pose (Flux §7).

    canny/depth delegate to ``WorkflowExecutor`` with
    ``comfy_hub_zimage_cn_<mode>.yaml`` (source_image = caller image).
    pose delegates with ``comfy_hub_flux_klein_refcontrol_pose.yaml``:
    identity_ref = caller image_b64, pose_ref = caller pose_image_b64 when
    given else the frozen golden pose_ref_studio.png resolved under
    RESOURCES_ROOT, prompt blank = YAML trigger default. Both return the
    same ``{status, mode, workflow_id, image_b64, hint_b64, seed, metadata}``
    envelope (pose hint_b64 is None — the Flux graph has no hint output).
    Unsupported modes return an honest 501 with the registry reason; the
    comfy/generation feature flags remain the server-side gate (fail-closed
    inside the YAML nodes).
    """
    mode = request.mode.strip().lower()
    if mode not in CONTROLNET_MODES:
        reason = CONTROLNET_UNSUPPORTED_REASONS.get(
            mode, CONTROLNET_UNSUPPORTED_REASONS["default"]
        )
        raise HTTPException(
            status_code=501,
            detail=f"ControlNet mode {request.mode!r} is not available: {reason}",
        )
    if not request.image_b64.strip():
        raise HTTPException(status_code=422, detail="image_b64 is required")
    # Pose tolerates a blank prompt (YAML trigger default); canny/depth do not.
    if mode != "pose" and not request.prompt.strip():
        raise HTTPException(status_code=422, detail="prompt is required")

    from common_lib.paths import WORKFLOW_TEMPLATES_DIR

    yaml_name = CONTROLNET_MODES[mode]
    yaml_path = WORKFLOW_TEMPLATES_DIR / f"{yaml_name}.yaml"
    if not yaml_path.exists():
        raise HTTPException(
            status_code=501,
            detail=f"ControlNet workflow {yaml_name} is not installed on this server.",
        )

    # Strip a data: prefix — the YAML image params accept raw b64 or a path;
    # the caller's image is fed verbatim (source_image / identity_ref).
    image_b64 = _strip_data_url_prefix(request.image_b64)

    if mode == "pose":
        effective_seed = request.seed if request.seed is not None else POSE_DEFAULT_SEED
        # pose_ref: explicit caller b64 wins; else the frozen golden file
        # resolved under the RESOURCES_ROOT SSOT (mirrors the YAML default).
        if request.pose_image_b64 and request.pose_image_b64.strip():
            pose_ref: str = _strip_data_url_prefix(request.pose_image_b64)
        else:
            from common_lib.paths import RESOURCES_ROOT

            pose_ref_path = RESOURCES_ROOT / POSE_REF_RELATIVE_PATH
            if not pose_ref_path.exists():
                raise HTTPException(
                    status_code=501,
                    detail=(
                        "Pose reference pose_ref_studio.png is not installed "
                        f"on this server (expected at {pose_ref_path}); pass "
                        "pose_image_b64 or restore the frozen golden file."
                    ),
                )
            pose_ref = str(pose_ref_path)
        # lora_strength precedence: explicit lora_strength > legacy strength
        # > golden 0.8. steps/cfg/prompt are only forwarded when given, so
        # the YAML defaults (20 / cfg 5 / trigger prompt) apply otherwise.
        lora_strength = (
            request.lora_strength
            if request.lora_strength is not None
            else (
                request.strength
                if request.strength is not None
                else POSE_DEFAULT_LORA_STRENGTH
            )
        )
        initial_inputs: Dict[str, Any] = {
            "pose_ref": pose_ref,
            "identity_ref": image_b64,
            "negative_prompt": request.negative_prompt,
            "lora_strength": lora_strength,
            "seed": effective_seed,
        }
        if request.prompt.strip():
            initial_inputs["prompt"] = request.prompt
        if request.steps is not None:
            initial_inputs["steps"] = request.steps
        if request.cfg is not None:
            initial_inputs["cfg"] = request.cfg
    else:
        effective_seed = request.seed if request.seed is not None else 6201
        initial_inputs = {
            "source_image": image_b64,
            "prompt": request.prompt,
            "negative_prompt": request.negative_prompt,
            "controlnet_strength": (
                request.strength if request.strength is not None else 0.9
            ),
            "seed": effective_seed,
            "steps": request.steps if request.steps is not None else 8,
            "cfg": request.cfg if request.cfg is not None else 1.0,
        }
    try:
        result = _run_controlnet_yaml(yaml_path, initial_inputs, mode)
    except Exception as exc:
        logger.exception("vision controlnet (%s) failed", mode)
        raise HTTPException(status_code=500, detail=str(exc))
    if not result.get("image_b64"):
        raise HTTPException(
            status_code=500,
            detail=(
                f"ControlNet generation produced no image "
                f"(status={result.get('status')}, error={result.get('error')})"
            ),
        )
    return {
        "status": "success",
        "mode": mode,
        "workflow_id": yaml_name,
        "image_b64": result["image_b64"],
        "hint_b64": result.get("hint_b64"),
        "seed": effective_seed,
        "metadata": result.get("metadata") or {},
    }


def _ensure_vision_jobs():
    """Register vision executors and return the actor-aware JobService proxy."""
    from app.modules.vision.runtime.job_executors import (
        ensure_vision_executors_registered,
    )

    ensure_vision_executors_registered()
    return owned_job_service()


def _vision_job_payload(record: Any) -> Dict[str, Any]:
    refs: List[str] = []
    try:
        refs = [str(r) for r in (record.get_result_refs() or [])]
    except Exception:
        refs = []
    return {
        "job_id": str(record.id),
        "status": str(record.status),
        "kind": str(record.kind),
        "progress": float(record.progress or 0.0),
        "result_refs": refs,
        "error": record.error,
    }


@router.get("/runtime/jobs/{job_id}")
async def runtime_job_status(job_id: str) -> Dict[str, Any]:
    """Poll a jobs-backed diffusion runtime job (load/generate)."""
    import json as _json

    svc = _ensure_vision_jobs()
    record = svc.get(job_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    payload = _vision_job_payload(record)
    meta: Dict[str, Any] = {}
    for ref in payload["result_refs"]:
        if not ref.endswith("result.json"):
            continue
        try:
            with open(ref, "r", encoding="utf-8") as fh:
                loaded = _json.load(fh)
            if isinstance(loaded, dict):
                meta = loaded
                break
        except (OSError, ValueError):
            continue
    payload["meta"] = meta
    return payload


@router.post("/runtime/load")
async def runtime_load_model(request: RuntimeLoadRequest, sync: bool = False):
    """Load a diffusion model into GPU memory (jobs-backed by default)."""
    if sync:
        result = load_model(
            family=request.family,
            model_id=request.model_id,
            torch_dtype=request.torch_dtype,
        )
        if result.get("error"):
            return RuntimeLoadResponse(status="error", error=result["error"])
        return RuntimeLoadResponse(
            status="success",
            family_key=result["family_key"],
            family=result["family"],
            model_id=result["model_id"],
        )
    from app.modules.vision.runtime.job_executors import DIFFUSION_LOAD_KIND

    record = _ensure_vision_jobs().submit(
        DIFFUSION_LOAD_KIND,
        params={
            "family": request.family,
            "model_id": request.model_id,
            "torch_dtype": request.torch_dtype,
        },
    )
    return {"status": "queued", **_vision_job_payload(record)}


@router.post("/runtime/unload", response_model=RuntimeUnloadResponse)
async def runtime_unload_model(request: RuntimeUnloadRequest):
    """Unload a diffusion model to free GPU memory."""
    result = unload_model(family_key=request.family_key)
    if result.get("error"):
        return RuntimeUnloadResponse(status="error", message=result["error"])
    return RuntimeUnloadResponse(status="success", message=result["message"])


@router.post("/runtime/generate")
async def runtime_generate(request: RuntimeGenerateRequest, sync: bool = False):
    """Generate images using a loaded or auto-selected model (jobs-backed)."""
    if sync:
        result = generate_image(
            prompt=request.prompt,
            negative_prompt=request.negative_prompt or "",
            width=request.width or 512,
            height=request.height or 512,
            num_inference_steps=request.num_inference_steps or 30,
            guidance_scale=request.guidance_scale or 7.5,
            seed=request.seed,
            family_key=request.family_key,
            family=request.family or "auto",
            num_images=request.num_images or 1,
        )
        if result.get("error"):
            return RuntimeGenerateResponse(status="error", error=result["error"])
        return RuntimeGenerateResponse(
            status="success",
            images=result["images"],
            seed=result["seed"],
            elapsed_seconds=result["elapsed_seconds"],
            model_family=result["model_family"],
        )
    from app.modules.vision.runtime.job_executors import DIFFUSION_GENERATE_KIND

    record = _ensure_vision_jobs().submit(
        DIFFUSION_GENERATE_KIND,
        params={
            "prompt": request.prompt,
            "negative_prompt": request.negative_prompt or "",
            "width": request.width or 512,
            "height": request.height or 512,
            "num_inference_steps": request.num_inference_steps or 30,
            "guidance_scale": request.guidance_scale or 7.5,
            "seed": request.seed,
            "family_key": request.family_key,
            "family": request.family or "auto",
            "num_images": request.num_images or 1,
        },
    )
    return {"status": "queued", **_vision_job_payload(record)}


__all__ = ["router"]
