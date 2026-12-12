"""
App Ecosystem — Marketplace Categories Routes (Batch 4 port)

Canonical mount: /api/v1/ecosystem/marketplace/categories...
Ported from schema-stack ``/api/v1/schema/marketplace/categories...``.
"""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.app_builder.ecosystem.schemas import (
    APIResponse,
    CategoryCreate,
    CategoryResponse,
)
from common_lib.modules.app_builder.ecosystem.listings import (
    EcosystemMarketplaceService,
)
from common_lib.modules.exceptions import ConflictError

router = APIRouter(prefix="/marketplace/categories", tags=["Ecosystem — Categories"])
service = EcosystemMarketplaceService()


@router.get("", response_model=list[CategoryResponse])
async def list_categories_route(db: Session = Depends(get_session)):
    cats = service.list_categories(db)
    return [CategoryResponse.model_validate(c) for c in cats]


@router.post("", response_model=CategoryResponse, status_code=201)
async def create_category(data: CategoryCreate, db: Session = Depends(get_session)):
    try:
        record = service.create_category(db, data)
        return CategoryResponse.model_validate(record)
    except ConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.put("/{category_id}", response_model=CategoryResponse)
async def update_category(
    category_id: str, data: CategoryCreate, db: Session = Depends(get_session)
):
    cat = service.update_category(db, category_id, data)
    if not cat:
        raise HTTPException(status_code=404, detail="Category not found")
    return CategoryResponse.model_validate(cat)


@router.delete("/{category_id}", response_model=APIResponse)
async def delete_category(category_id: str, db: Session = Depends(get_session)):
    success = service.delete_category(db, category_id)
    if not success:
        raise HTTPException(status_code=404, detail="Category not found")
    return APIResponse(message="Category deleted")
