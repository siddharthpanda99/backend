"""Skill Engine transport routes (thin router layer).

All business logic lives in :mod:`common_lib.modules.skill_engine`.
This module only provides the FastAPI transport layer (rule G7).

Mounted at ``/api/v1/skill-engine`` via the ``ROUTER_DEFINITIONS`` entry::

    {
        "router": _skill_engine_router,
        "prefix": "/skill-engine",
        "tags": ["Skill Engine"],
        "auth": True,
        "module": "skill_engine",
        "feature_flag": "skill_engine.enabled",
    }

Endpoints (feature-gated by ``skill_engine.enabled`` at the service layer,
fail-closed OFF by default; prunable at mount time via the entry's
``feature_flag``):

    POST   /skill/create
    GET    /skill/{skill_id}
    GET    /skills
    POST   /skill/update
    POST   /skill/version/create
    GET    /skill/{skill_id}/versions
    POST   /skill/{skill_id}/transition
    POST   /skill/{skill_id}/promote
    POST   /skill/{skill_id}/validate
    POST   /skill/{skill_id}/rollback
    GET    /skill/{skill_id}/quality
    POST   /skill/discover
    POST   /skill/extract
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from common_lib.modules.skill_engine.exceptions import (
    SkillError,
    SkillLifecycleError,
    SkillNotFoundError,
    SkillPromotionError,
    SkillValidationError,
)
from common_lib.modules.skill_engine.feature_flags import FLAG_ENABLED, is_enabled
from common_lib.modules.skill_engine.schemas import (
    SkillDefinitionCreate,
    SkillDefinitionList,
    SkillDefinitionRead,
    SkillDefinitionUpdate,
    SkillOperationResult,
    SkillQualityMetricRead,
    SkillVersionRead,
)
from common_lib.modules.skill_engine.service import SkillService, get_skill_service

router = APIRouter(tags=["skill_engine"])

_service = SkillService()


def _translate(exc: SkillError) -> HTTPException:
    """Map a typed ``SkillError`` to its matching HTTP status (rule G10).

    SkillNotFoundError   -> 404
    SkillValidationError -> 400
    SkillPromotionError  -> 409
    SkillLifecycleError  -> 409
    SkillError (base)    -> 500
    """
    if isinstance(exc, SkillNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, SkillValidationError):
        return HTTPException(status_code=400, detail=exc.message)
    if isinstance(exc, (SkillPromotionError, SkillLifecycleError)):
        return HTTPException(status_code=409, detail=exc.message)
    return HTTPException(status_code=500, detail=exc.message)


def _disabled() -> dict[str, Any]:
    """Fail-closed response when the ``skill_engine.enabled`` flag is off."""
    return {
        "status": "disabled",
        "error": "feature disabled by feature flag: skill_engine",
    }


# ---------------------------------------------------------------------------
# Request models (path + body combos not covered by the common_lib schemas)
# ---------------------------------------------------------------------------


class SkillUpdateRequest(SkillDefinitionUpdate):
    """Body for ``POST /skill/update`` — skill id plus optional patch fields."""

    skill_id: str


class SkillTransitionRequest(BaseModel):
    to_status: str
    criteria_met: dict[str, Any] = Field(default_factory=dict)
    approver: str | None = None
    reason: str = ""


class SkillPromoteRequest(BaseModel):
    to_status: str
    approver: str | None = None
    evidence: dict[str, Any] | None = None


class SkillRollbackRequest(BaseModel):
    to_version: str
    reason: str = ""


class SkillDiscoverRequest(BaseModel):
    domain: str | None = None
    status: str | None = None
    limit: int = Field(default=20, ge=1, le=100)


class SkillExtractRequest(BaseModel):
    execution_ref: str
    name: str
    domain: str = "general"
    description: str = ""


# ---------------------------------------------------------------------------
# Handlers
# ---------------------------------------------------------------------------


@router.post("/skill/create")
async def create_skill(payload: SkillDefinitionCreate) -> dict[str, Any]:
    """Register a new skill definition (candidate status + initial version)."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()
    try:
        return _service.create_skill_definition(payload.model_dump())
    except SkillError as exc:
        raise _translate(exc)


@router.get("/skill/{skill_id}")
async def get_skill(skill_id: str) -> dict[str, Any]:
    """Fetch a single skill definition by id."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()
    try:
        result = _service.get_skill_definition(skill_id)
        if result is None:
            raise SkillNotFoundError(f"skill not found: {skill_id}", skill_id=skill_id)
        return result
    except SkillError as exc:
        raise _translate(exc)


@router.get("/skills")
async def list_skills(
    status: str | None = Query(default=None),
    domain: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> SkillDefinitionList:
    """List skill definitions with optional filters and pagination."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()  # type: ignore[return-value]
    try:
        return _service.list_skill_definitions(
            status=status, domain=domain, limit=limit, offset=offset
        )
    except SkillError as exc:
        raise _translate(exc)


@router.post("/skill/update")
async def update_skill(payload: SkillUpdateRequest) -> dict[str, Any]:
    """Partially update a skill definition (additive patch semantics)."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()
    try:
        updates = {
            k: v
            for k, v in payload.model_dump(exclude_unset=True).items()
            if k != "skill_id" and v is not None
        }
        result = _service.update_skill_definition(payload.skill_id, updates)
        if result is None:
            raise SkillNotFoundError(
                f"skill not found: {payload.skill_id}", skill_id=payload.skill_id
            )
        return result
    except SkillError as exc:
        raise _translate(exc)


@router.post("/skill/version/create")
async def create_skill_version(payload: SkillDefinitionCreate) -> dict[str, Any]:
    """Create a skill definition (which snapshots its initial version).

    skill_engine versions are created implicitly as part of skill definition
    creation; there is no standalone version-create service method, so this
    endpoint delegates to ``create_skill_definition``.
    """
    if not is_enabled(FLAG_ENABLED):
        return _disabled()
    try:
        return _service.create_skill_definition(payload.model_dump())
    except SkillError as exc:
        raise _translate(exc)


@router.get("/skill/{skill_id}/versions")
async def get_skill_versions(skill_id: str) -> list[dict[str, Any]]:
    """All version snapshots for a skill, newest first."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()  # type: ignore[return-value]
    try:
        return _service.get_skill_versions(skill_id)
    except SkillError as exc:
        raise _translate(exc)


@router.post("/skill/{skill_id}/transition")
async def transition_skill(
    skill_id: str, payload: SkillTransitionRequest
) -> dict[str, Any]:
    """Perform a governed lifecycle transition with audit history."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()
    try:
        return _service.transition_skill_lifecycle(
            skill_id=skill_id,
            to_status=payload.to_status,
            criteria_met=payload.criteria_met or None,
            approver=payload.approver or "",
            reason=payload.reason,
        )
    except SkillError as exc:
        raise _translate(exc)


@router.post("/skill/{skill_id}/promote")
async def promote_skill(skill_id: str, payload: SkillPromoteRequest) -> dict[str, Any]:
    """Evidence-driven promotion along valid lifecycle edges."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()
    try:
        return _service.promote_skill(
            skill_id=skill_id,
            to_status=payload.to_status,
            approver=payload.approver or "",
            evidence=payload.evidence,
        )
    except SkillError as exc:
        raise _translate(exc)


@router.post("/skill/{skill_id}/validate")
async def validate_skill_endpoint(skill_id: str) -> dict[str, Any]:
    """Validate a skill definition against declared preconditions/inputs/outputs."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()
    try:
        return _service.validate_skill(skill_id)
    except SkillError as exc:
        raise _translate(exc)


@router.post("/skill/{skill_id}/rollback")
async def rollback_skill(
    skill_id: str, payload: SkillRollbackRequest
) -> dict[str, Any]:
    """Rollback a skill definition to a prior version snapshot."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()
    try:
        return _service.rollback_skill(
            skill_id=skill_id,
            to_version=payload.to_version,
            reason=payload.reason,
        )
    except SkillError as exc:
        raise _translate(exc)


@router.get("/skill/{skill_id}/quality")
async def get_skill_quality(
    skill_id: str,
    metric_name: str | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
) -> list[dict[str, Any]]:
    """Fetch quality metrics for a skill, newest first."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()  # type: ignore[return-value]
    try:
        return _service.get_skill_quality_metrics(
            skill_id=skill_id, metric_name=metric_name, limit=limit
        )
    except SkillError as exc:
        raise _translate(exc)


@router.post("/skill/discover")
async def discover_skills(payload: SkillDiscoverRequest) -> dict[str, Any]:
    """Discover skills matching domain/status."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()
    try:
        return _service.discover_skills(
            domain=payload.domain, status=payload.status, limit=payload.limit
        )
    except SkillError as exc:
        raise _translate(exc)


@router.post("/skill/extract")
async def extract_skill(payload: SkillExtractRequest) -> dict[str, Any]:
    """Extract a candidate skill definition from a recorded successful execution."""
    if not is_enabled(FLAG_ENABLED):
        return _disabled()
    try:
        return _service.extract_skill_from_execution(
            execution_ref=payload.execution_ref,
            name=payload.name,
            domain=payload.domain,
            description=payload.description,
        )
    except SkillError as exc:
        raise _translate(exc)
