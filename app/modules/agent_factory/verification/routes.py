"""Verification profile and run REST routes (NAOE §11)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import AgentFactoryError
from common_lib.modules.agent_factory.verification.models import (
    CheckResult,
    VerificationProfileCreate,
    VerificationProfileUpdate,
    VerificationRunRequest,
)
from common_lib.modules.agent_factory.verification.service import VerificationService

router = APIRouter()
_service = VerificationService(engine=get_agent_factory_engine())


class ProfileRequest(BaseModel):
    name: str
    description: str | None = None
    checks: list[dict[str, Any]] = []
    max_revisions: int = 2
    required_acceptance: bool = True
    metadata: dict[str, Any] = {}
    tenant_id: str = "default"


class ProfileUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    checks: list[dict[str, Any]] | None = None
    max_revisions: int | None = None
    required_acceptance: bool | None = None
    active: bool | None = None
    metadata: dict[str, Any] | None = None
    tenant_id: str = "default"


class RunRequest(BaseModel):
    subject_type: str = "work_item"
    subject_id: str
    results: list[CheckResult] = []
    evidence: dict[str, Any] = {}
    tenant_id: str = "default"


class RevisionRequest(BaseModel):
    results: list[CheckResult] = []
    evidence: dict[str, Any] = {}
    tenant_id: str = "default"


class AcceptanceRequest(BaseModel):
    accepted: bool
    tenant_id: str = "default"


def _raise(exc: AgentFactoryError) -> None:
    raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))


@router.post("/profiles", response_model=dict)
async def create_profile(req: ProfileRequest) -> dict[str, Any]:
    try:
        row = _service.create_profile(
            VerificationProfileCreate(
                name=req.name,
                description=req.description,
                checks=req.checks,
                max_revisions=req.max_revisions,
                required_acceptance=req.required_acceptance,
                metadata=req.metadata,
                tenant_id=req.tenant_id,
            )
        )
        return row.model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.get("/profiles", response_model=dict)
async def list_profiles(tenant_id: str = "default", active_only: bool = True) -> dict[str, Any]:
    try:
        rows = _service.list_profiles(tenant_id, active_only)
        return {"profiles": [row.model_dump(mode="json") for row in rows]}
    except AgentFactoryError as exc:
        _raise(exc)


@router.get("/profiles/{profile_id}", response_model=dict)
async def get_profile(profile_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        return _service.get_profile(UUID(profile_id), tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.patch("/profiles/{profile_id}", response_model=dict)
async def update_profile(profile_id: str, req: ProfileUpdateRequest) -> dict[str, Any]:
    try:
        row = _service.update_profile(
            UUID(profile_id),
            VerificationProfileUpdate(
                name=req.name,
                description=req.description,
                checks=req.checks,
                max_revisions=req.max_revisions,
                required_acceptance=req.required_acceptance,
                active=req.active,
                metadata=req.metadata,
            ),
            req.tenant_id,
        )
        return row.model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/profiles/{profile_id}/runs", response_model=dict)
async def run_verification(profile_id: str, req: RunRequest) -> dict[str, Any]:
    try:
        row = _service.run_verification(
            UUID(profile_id),
            VerificationRunRequest(
                subject_type=req.subject_type,
                subject_id=req.subject_id,
                results=req.results,
                evidence=req.evidence,
            ),
            req.tenant_id,
        )
        return row.model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.get("/runs/{run_id}", response_model=dict)
async def get_run(run_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        return _service.get_run(UUID(run_id), tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.get("/runs/{run_id}/results", response_model=dict)
async def list_results(run_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        rows = _service.list_results(UUID(run_id), tenant_id)
        return {"results": [row.model_dump(mode="json") for row in rows]}
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/runs/{run_id}/revision", response_model=dict)
async def start_revision(run_id: str, req: RevisionRequest) -> dict[str, Any]:
    try:
        row = _service.start_revision(
            UUID(run_id),
            req.tenant_id,
            results=req.results,
            evidence=req.evidence,
        )
        return row.model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)


@router.post("/runs/{run_id}/acceptance", response_model=dict)
async def set_acceptance(run_id: str, req: AcceptanceRequest) -> dict[str, Any]:
    try:
        return _service.set_acceptance(
            UUID(run_id), req.accepted, req.tenant_id
        ).model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise(exc)
