"""
App Ecosystem — Marketplace Routes (Batch 4 port)

Canonical mount: /api/v1/ecosystem/marketplace/...
Ported from schema-stack ``/api/v1/schema/marketplace/...`` (same
relative paths). Listings ARE canonical apps (AppRecord absorbs the
listing fields); see ecosystem/listings.py for the field mapping.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.app_builder.ecosystem.models import AppRecord
from common_lib.modules.app_builder.ecosystem.schemas import (
    APIResponse,
    AppListingCreate,
    AppListingListResponse,
    AppListingResponse,
    AppListingStatsResponse,
    AppListingUpdate,
)
from common_lib.modules.app_builder.ecosystem.listings import (
    EcosystemMarketplaceService,
)
from common_lib.modules.exceptions import ConflictError

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/marketplace", tags=["Ecosystem — Marketplace"])
service = EcosystemMarketplaceService()


def listing_response(record: AppRecord) -> AppListingResponse:
    """Build the listing DTO with canonical-default fallbacks."""
    return AppListingResponse(
        id=record.id,
        app_id=record.id,
        name=record.name,
        slug=record.slug or "",
        description=record.description or "",
        short_description=record.short_description or (record.description or "")[:512],
        icon_url=record.icon_url,
        screenshots=record.screenshots or [],
        category_id=record.category,
        developer_id=record.author or "",
        status=record.status or "draft",
        featured=bool(record.featured),
        featured_order=record.featured_order,
        install_count=record.install_count or 0,
        view_count=record.view_count or 0,
        avg_rating=record.avg_rating or 0.0,
        review_count=record.review_count or 0,
        version=record.version or "0.1.0",
        platforms=record.platform or [],
        tags=record.tags or [],
        created_at=record.created_at,
        updated_at=record.last_modified,
        published_at=record.published_at,
    )


@router.get("/apps", response_model=AppListingListResponse)
async def list_marketplace_apps(
    search: Optional[str] = None,
    category: Optional[str] = None,
    status: Optional[str] = Query(None, pattern=r"^(draft|published|archived)$"),
    featured: Optional[bool] = None,
    sort: Optional[str] = Query(None, pattern=r"^(newest|popular|rating|installs)$"),
    offset: int = Query(0, ge=0),
    limit: int = Query(24, ge=1, le=100),
    db: Session = Depends(get_session),
):
    items, total = service.list_listings(
        db,
        category_slug=category,
        status=status,
        search=search,
        featured=featured,
        sort=sort,
        offset=offset,
        limit=limit,
    )
    return AppListingListResponse(
        items=[listing_response(i) for i in items], total=total
    )


@router.get("/apps/{slug}", response_model=AppListingResponse)
async def get_marketplace_app(slug: str, db: Session = Depends(get_session)):
    listing = service.get_listing_by_slug(db, slug, increment_views=True)
    if not listing:
        raise HTTPException(status_code=404, detail="App not found")
    return listing_response(listing)


@router.post("/apps", response_model=AppListingResponse, status_code=201)
async def create_marketplace_listing(
    data: AppListingCreate, db: Session = Depends(get_session)
):
    try:
        record = service.create_listing(db, data)
        logger.info(f"Created marketplace listing '{data.name}' ({data.slug})")
        return listing_response(record)
    except ConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.put("/apps/{listing_id}", response_model=AppListingResponse)
async def update_marketplace_listing(
    listing_id: str, data: AppListingUpdate, db: Session = Depends(get_session)
):
    listing = service.update_listing(db, listing_id, data)
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found")
    return listing_response(listing)


@router.delete("/apps/{listing_id}", response_model=APIResponse)
async def delete_marketplace_listing(
    listing_id: str, db: Session = Depends(get_session)
):
    success = service.delete_listing(db, listing_id)
    if not success:
        raise HTTPException(status_code=404, detail="Listing not found")
    return APIResponse(message="Listing deleted")


@router.post("/apps/{listing_id}/install", response_model=APIResponse)
async def record_install(listing_id: str, db: Session = Depends(get_session)):
    listing = service.record_install(db, listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found")
    return APIResponse(message=f"Install recorded (total: {listing.install_count})")


@router.get("/apps/{listing_id}/stats", response_model=AppListingStatsResponse)
async def get_app_stats(listing_id: str, db: Session = Depends(get_session)):
    listing = service.get_listing(db, listing_id)
    if not listing:
        raise HTTPException(status_code=404, detail="Listing not found")
    installs = listing.install_count or 0
    views = listing.view_count or 0
    return AppListingStatsResponse(
        installs_today=installs // 30,
        installs_week=installs // 4,
        installs_month=installs,
        views_today=views // 30,
        rating_distribution={"1": 0, "2": 0, "3": 0, "4": 0, "5": 0},
        trending_score=installs * 0.6 + views * 0.4,
    )


@router.get("/featured", response_model=list[AppListingResponse])
async def get_featured(db: Session = Depends(get_session)):
    return [listing_response(i) for i in service.get_featured_listings(db)]


@router.get("/trending", response_model=list[AppListingResponse])
async def get_trending(db: Session = Depends(get_session)):
    return [listing_response(i) for i in service.get_trending_listings(db)]
