"""
App Ecosystem — Fan Pages & Activity Feed Routes (Batch 4 port)

Canonical mount mirrors the schema-stack relative paths under
/api/v1/ecosystem.
"""

import logging

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.app_builder.ecosystem.schemas import (
    APIResponse,
    ActivityResponse,
    BlogPostResponse,
    FanPageDataResponse,
    FollowerResponse,
    GuideResponse,
    ReviewResponse,
    ThreadResponse,
)
from common_lib.modules.app_builder.ecosystem.fan_pages import EcosystemFanPageService
from common_lib.modules.app_builder.ecosystem.models import (
    BlogArticleRecord,
    ReviewRecord,
)
from common_lib.modules.exceptions import NotFoundError
from app.modules.app_builder.ecosystem.routes.actor import (
    resolve_actor_user_id,
    resolve_app_key,
)
from app.modules.app_builder.ecosystem.routes.marketplace import listing_response
from app.modules.app_builder.ecosystem.routes.blogs import blog_post_response
from app.modules.app_builder.ecosystem.routes.reviews import review_response

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Ecosystem — Fan Pages"])
service = EcosystemFanPageService()


def _review_resp(record: ReviewRecord) -> ReviewResponse:
    return review_response(record)


def _blog_resp(record: BlogArticleRecord) -> BlogPostResponse:
    return blog_post_response(record)


@router.get("/apps/{app_id}/fan-page", response_model=FanPageDataResponse)
async def get_fan_page(
    app_id: str,
    request: Request,
    db: Session = Depends(get_session),
):
    user_id = resolve_actor_user_id(request, required=False)
    try:
        data = service.get_fan_page_data(
            db, resolve_app_key(db, app_id), user_id=user_id
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))

    return FanPageDataResponse(
        listing=listing_response(data["listing"]) if data.get("listing") else None,
        stats=data["stats"],
        recent_reviews=[_review_resp(r) for r in data["recent_reviews"]],
        recent_blogs=[_blog_resp(b) for b in data["recent_blogs"]],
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
    items = service.list_activity_feed_paginated(
        db, resolve_app_key(db, app_id), offset=offset, limit=limit
    )
    return [ActivityResponse.model_validate(a) for a in items]


@router.post("/apps/{app_id}/follow", response_model=APIResponse)
async def follow_app(
    app_id: str,
    request: Request,
    db: Session = Depends(get_session),
):
    message = service.follow_app_by_user(
        db, resolve_app_key(db, app_id), resolve_actor_user_id(request)
    )
    return APIResponse(message=message)


@router.delete("/apps/{app_id}/follow", response_model=APIResponse)
async def unfollow_app(
    app_id: str,
    request: Request,
    db: Session = Depends(get_session),
):
    message = service.unfollow_app_by_user(
        db, resolve_app_key(db, app_id), resolve_actor_user_id(request)
    )
    return APIResponse(message=message)


@router.get("/apps/{app_id}/followers", response_model=list[FollowerResponse])
async def list_followers(
    app_id: str,
    offset: int = Query(0, ge=0),
    limit: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_session),
):
    items = service.list_followers_paginated(
        db, resolve_app_key(db, app_id), offset=offset, limit=limit
    )
    return [FollowerResponse.model_validate(f) for f in items]
