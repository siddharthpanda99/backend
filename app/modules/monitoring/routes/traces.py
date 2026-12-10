"""Distributed tracing API endpoints."""

from fastapi import APIRouter, HTTPException, Query
from typing import Optional

router = APIRouter(prefix="/traces", tags=["Monitoring Traces"])


@router.get("", summary="Get recent traces")
async def get_traces(
    limit: int = Query(
        50, ge=1, le=1000, description="Maximum number of traces to return"
    ),
):
    """Get recent traces with their spans."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    if not is_enabled("observability.tracing_enabled"):
        raise HTTPException(status_code=404, detail="Tracing not enabled")

    obs = get_observability()
    return obs.get_recent_traces(limit)


@router.get("/{trace_id}", summary="Get a specific trace")
async def get_trace(trace_id: str):
    """Get all spans for a specific trace."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    if not is_enabled("observability.tracing_enabled"):
        raise HTTPException(status_code=404, detail="Tracing not enabled")

    obs = get_observability()
    spans = obs.get_trace(trace_id)

    if not spans:
        raise HTTPException(status_code=404, detail=f"Trace {trace_id} not found")

    return {"trace_id": trace_id, "spans": spans}


@router.post("/inject", summary="Inject trace context into carrier")
async def inject_trace_context(
    trace_id: Optional[str] = Query(
        None, description="Trace ID (uses current span if not provided)"
    ),
    span_id: Optional[str] = Query(
        None, description="Span ID (uses current span if not provided)"
    ),
):
    """Inject W3C trace context into a carrier dict for propagation."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    if not is_enabled("observability.tracing_enabled"):
        raise HTTPException(status_code=404, detail="Tracing not enabled")

    obs = get_observability()
    carrier = {}
    carrier = obs.inject_context(carrier, trace_id=trace_id, span_id=span_id)
    return carrier


@router.post("/extract", summary="Extract trace context from carrier")
async def extract_trace_context(carrier: dict):
    """Extract W3C trace context from a carrier dict."""
    from common_lib.modules.observability.flags import is_enabled
    from common_lib.modules.observability import get_observability

    if not is_enabled("observability.tracing_enabled"):
        raise HTTPException(status_code=404, detail="Tracing not enabled")

    obs = get_observability()
    return obs.extract_context(carrier)
