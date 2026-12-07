"""Swarm routes for Agent Factory (Phase 9). Thin transport; logic in common_lib.

Feature flag ``agent_factory.swarm`` (OFF by default) checked at entry.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
    StateTransitionError,
)
from common_lib.modules.agent_factory.feature_flags import AGENT_FACTORY_SWARM_ENABLED
from common_lib.modules.agent_factory.swarm.service import SwarmService

router = APIRouter()


def _get_service() -> SwarmService:
    return SwarmService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_SWARM_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Dynamic Swarm is disabled (agent_factory.swarm)")


class SwarmLaunchRequest(BaseModel):
    objective: str
    config: dict[str, Any] | None = None
    tenant_id: str = "default"


class SwarmCompositionSaveRequest(BaseModel):
    name: str
    description: str | None = None
    steps: list[dict[str, Any]]
    metadata: dict[str, Any] | None = None
    tenant_id: str = "default"


class SwarmCompositionLaunchRequest(BaseModel):
    objective: str
    composition: dict[str, Any] | str
    approvals: list[str] | None = None
    tenant_id: str = "default"


class SwarmSavedCompositionLaunchRequest(BaseModel):
    objective: str
    approvals: list[str] | None = None
    tenant_id: str = "default"


@router.post("/launch", response_model=dict)
async def launch_swarm(req: SwarmLaunchRequest) -> dict[str, Any]:
    """Launch a dynamic swarm (§12)."""
    try:
        _check_enabled(req.tenant_id)
        return _get_service().launch(req.objective, config=req.config or {}, tenant_id=req.tenant_id)
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except InvalidArgumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except StateTransitionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/compositions/launch", response_model=dict)
async def launch_swarm_composition(req: SwarmCompositionLaunchRequest) -> dict[str, Any]:
    """Launch an inline composition or a saved composition by id/name (NAOE §7.8)."""
    try:
        _check_enabled(req.tenant_id)
        return _get_service().launch_composition(
            req.objective,
            req.composition,
            tenant_id=req.tenant_id,
            approvals=req.approvals,
        )
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except InvalidArgumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/compositions/seed", response_model=dict)
async def seed_swarm_compositions(tenant_id: str = "default") -> dict[str, Any]:
    """Idempotently seed the built-in reusable composition primitives."""
    try:
        _check_enabled(tenant_id)
        return {"created": _get_service().ensure_builtin_compositions(tenant_id)}
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/compositions", response_model=dict)
async def save_swarm_composition(req: SwarmCompositionSaveRequest) -> dict[str, Any]:
    """Create or update a reusable composition (updates bump version)."""
    try:
        _check_enabled(req.tenant_id)
        saved = _get_service().save_composition(
            {
                "name": req.name,
                "description": req.description,
                "steps": req.steps,
                "metadata": req.metadata or {},
            },
            req.tenant_id,
        )
        return saved.model_dump(mode="json")
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except InvalidArgumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/compositions", response_model=dict)
async def list_swarm_compositions(tenant_id: str = "default", limit: int = 100) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        items = _get_service().list_compositions(tenant_id, limit)
        return {"items": [item.model_dump(mode="json") for item in items], "count": len(items)}
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/compositions/{composition_ref}", response_model=dict)
async def get_swarm_composition(
    composition_ref: str, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _get_service().get_composition(composition_ref, tenant_id).model_dump(mode="json")
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/compositions/{composition_ref}/versions", response_model=dict)
async def list_swarm_composition_versions(
    composition_ref: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """List immutable version snapshots for a saved composition."""
    try:
        _check_enabled(tenant_id)
        versions = _get_service().list_composition_versions(composition_ref, tenant_id)
        return {
            "items": [version.model_dump(mode="json") for version in versions],
            "count": len(versions),
        }
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/compositions/{composition_ref}", response_model=dict)
async def delete_swarm_composition(
    composition_ref: str, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return {"deleted": _get_service().delete_composition(composition_ref, tenant_id)}
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/compositions/{composition_ref}/launch", response_model=dict)
async def launch_saved_swarm_composition(
    composition_ref: str, req: SwarmSavedCompositionLaunchRequest
) -> dict[str, Any]:
    """Launch a saved composition by id or unique name."""
    try:
        _check_enabled(req.tenant_id)
        return _get_service().launch_composition(
            req.objective,
            composition_ref,
            tenant_id=req.tenant_id,
            approvals=req.approvals,
        )
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except InvalidArgumentError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/runs", response_model=dict)
async def list_swarm_runs(tenant_id: str = "default", limit: int = 100) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return {"runs": [r.model_dump(mode="json") for r in _get_service().list_runs(tenant_id, limit)]}
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/runs/{run_id}", response_model=dict)
async def get_swarm_run(run_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _get_service().get_run(run_id, tenant_id).model_dump(mode="json")
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=403, detail=str(exc))
    except ResourceNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AgentFactoryError as exc:
        raise HTTPException(status_code=500, detail=str(exc))
