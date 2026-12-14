"""Stage workflow routes — a generic alternative to the canvas.

A stage is a subflow. The run pauses at human checkpoints, and a reviewer can
edit a stage's instruction, prompt, or model for one run.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from common_lib.modules.workflows.stage_runtime.service import StageRunService

router = APIRouter(tags=["Stage Workflows"])
_service = StageRunService()


class StartRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    inputs: dict[str, Any] = Field(default_factory=dict)
    overrides: dict[str, dict[str, str]] = Field(default_factory=dict)


class DecideRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: str = Field(description="approved or rejected.")
    actor: str = Field(min_length=1, description="Reviewer name.")
    comment: str = Field(default="", description="Optional note.")
    overrides: dict[str, str] = Field(
        default_factory=dict, description="Instruction, prompt, or model edits."
    )


class ConfigRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instruction: str | None = None
    prompt: str | None = None
    model: str | None = None
    reset: bool = Field(default=False, description="Drop all edits for this stage.")


def _fail(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, PermissionError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ValueError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail={"error": "stage_workflow_error"})


@router.get("", summary="List stage workflow packs")
def list_packs() -> dict[str, Any]:
    return {"packs": _service.packs()}


@router.get("/packs/{key}", summary="One pack with its stages")
def get_pack(key: str) -> dict[str, Any]:
    try:
        return _service.definition(key)
    except Exception as exc:  # noqa: BLE001
        raise _fail(exc)


@router.post("/{key}/runs", summary="Start a stage workflow run")
def start_run(key: str, payload: StartRequest) -> dict[str, Any]:
    try:
        return _service.start(key, payload.inputs, payload.overrides)
    except Exception as exc:  # noqa: BLE001
        raise _fail(exc)


@router.get("/runs", summary="List recent stage runs")
def list_runs(pack: str | None = None, limit: int = 25) -> dict[str, Any]:
    try:
        return {"runs": _service.list_runs(pack=pack, limit=limit)}
    except Exception as exc:  # noqa: BLE001
        raise _fail(exc)


@router.get("/runs/{run_id}", summary="Read a run")
def get_run(run_id: str) -> dict[str, Any]:
    try:
        return _service.get(run_id)
    except Exception as exc:  # noqa: BLE001
        raise _fail(exc)


@router.post(
    "/runs/{run_id}/stage/{stage_id}/decide",
    summary="Approve or reject a checkpoint",
)
def decide(
    run_id: str, stage_id: str, payload: DecideRequest
) -> dict[str, Any]:
    try:
        return _service.decide(
            run_id,
            stage_id,
            payload.decision,
            payload.actor,
            payload.comment,
            payload.overrides,
        )
    except Exception as exc:  # noqa: BLE001
        raise _fail(exc)


@router.patch(
    "/runs/{run_id}/stage/{stage_id}/config",
    summary="Edit a stage for this run",
)
def patch_config(
    run_id: str, stage_id: str, payload: ConfigRequest
) -> dict[str, Any]:
    try:
        return _service.patch_stage(
            run_id,
            stage_id,
            payload.model_dump(exclude_none=True),
            reset=payload.reset,
        )
    except Exception as exc:  # noqa: BLE001
        raise _fail(exc)
