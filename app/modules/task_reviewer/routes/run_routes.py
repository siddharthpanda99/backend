"""Run management endpoints."""

import json
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, status
from pydantic import BaseModel

from common_lib.modules.orchestration.review_framework import (
    get_default_review_framework_service,
)
from common_lib.modules.orchestration.review_framework.models import ReviewRun

router = APIRouter(prefix="/runs", tags=["runs"])


class RunSummary(BaseModel):
    """Summary of a review run."""

    run_id: str
    tenant_id: str | None
    user_id: str | None
    status: str
    trace_id: str | None
    created_at: datetime
    updated_at: datetime
    duration_ms: int | None


class RunDetail(BaseModel):
    """Full review run details including request and report."""

    run_id: str
    tenant_id: str | None
    user_id: str | None
    request_json: dict
    report_json: dict | None
    status: str
    trace_id: str | None
    root_span_id: str | None
    duration_ms: int | None
    created_at: datetime
    updated_at: datetime


def _parse_json_field(value: str | None) -> dict | None:
    """Parse a stored JSON string field back into a dict (None-safe)."""
    if not value:
        return None
    try:
        parsed = json.loads(value)
    except (TypeError, ValueError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _to_summary(run: ReviewRun) -> RunSummary:
    return RunSummary(
        run_id=str(run.run_id),
        tenant_id=run.tenant_id,
        user_id=run.user_id,
        status=run.status,
        trace_id=run.trace_id,
        created_at=run.created_at,
        updated_at=run.updated_at,
        duration_ms=run.duration_ms,
    )


def _to_detail(run: ReviewRun) -> RunDetail:
    return RunDetail(
        run_id=str(run.run_id),
        tenant_id=run.tenant_id,
        user_id=run.user_id,
        request_json=_parse_json_field(run.request_json) or {},
        report_json=_parse_json_field(run.report_json),
        status=run.status,
        trace_id=run.trace_id,
        root_span_id=run.root_span_id,
        duration_ms=run.duration_ms,
        created_at=run.created_at,
        updated_at=run.updated_at,
    )


def _validate_run_id(run_id: str) -> UUID:
    try:
        return UUID(run_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Invalid run_id format (must be UUID)",
        )


@router.get(
    "/",
    response_model=list[RunSummary],
    status_code=status.HTTP_200_OK,
    summary="List review runs",
    description="List review runs with optional filtering and pagination.",
)
async def list_runs(
    tenant_id: str | None = Query(None, description="Filter by tenant"),
    user_id: str | None = Query(None, description="Filter by user"),
    status_filter: str | None = Query(
        None, alias="status", description="Filter by status"
    ),
    limit: int = Query(50, ge=1, le=200, description="Max results"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
) -> list[RunSummary]:
    """List review runs with optional filters."""
    service = get_default_review_framework_service()
    runs = service.list_runs(
        tenant_id=tenant_id,
        user_id=user_id,
        status=status_filter,
        limit=limit,
        offset=offset,
    )
    return [_to_summary(run) for run in runs]


@router.get(
    "/{run_id}",
    response_model=RunDetail,
    status_code=status.HTTP_200_OK,
    summary="Get a specific review run",
    description="Get full details of a review run including request and report.",
)
async def get_run(run_id: str) -> RunDetail:
    """Get a specific review run by ID."""
    _validate_run_id(run_id)
    service = get_default_review_framework_service()
    run = service.get_run(run_id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Review run '{run_id}' not found",
        )
    return _to_detail(run)


@router.get(
    "/{run_id}/report",
    response_model=dict,
    status_code=status.HTTP_200_OK,
    summary="Get the report for a specific run",
    description="Get just the ReviewReport from a specific run.",
)
async def get_run_report(run_id: str) -> dict:
    """Get the report for a specific run."""
    _validate_run_id(run_id)
    service = get_default_review_framework_service()
    report = service.get_run_report(run_id)
    if report is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No completed report found for run '{run_id}'",
        )
    return report
