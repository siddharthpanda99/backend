"""
App Ecosystem — Fan Pages & Activity Feed Routes

/api/v1/fan-pages — Fan page data, activity feed, follow/unfollow.

Thin transport layer (Rule 07): parse -> call one SchemaService method ->
shape. All queries/logic live in common_lib SchemaService.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.app_builder.schema import (
    SchemaService,
    AppListingResponse,
    AppListingStatsResponse,
    ReviewResponse,
    BlogPostResponse,
    GuideResponse,
    ThreadResponse,
    ActivityResponse,
    FollowerResponse,
    FanPageDataResponse,
    APIResponse,
)
from common_lib.modules.exceptions import NotFoundError
from app.modules.app_builder.schema.routes.ecosystem_utils import resolve_actor_user_id

logger = logging.getLogger(__name__)
router = APIRouter(tags=["App Fan Pages"])
service = SchemaService()


@router.get("/apps/{app_id}/fan-page", response_model=FanPageDataResponse)
async def get_fan_page(
    app_id: str,
    request: Request,
    db: Session = Depends(get_session),
):
    """Composite fan page data — listing, stats, recent content, activity."""
    # Optional: only true when caller is authenticated and follows this app
    user_id = resolve_actor_user_id(request, required=False)
    try:
        data = service.get_fan_page_data(db, app_id, user_id=user_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))

    return FanPageDataResponse(
        listing=AppListingResponse.model_validate(data["listing"]),
        stats=AppListingStatsResponse(**data["stats"]),
        recent_reviews=[
            ReviewResponse.model_validate(r) for r in data["recent_reviews"]
        ],
        recent_blogs=[BlogPostResponse.model_validate(b) for b in data["recent_blogs"]],
        recent_guides=[GuideResponse.model_validate(g) for g in data["recent_guides"]],
        recent_threads=[
            ThreadResponse.model_validate(t) for t in data["recent_threads"]
        ],
        activity=[ActivityResponse.model_validate(a) for a in data["activity"]],
        follower_count=data["follower_count"],
        is_following=data["is_following"],
    )


@router.get("/apps/{app_id}/activity", response_model=list[ActivityResponse])
async def get_activity_feed(
    app_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_session),
):
    items = service.list_activity_feed_paginated(db, app_id, offset=offset, limit=limit)
    return [ActivityResponse.model_validate(a) for a in items]


# ─── Follow / Unfollow ──────────────────────────────────────────


@router.post("/apps/{app_id}/follow", response_model=APIResponse)
async def follow_app(
    app_id: str,
    request: Request,
    db: Session = Depends(get_session),
):
    message = service.follow_app_by_user(db, app_id, resolve_actor_user_id(request))
    return APIResponse(message=message)


@router.delete("/apps/{app_id}/follow", response_model=APIResponse)
async def unfollow_app(
    app_id: str,
    request: Request,
    db: Session = Depends(get_session),
):
    message = service.unfollow_app_by_user(db, app_id, resolve_actor_user_id(request))
    return APIResponse(message=message)


@router.get("/apps/{app_id}/followers", response_model=list[FollowerResponse])
async def list_followers(
    app_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_session),
):
    items = service.list_followers_paginated(db, app_id, offset=offset, limit=limit)
    return [FollowerResponse.model_validate(f) for f in items]
