"""Agent memory REST routes (NAOE §9.5)."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    BudgetExceededError,
    ConflictError,
    DependencyError,
    FeatureDisabledError,
    InvalidArgumentError,
    PermissionDeniedError,
    ResourceExhaustedError,
    ResourceNotFoundError,
    StateTransitionError,
    TransientError,
    ValidationError,
)
from common_lib.modules.agent_factory.memory.models import (
    MemoryReadRequest,
    MemoryWriteRequest,
)
from common_lib.modules.agent_factory.memory.service import AgentMemoryService

router = APIRouter()


def _get_service() -> AgentMemoryService:
    if not hasattr(_get_service, "_instance"):
        _get_service._instance = AgentMemoryService(engine=get_agent_factory_engine())
    return _get_service._instance


def _raise_http(exc: AgentFactoryError) -> None:
    """Translate typed Agent Factory failures to their HTTP equivalents."""
    if isinstance(exc, (PermissionDeniedError, FeatureDisabledError)):
        status_code = 403
    elif isinstance(exc, InvalidArgumentError):
        status_code = 400
    elif isinstance(exc, ValidationError):
        status_code = 422
    elif isinstance(exc, ResourceNotFoundError):
        status_code = 404
    elif isinstance(exc, (ConflictError, StateTransitionError, DependencyError)):
        status_code = 409
    elif isinstance(exc, (ResourceExhaustedError, BudgetExceededError)):
        status_code = 429
    elif isinstance(exc, TransientError):
        status_code = 503
    else:
        status_code = 500
    raise HTTPException(status_code=status_code, detail=str(exc)) from exc


@router.post("/write", response_model=dict)
async def write_memory(req: MemoryWriteRequest) -> dict[str, Any]:
    try:
        return _get_service().write_memory(req).model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise_http(exc)


@router.post("/read", response_model=dict)
async def read_memory(req: MemoryReadRequest) -> dict[str, Any]:
    try:
        return _get_service().read_memory(req).model_dump(mode="json")
    except AgentFactoryError as exc:
        _raise_http(exc)
