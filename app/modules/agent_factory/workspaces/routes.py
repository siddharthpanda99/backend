"""Workspace mode and ownership REST routes (NAOE §10.1–§10.3)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import AgentFactoryError
from common_lib.modules.agent_factory.workspaces.models import (
    OwnershipCreate,
    WorkspaceCreate,
)
from common_lib.modules.agent_factory.workspaces.service import WorkspaceService

router = APIRouter()
_service = WorkspaceService(engine=get_agent_factory_engine())


class WorkspaceRequest(BaseModel):
    name: str
    mode: str = "SHARED"
    root_ref: str | None = None
    mission_id: str | None = None
    owner_agent_id: str | None = None
    metadata: dict[str, Any] = {}
    tenant_id: str = "default"


class OwnershipRequest(BaseModel):
    path: str
    owner_agent_id: str
    write_policy: str = "OWNER_ONLY"
    tenant_id: str = "default"


class WriteCheckRequest(BaseModel):
    path: str
    agent_id: str
    tenant_id: str = "default"


class ArchiveRequest(BaseModel):
    tenant_id: str = "default"


class SnapshotRequest(BaseModel):
    label: str | None = None
    tenant_id: str = "default"


class RollbackRequest(BaseModel):
    tenant_id: str = "default"


def _raise(exc: AgentFactoryError) -> None:
    raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))


@router.post("", response_model=dict)
async def create_workspace(req: WorkspaceRequest) -> dict[str, Any]:
    try:
        row = _service.create_workspace(
            WorkspaceCreate(
                name=req.name,
                mode=req.mode,
                root_ref=req.root_ref,
                mission_id=UUID(req.mission_id) if req.mission_id else None,
                owner_agent_id=UUID(req.owner_agent_id) if req.owner_agent_id else None,
                metadata=req.metadata,
                tenant_id=req.tenant_id,
            )
        )
        return row.model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.get("", response_model=dict)
async def list_workspaces(
    tenant_id: str = "default", mission_id: str | None = None
) -> dict[str, Any]:
    try:
        rows = _service.list_workspaces(
            tenant_id, UUID(mission_id) if mission_id else None
        )
        return {"workspaces": [row.model_dump(mode="json") for row in rows]}
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/{workspace_id}/archive", response_model=dict)
async def archive_workspace(workspace_id: str, req: ArchiveRequest) -> dict[str, Any]:
    try:
        return _service.archive_workspace(UUID(workspace_id), req.tenant_id).model_dump(
            mode="json"
        )
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/{workspace_id}/snapshots", response_model=dict)
async def create_snapshot(workspace_id: str, req: SnapshotRequest) -> dict[str, Any]:
    try:
        return _service.create_snapshot(
            UUID(workspace_id), req.tenant_id, label=req.label
        ).model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.get("/{workspace_id}/snapshots", response_model=dict)
async def list_snapshots(workspace_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        rows = _service.list_snapshots(UUID(workspace_id), tenant_id)
        return {"snapshots": [row.model_dump(mode="json") for row in rows]}
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/{workspace_id}/rollback/{snapshot_id}", response_model=dict)
async def rollback_workspace(
    workspace_id: str, snapshot_id: str, req: RollbackRequest
) -> dict[str, Any]:
    try:
        return _service.rollback_workspace(
            UUID(workspace_id), UUID(snapshot_id), req.tenant_id
        ).model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/{workspace_id}/ownership", response_model=dict)
async def declare_ownership(workspace_id: str, req: OwnershipRequest) -> dict[str, Any]:
    try:
        row = _service.declare_ownership(
            UUID(workspace_id),
            OwnershipCreate(
                path=req.path,
                owner_agent_id=UUID(req.owner_agent_id),
                write_policy=req.write_policy,
            ),
            req.tenant_id,
        )
        return row.model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.get("/{workspace_id}/ownership", response_model=dict)
async def list_ownership(workspace_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        rows = _service.list_ownership(UUID(workspace_id), tenant_id)
        return {"ownership": [row.model_dump(mode="json") for row in rows]}
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/{workspace_id}/check-write", response_model=dict)
async def check_write(workspace_id: str, req: WriteCheckRequest) -> dict[str, Any]:
    try:
        allowed = _service.check_write(
            UUID(workspace_id), req.path, UUID(req.agent_id), req.tenant_id
        )
        return {"allowed": allowed}
    except AgentFactoryError as exc:
        _raise(exc)
