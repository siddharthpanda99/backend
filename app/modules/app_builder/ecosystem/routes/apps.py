"""
App Ecosystem — App CRUD Routes

/api/v1/ecosystem/apps — list, create, get, update, delete apps
/api/v1/ecosystem/apps/{app_id}/entities — link/unlink/list app entities
/api/v1/ecosystem/apps/{app_id}/aggregate — aggregate nodes, workflows, data,
                                               settings for the app UI
"""

import logging
from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.common_lib_integration import common_memory
from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.app_builder.ecosystem.models import AppEntityLinkRecord
from common_lib.modules.app_builder.ecosystem.schemas import (
    AppAggregateRequest,
    AppAggregateResponse,
    AppEntityLinkCreate,
    AppEntityLinkListResponse,
    AppEntityLinkSchema,
    AppInfoCreate,
    AppInfoSchema,
    AppInfoUpdate,
    AppListResponse,
    APIResponse,
)
from common_lib.modules.app_builder.ecosystem.service import EcosystemService

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/apps", tags=["Ecosystem — Apps"])
service = EcosystemService()


def _fetch_entity(
    entity_type: str, entity_id: str, db: Session
) -> dict[str, Any] | None:
    """Fetch node/workflow details from the entity registry via common_memory,
    or from the DB content column for workflow nodes that have YAML content stored."""
    try:
        # First try common_memory for node definitions
        if entity_type in ("node", "node_definition"):
            data = common_memory.get_node_definition(entity_id)
            if data is not None:
                return data.model_dump() if hasattr(data, "model_dump") else dict(data)
        elif entity_type == "workflow":
            data = common_memory.get_workflow_definition(entity_id)
            if data is not None:
                return data.model_dump() if hasattr(data, "model_dump") else dict(data)
    except Exception as exc:  # noqa: BLE001
        logger.debug(
            "common_memory fetch_entity(%s, %s) failed: %s", entity_type, entity_id, exc
        )

    # Fallback: read YAML content from DB content column
    try:
        row = db.execute(
            text(
                "SELECT content FROM ecosystem_app_entity_links WHERE app_id = 'hospital_management' AND entity_type = :et AND entity_id = :eid"
            ),
            {"et": entity_type, "eid": entity_id},
        ).fetchone()
        if row and row[0]:
            return {
                "content": row[0],
                "entity_type": entity_type,
                "entity_id": entity_id,
            }
    except Exception as exc:  # noqa: BLE001
        logger.debug("DB fetch_entity(%s, %s) failed: %s", entity_type, entity_id, exc)

    return None


@router.get("/", response_model=AppListResponse)
async def list_apps(
    category: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=200),
    db: Session = Depends(get_session),
):
    """List all registered ecosystem apps with optional filters."""
    apps, total, active, draft = service.list_apps(
        db,
        category=category,
        status=status,
        search=search,
        page=page,
        page_size=page_size,
    )
    return AppListResponse(
        apps=apps,
        total=total,
        active=active,
        draft=draft,
    )


@router.get("/{app_id}", response_model=AppInfoSchema)
async def get_app(app_id: str, db: Session = Depends(get_session)):
    """Get a single app by ID."""
    app = service.get_app(db, app_id)
    if not app:
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")
    return app


@router.post("/", response_model=APIResponse, status_code=201)
async def create_app(data: AppInfoCreate, db: Session = Depends(get_session)):
    """Register a new app in the ecosystem."""
    try:
        app = service.create_app(db, data)
        return APIResponse(
            status="success",
            message=f"App '{app.name}' created",
            data=app.model_dump(),
        )
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.put("/{app_id}", response_model=APIResponse)
async def update_app(
    app_id: str, data: AppInfoUpdate, db: Session = Depends(get_session)
):
    """Update an existing app's metadata or stats."""
    try:
        app = service.update_app(db, app_id, data)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))
    if not app:
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")
    return APIResponse(
        status="success",
        message=f"App '{app.name}' updated",
        data=app.model_dump(),
    )


@router.delete("/{app_id}", response_model=APIResponse)
async def delete_app(app_id: str, db: Session = Depends(get_session)):
    """Delete an app and all its ecosystem data."""
    success = service.delete_app(db, app_id)
    if not success:
        raise HTTPException(status_code=404, detail=f"App '{app_id}' not found")
    return APIResponse(status="success", message=f"App '{app_id}' deleted")


# ── App ↔ Entity linkage routes (additive, gated by feature flag) ──


@router.post(
    "/{app_id}/entities",
    response_model=AppEntityLinkSchema,
)
async def link_entity_to_app(
    app_id: str,
    data: AppEntityLinkCreate,
    db: Session = Depends(get_session),
):
    """Link an entity (node, workflow, data_source, …) to an app."""
    try:
        result = service.link_entity_to_app(
            db, app_id, data.entity_type, data.entity_id
        )
        return AppEntityLinkSchema(**result["link"])
    except ValueError as e:
        if "disabled" in str(e):
            raise HTTPException(status_code=403, detail=str(e))
        raise HTTPException(status_code=409, detail=str(e))


@router.delete(
    "/{app_id}/entities",
    response_model=dict,
)
async def unlink_entity_from_app(
    app_id: str,
    entity_type: str = Query(..., description="node | workflow | data_source | …"),
    entity_id: str = Query(..., description="ID of the entity to unlink"),
    db: Session = Depends(get_session),
):
    """Unlink an entity from an app."""
    try:
        result = service.unlink_entity_from_app(db, app_id, entity_type, entity_id)
        return {"removed": result["removed"]}
    except ValueError as e:
        if "disabled" in str(e):
            raise HTTPException(status_code=403, detail=str(e))
        raise HTTPException(status_code=409, detail=str(e))


@router.get(
    "/{app_id}/entities",
    response_model=AppEntityLinkListResponse,
)
async def get_app_linked_entities(
    app_id: str,
    entity_type: Optional[str] = Query(
        None, description="Filter by entity type: node | workflow | data_source | …"
    ),
    db: Session = Depends(get_session),
):
    """Get the entities linked to an app."""
    try:
        result = service.get_app_linked_entities(db, app_id, entity_type=entity_type)
        return AppEntityLinkListResponse(
            app_id=result["app_id"],
            links=result["links"],
            total=len(result["links"]),
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get(
    "/{app_id}/aggregate",
    response_model=AppAggregateResponse,
)
async def get_app_aggregate(
    app_id: str,
    entity_types: Optional[str] = Query(
        None,
        description="Comma-separated entity types: node,workflow,data_source,setting",
    ),
    search: Optional[str] = Query(None, description="Text search filter"),
    limit: int = Query(50, ge=1, le=500, description="Max items per category"),
    offset: int = Query(0, ge=0, description="Pagination offset"),
    db: Session = Depends(get_session),
):
    """Aggregate all entities associated with an app for the app UI.

    Returns nodes, workflows, data sources, and settings linked to the app,
    with optional filters applied.
    """
    try:
        etypes = (
            [t.strip() for t in entity_types.split(",") if t.strip()]
            if entity_types
            else None
        )
        result = service.get_app_aggregate(
            db,
            app_id,
            entity_types=etypes,
            search=search,
            limit=limit,
            offset=offset,
            fetch_entity=_fetch_entity,
        )
        return AppAggregateResponse(**result)
    except ValueError as e:
        if "disabled" in str(e):
            raise HTTPException(status_code=403, detail=str(e))
        raise HTTPException(status_code=404, detail=str(e))
