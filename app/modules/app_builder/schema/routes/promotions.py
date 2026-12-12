"""
Schema Builder — Environment Promotion Routes

CRUD + workflow endpoints for promoting schema changes between environments
(dev → uat → prod) with diff tracking, approval gates, and rollback.

Thin transport layer (Rule 07): parse -> call one SchemaService method ->
shape. All queries/logic live in common_lib SchemaService.
"""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlmodel import Session

from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.app_builder.schema import (
    SchemaService,
    APIResponse,
)
from common_lib.modules.exceptions import BadRequestError, NotFoundError
from app.modules.app_builder.schema.routes.ecosystem_utils import resolve_actor_user_id

router = APIRouter(prefix="/promotions", tags=["Environment Promotions"])
service = SchemaService()


# ─── CRUD ──────────────────────────────────────────────────────────


@router.get("", response_model=APIResponse)
async def list_promotions(
    app_id: str = Query(..., description="App ID"),
    status: Optional[str] = Query(None, description="Filter by status"),
    db: Session = Depends(get_session),
):
    """List promotion records for an app, optionally filtered by status."""
    items = service.list_promotions(db, app_id, status=status)
    return APIResponse(data=[i.model_dump() for i in items])


@router.get("/{promotion_id}", response_model=APIResponse)
async def get_promotion(promotion_id: str, db: Session = Depends(get_session)):
    """Get a single promotion record by ID."""
    try:
        item = service.get_promotion(db, promotion_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(data=item.model_dump())


@router.post("", response_model=APIResponse)
async def create_promotion(
    data: dict,
    db: Session = Depends(get_session),
):
    """Create a new promotion record (generates diff automatically)."""
    try:
        promotion = service.create_promotion_record(
            db, data.get("app_id"), data.get("from_env"), data.get("to_env")
        )
    except BadRequestError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return APIResponse(data=promotion.model_dump())


@router.delete("/{promotion_id}", response_model=APIResponse)
async def delete_promotion(promotion_id: str, db: Session = Depends(get_session)):
    """Delete a promotion record (only if pending)."""
    try:
        service.delete_promotion_record(db, promotion_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    except BadRequestError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return APIResponse(data={"deleted": True})


# ─── Workflow Actions ─────────────────────────────────────────────


@router.post("/{promotion_id}/approve", response_model=APIResponse)
async def approve_promotion(
    promotion_id: str,
    request: Request,
    data: dict = None,
    db: Session = Depends(get_session),
):
    """Approve a pending promotion (gate before apply)."""
    # Prefer explicit body override for automation, else authenticated actor
    approved_by = (data or {}).get("approved_by") or resolve_actor_user_id(request)
    try:
        item = service.approve_promotion_record(db, promotion_id, approved_by)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    except BadRequestError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return APIResponse(data=item.model_dump())


@router.post("/{promotion_id}/apply", response_model=APIResponse)
async def apply_promotion(
    promotion_id: str,
    db: Session = Depends(get_session),
):
    """Apply an approved promotion (runs migrations + seeds on target env)."""
    try:
        item = service.apply_promotion_record(db, promotion_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    except BadRequestError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return APIResponse(data=item.model_dump())


@router.post("/{promotion_id}/rollback", response_model=APIResponse)
async def rollback_promotion(
    promotion_id: str,
    db: Session = Depends(get_session),
):
    """Rollback an applied promotion (reverses migrations on target env)."""
    try:
        item = service.rollback_promotion_record(db, promotion_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    except BadRequestError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return APIResponse(data=item.model_dump())


@router.get("/{promotion_id}/diff", response_model=APIResponse)
async def get_promotion_diff(
    promotion_id: str,
    db: Session = Depends(get_session),
):
    """Get the full diff for a promotion record."""
    try:
        diff = service.get_promotion_diff_for_record(db, promotion_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(data=diff)


# ─── Isolation Config ─────────────────────────────────────────────


@router.get("/isolation/{app_id}", response_model=APIResponse)
async def get_isolation_config(
    app_id: str,
    db: Session = Depends(get_session),
):
    """Get isolation config for an app."""
    item = service.get_isolation_config_for_app(db, app_id)
    if not item:
        return APIResponse(
            data={"app_id": app_id, "isolation_strategy": "separate_database"}
        )
    return APIResponse(data=item.model_dump())


@router.post("/isolation", response_model=APIResponse)
async def save_isolation_config(
    data: dict,
    db: Session = Depends(get_session),
):
    """Create or update isolation config for an app."""
    try:
        config = service.save_isolation_config_for_app(
            db,
            data.get("app_id"),
            data.get("isolation_strategy", "separate_database"),
        )
    except BadRequestError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return APIResponse(data=config.model_dump())
