"""
App Ecosystem — Reviews & Ratings Routes

/api/v1/reviews — CRUD, voting, developer responses, rating stats.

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
    ReviewCreate,
    ReviewUpdate,
    ReviewResponse,
    ReviewListResponse,
    ReviewStatsResponse,
    ReviewVoteRequest,
    ReviewRespondRequest,
    APIResponse,
)
from common_lib.modules.exceptions import NotFoundError
from app.modules.app_builder.schema.routes.ecosystem_utils import resolve_actor_user_id

logger = logging.getLogger(__name__)
router = APIRouter(tags=["App Reviews"])
service = SchemaService()


# ─── Reviews CRUD ───────────────────────────────────────────────


@router.get("/apps/{app_id}/reviews", response_model=ReviewListResponse)
async def list_reviews(
    app_id: str,
    sort: Optional[str] = Query(
        None, pattern=r"^(newest|oldest|highest|lowest|helpful)$"
    ),
    rating: Optional[int] = Query(None, ge=1, le=5),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_session),
):
    items, total = service.list_reviews_paginated(
        db, app_id, sort=sort, rating=rating, offset=offset, limit=limit
    )
    return ReviewListResponse(
        items=[ReviewResponse.model_validate(i) for i in items],
        total=total,
    )


@router.post("/apps/{app_id}/reviews", response_model=ReviewResponse, status_code=201)
async def create_review(
    app_id: str,
    data: ReviewCreate,
    request: Request,
    db: Session = Depends(get_session),
):
    record = service.create_review_for_app(
        db, app_id, resolve_actor_user_id(request), data
    )
    logger.info(f"Created review for app '{app_id}' rating={data.rating}")
    return ReviewResponse.model_validate(record)


@router.put("/reviews/{review_id}", response_model=ReviewResponse)
async def update_review(
    review_id: str, data: ReviewUpdate, db: Session = Depends(get_session)
):
    try:
        review = service.update_review_record(db, review_id, data)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return ReviewResponse.model_validate(review)


@router.delete("/reviews/{review_id}", response_model=APIResponse)
async def delete_review(review_id: str, db: Session = Depends(get_session)):
    try:
        service.delete_review_record(db, review_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(message="Review deleted")


# ─── Voting ─────────────────────────────────────────────────────


@router.post("/reviews/{review_id}/vote", response_model=ReviewResponse)
async def vote_review(
    review_id: str,
    data: ReviewVoteRequest,
    request: Request,
    db: Session = Depends(get_session),
):
    try:
        review = service.vote_on_review(
            db, review_id, resolve_actor_user_id(request), data.vote
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return ReviewResponse.model_validate(review)


# ─── Developer Response ─────────────────────────────────────────


@router.post("/reviews/{review_id}/respond", response_model=ReviewResponse)
async def respond_to_review(
    review_id: str, data: ReviewRespondRequest, db: Session = Depends(get_session)
):
    try:
        review = service.respond_to_review(db, review_id, data.response)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return ReviewResponse.model_validate(review)


# ─── Stats ──────────────────────────────────────────────────────


@router.get("/apps/{app_id}/reviews/stats", response_model=ReviewStatsResponse)
async def get_review_stats(app_id: str, db: Session = Depends(get_session)):
    stats = service.get_review_statistics(db, app_id)
    return ReviewStatsResponse(**stats)
