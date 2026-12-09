"""Permission inheritance routes (NAOE §15.2)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import AgentFactoryError
from common_lib.modules.agent_factory.permissions.models import (
    PermissionGrantCreate,
    PermissionScopeType,
)
from common_lib.modules.agent_factory.permissions.service import PermissionsService

router = APIRouter()
_service = PermissionsService(engine=get_agent_factory_engine())


class GrantRequest(BaseModel):
    scope_type: PermissionScopeType
    scope_id: str | None = None
    permission: str
    allowed: bool = True
    conditions: dict[str, Any] = {}
    metadata: dict[str, Any] = {}
    tenant_id: str = "default"


@router.post("", response_model=dict)
async def create_grant(req: GrantRequest) -> dict[str, Any]:
    try:
        row = _service.create_permission_grant(
            PermissionGrantCreate(
                scope_type=req.scope_type,
                scope_id=req.scope_id,
                permission=req.permission,
                allowed=req.allowed,
                conditions=req.conditions,
                metadata=req.metadata,
                tenant_id=req.tenant_id,
            )
        )
        return row.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))


@router.get("", response_model=dict)
async def list_grants(
    tenant_id: str = "default", permission: str | None = None
) -> dict[str, Any]:
    try:
        rows = _service.list_permission_grants(tenant_id, permission)
        return {"grants": [row.model_dump(mode="json") for row in rows]}
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))


@router.get("/resolve", response_model=dict)
async def resolve_permission(
    permission: str,
    tenant_id: str = "default",
    project_id: str | None = None,
    mission_id: str | None = None,
    execution_id: str | None = None,
    user_id: str | None = None,
    agent_id: str | None = None,
    task_id: str | None = None,
) -> dict[str, Any]:
    try:
        return _service.resolve_permission(
            tenant_id,
            permission,
            project_id=project_id,
            mission_id=mission_id,
            execution_id=execution_id,
            user_id=user_id,
            agent_id=agent_id,
            task_id=task_id,
        )
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))
