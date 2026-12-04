"""Rig routes for Agent Factory (§13.1).

Rigs bundle repository references, project configuration, agent assignments,
formulas, orders, worktrees, resource limits, integration rules, memory
references and artifact storage for an execution environment.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
)
from common_lib.modules.agent_factory.rigs.service import RigService

router = APIRouter()
_service = RigService(engine=get_agent_factory_engine())


class RigCreateRequest(BaseModel):
    name: str
    description: str | None = None
    project_id: str | None = None
    repository_references: list[dict[str, Any]] | None = None
    project_configuration: dict[str, Any] | None = None
    agent_assignments: list[dict[str, Any]] | None = None
    formulas: list[str] | None = None
    orders: list[str] | None = None
    worktrees: list[dict[str, Any]] | None = None
    resource_limits: dict[str, Any] | None = None
    integration_rules: dict[str, Any] | None = None
    memory_references: list[str] | None = None
    artifact_storage: dict[str, Any] | None = None
    tenant_id: str = "default"


class RigUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    project_id: str | None = None
    repository_references: list[dict[str, Any]] | None = None
    project_configuration: dict[str, Any] | None = None
    agent_assignments: list[dict[str, Any]] | None = None
    formulas: list[str] | None = None
    orders: list[str] | None = None
    worktrees: list[dict[str, Any]] | None = None
    resource_limits: dict[str, Any] | None = None
    integration_rules: dict[str, Any] | None = None
    memory_references: list[str] | None = None
    artifact_storage: dict[str, Any] | None = None


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ResourceNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, InvalidArgumentError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


@router.post("", response_model=dict)
async def create_rig(req: RigCreateRequest) -> dict[str, Any]:
    """Create a rig."""
    try:
        data = req.model_dump(exclude={"tenant_id"})
        return _service.create_rig(data, req.tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("", response_model=dict)
async def list_rigs(tenant_id: str = "default", limit: int = 100) -> dict[str, Any]:
    """List rigs for a tenant."""
    try:
        rigs = _service.list_rigs(tenant_id, limit=limit)
        return {"items": [r.model_dump(mode="json") for r in rigs], "count": len(rigs)}
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/{rig_id}", response_model=dict)
async def get_rig(rig_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get a rig by id."""
    try:
        return _service.get_rig(rig_id, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.patch("/{rig_id}", response_model=dict)
async def update_rig(
    rig_id: UUID, req: RigUpdateRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Update rig fields (partial)."""
    try:
        data = req.model_dump(exclude_unset=True, exclude_none=True)
        return _service.update_rig(rig_id, data, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc
