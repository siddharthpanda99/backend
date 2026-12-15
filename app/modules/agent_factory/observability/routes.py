"""Observability routes for Agent Factory."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    FeatureDisabledError,
    ResourceNotFoundError,
)
from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_OBSERVABILITY_ENABLED,
)
from common_lib.modules.agent_factory.observability.service import ObservabilityService
from common_lib.core.memory import memory_store

router = APIRouter()

_service = ObservabilityService(engine=memory_store.engine)


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_OBSERVABILITY_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Observability is disabled")


def _safe_uuid(value: str | None) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


@router.get("/traces", response_model=dict)
async def list_traces(
    mission_id: str | None = None,
    agent_id: str | None = None,
    session_id: str | None = None,
    status: str | None = None,
    limit: int = Query(default=50, le=1000),
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List traces with filters."""
    try:
        _check_enabled(tenant_id)
        traces = _service.list_traces(
            tenant_id=tenant_id,
            mission_id=_safe_uuid(mission_id),
            agent_id=_safe_uuid(agent_id),
            session_id=_safe_uuid(session_id),
            status=status,
            limit=limit,
            offset=offset,
        )
        return {
            "traces": [t.model_dump(mode="json") for t in traces],
            "count": len(traces),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/traces/{trace_id}", response_model=dict)
async def get_trace(trace_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get a specific trace."""
    try:
        _check_enabled(tenant_id)
        trace = _service.get_trace(trace_id, tenant_id)
        if not trace:
            raise HTTPException(status_code=404, detail="Trace not found")
        return trace.model_dump(mode="json")
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/traces/{trace_id}/spans", response_model=dict)
async def get_trace_spans(
    trace_id: UUID,
    limit: int = Query(default=100, le=1000),
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Get spans for a trace."""
    try:
        _check_enabled(tenant_id)
        spans = _service.get_spans(trace_id, tenant_id, limit, offset)
        return {
            "spans": [s.model_dump(mode="json") for s in spans],
            "count": len(spans),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/spans", response_model=dict)
async def list_spans(
    mission_id: str | None = None,
    agent_id: str | None = None,
    session_id: str | None = None,
    status: str | None = None,
    limit: int = Query(default=100, le=1000),
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List spans with filters."""
    try:
        _check_enabled(tenant_id)
        spans = _service.list_spans(
            tenant_id=tenant_id,
            mission_id=_safe_uuid(mission_id),
            agent_id=_safe_uuid(agent_id),
            session_id=_safe_uuid(session_id),
            status=status,
            limit=limit,
            offset=offset,
        )
        return {
            "spans": [s.model_dump(mode="json") for s in spans],
            "count": len(spans),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/metrics", response_model=dict)
async def get_metrics(
    metric_name: str | None = None,
    mission_id: str | None = None,
    agent_id: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
    limit: int = Query(default=100, le=1000),
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Get metrics with filters."""
    try:
        _check_enabled(tenant_id)
        metrics = _service.get_metrics(
            tenant_id=tenant_id,
            metric_name=metric_name,
            mission_id=_safe_uuid(mission_id),
            agent_id=_safe_uuid(agent_id),
            period_start=period_start,
            period_end=period_end,
            limit=limit,
            offset=offset,
        )
        return {
            "metrics": [m.model_dump(mode="json") for m in metrics],
            "count": len(metrics),
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/analytics", response_model=dict)
async def get_analytics(
    mission_id: str | None = None,
    agent_id: str | None = None,
    period_start: str | None = None,
    period_end: str | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Get analytics summary."""
    try:
        _check_enabled(tenant_id)
        analytics = _service.get_analytics(
            tenant_id=tenant_id,
            mission_id=_safe_uuid(mission_id),
            agent_id=_safe_uuid(agent_id),
            period_start=period_start,
            period_end=period_end,
        )
        return analytics
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/traces/stream")
async def stream_traces(
    mission_id: str | None = None,
    agent_id: str | None = None,
    tenant_id: str = "default",
):
    """Server-sent events stream for real-time traces."""
    try:
        _check_enabled(tenant_id)
        # In production, this would return an SSE stream
        raise HTTPException(status_code=501, detail="SSE streaming not yet implemented")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
