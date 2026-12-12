"""
App Ecosystem — Guides & Walkthroughs Routes

/api/v1/guides — CRUD, steps, publish, completion tracking.

Thin transport layer (Rule 07): parse -> call one SchemaService method ->
shape. All queries/logic live in common_lib SchemaService.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.app_builder.schema import (
    SchemaService,
    GuideCreate,
    GuideUpdate,
    GuideResponse,
    GuideDetailResponse,
    GuideListResponse,
    GuideStepCreate,
    GuideStepUpdate,
    GuideStepResponse,
    GuideCompleteRequest,
    GuideCompletionResponse,
    APIResponse,
)
from common_lib.modules.exceptions import NotFoundError
from app.modules.app_builder.schema.routes.ecosystem_utils import (
    resolve_actor_user_id,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["App Guides"])
service = SchemaService()


# ─── Guides CRUD ────────────────────────────────────────────────


@router.get("/apps/{app_id}/guides", response_model=GuideListResponse)
async def list_guides(
    app_id: str,
    category: Optional[str] = None,
    difficulty: Optional[str] = Query(
        None, pattern=r"^(beginner|intermediate|advanced)$"
    ),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_session),
):
    items, total = service.list_guides_paginated(
        db, app_id, category=category, difficulty=difficulty, offset=offset, limit=limit
    )
    return GuideListResponse(
        items=[GuideResponse.model_validate(i) for i in items],
        total=total,
    )


@router.post("/apps/{app_id}/guides", response_model=GuideResponse, status_code=201)
async def create_guide(
    app_id: str,
    data: GuideCreate,
    request: Request,
    db: Session = Depends(get_session),
):
    record = service.create_guide_with_steps(
        db, app_id, resolve_actor_user_id(request), data
    )
    return GuideResponse.model_validate(record)


@router.get("/guides/{slug}", response_model=GuideDetailResponse)
async def get_guide(slug: str, db: Session = Depends(get_session)):
    try:
        guide, steps = service.get_guide_detail_by_slug(db, slug)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))

    result = GuideDetailResponse.model_validate(guide)
    result.steps = [GuideStepResponse.model_validate(s) for s in steps]
    return result


@router.put("/guides/{guide_id}", response_model=GuideResponse)
async def update_guide(
    guide_id: str, data: GuideUpdate, db: Session = Depends(get_session)
):
    try:
        guide = service.update_guide_record(db, guide_id, data)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return GuideResponse.model_validate(guide)


@router.delete("/guides/{guide_id}", response_model=APIResponse)
async def delete_guide(guide_id: str, db: Session = Depends(get_session)):
    try:
        service.delete_guide_record(db, guide_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(message="Guide deleted")


@router.post("/guides/{guide_id}/publish", response_model=GuideResponse)
async def publish_guide(guide_id: str, db: Session = Depends(get_session)):
    try:
        guide = service.publish_guide_record(db, guide_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return GuideResponse.model_validate(guide)


# ─── Steps ──────────────────────────────────────────────────────


@router.get("/guides/{guide_id}/steps", response_model=list[GuideStepResponse])
async def list_steps(guide_id: str, db: Session = Depends(get_session)):
    steps = service.list_guide_steps(db, guide_id)
    return [GuideStepResponse.model_validate(s) for s in steps]


@router.post(
    "/guides/{guide_id}/steps", response_model=GuideStepResponse, status_code=201
)
async def add_step(
    guide_id: str, data: GuideStepCreate, db: Session = Depends(get_session)
):
    try:
        step = service.add_guide_step(db, guide_id, data)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return GuideStepResponse.model_validate(step)


@router.put("/guide-steps/{step_id}", response_model=GuideStepResponse)
async def update_step(
    step_id: str, data: GuideStepUpdate, db: Session = Depends(get_session)
):
    try:
        step = service.update_guide_step_record(db, step_id, data)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return GuideStepResponse.model_validate(step)


@router.delete("/guide-steps/{step_id}", response_model=APIResponse)
async def delete_step(step_id: str, db: Session = Depends(get_session)):
    try:
        service.delete_guide_step_record(db, step_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(message="Step deleted")


# ─── Completion Tracking ────────────────────────────────────────


@router.post("/guides/{guide_id}/complete", response_model=GuideCompletionResponse)
async def mark_complete(
    guide_id: str,
    data: GuideCompleteRequest,
    request: Request,
    db: Session = Depends(get_session),
):
    try:
        record = service.mark_guide_complete(
            db, guide_id, resolve_actor_user_id(request), data.completed_steps
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return GuideCompletionResponse.model_validate(record)
