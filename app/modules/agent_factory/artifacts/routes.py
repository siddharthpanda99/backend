"""Artifact and version REST routes (NAOE §10.4–§10.5)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.artifacts.models import (
    ArtifactCreate,
    ArtifactVersionCreate,
)
from common_lib.modules.agent_factory.artifacts.service import ArtifactService
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import AgentFactoryError

router = APIRouter()
_service = ArtifactService(engine=get_agent_factory_engine())


class ArtifactRequest(BaseModel):
    name: str
    content: str = ""
    storage_ref: str | None = None
    mime_type: str = "text/plain"
    description: str | None = None
    access_policy: str = "TENANT"
    mission_id: str | None = None
    owner_agent_id: str | None = None
    metadata: dict[str, Any] = {}
    tenant_id: str = "default"


class VersionRequest(BaseModel):
    content: str = ""
    storage_ref: str | None = None
    created_by: str | None = None
    metadata: dict[str, Any] = {}
    tenant_id: str = "default"


class StatusRequest(BaseModel):
    status: str
    tenant_id: str = "default"


class PolicyRequest(BaseModel):
    access_policy: str
    tenant_id: str = "default"


def _raise(exc: AgentFactoryError) -> None:
    raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))


@router.post("", response_model=dict)
async def create_artifact(req: ArtifactRequest) -> dict[str, Any]:
    try:
        row = _service.create_artifact(
            ArtifactCreate(
                name=req.name,
                content=req.content,
                storage_ref=req.storage_ref,
                mime_type=req.mime_type,
                description=req.description,
                access_policy=req.access_policy,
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
async def list_artifacts(
    tenant_id: str = "default",
    mission_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    try:
        rows = _service.list_artifacts(
            tenant_id,
            mission_id=UUID(mission_id) if mission_id else None,
            limit=limit,
            offset=offset,
        )
        return {"artifacts": [row.model_dump(mode="json") for row in rows]}
    except AgentFactoryError as exc:
        _raise(exc)


@router.get("/{artifact_id}", response_model=dict)
async def get_artifact(artifact_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        return _service.get_artifact(UUID(artifact_id), tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/{artifact_id}/versions", response_model=dict)
async def add_version(artifact_id: str, req: VersionRequest) -> dict[str, Any]:
    try:
        row = _service.add_version(
            UUID(artifact_id),
            ArtifactVersionCreate(
                content=req.content,
                storage_ref=req.storage_ref,
                created_by=req.created_by,
                metadata=req.metadata,
            ),
            req.tenant_id,
        )
        return row.model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.get("/{artifact_id}/versions", response_model=dict)
async def list_versions(artifact_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        rows = _service.list_versions(UUID(artifact_id), tenant_id)
        return {"versions": [row.model_dump(mode="json") for row in rows]}
    except AgentFactoryError as exc:
        _raise(exc)


@router.get("/{artifact_id}/compare", response_model=dict)
async def compare_versions(
    artifact_id: str,
    version_a: int,
    version_b: int,
    tenant_id: str = "default",
) -> dict[str, Any]:
    try:
        return _service.compare_versions(UUID(artifact_id), version_a, version_b, tenant_id)
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/{artifact_id}/verification", response_model=dict)
async def set_verification(artifact_id: str, req: StatusRequest) -> dict[str, Any]:
    try:
        return _service.set_verification_status(
            UUID(artifact_id), req.status, req.tenant_id
        ).model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/{artifact_id}/access-policy", response_model=dict)
async def set_access_policy(artifact_id: str, req: PolicyRequest) -> dict[str, Any]:
    try:
        return _service.set_access_policy(
            UUID(artifact_id), req.access_policy, req.tenant_id
        ).model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)
