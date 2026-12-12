"""
Schema bundle routes (Wave D) — mounted under /api/v1/schema.

POST /bundles/load       load + normalize a bundle directory (no provisioning)
POST /bundles/provision  provision a bundle onto DATABASE_URL and persist baseline
GET  /bundles/capabilities  store-target capability matrix for a database URL

Thin transport: flag-gate, delegate to SchemaBundleService, map typed
errors at this boundary.
"""

import logging
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.orm import Session

from common_lib.modules.integration.ports.data_storage.data_storage_port import (
    get_data_storage_session,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/bundles", tags=["Schema Bundles"])


def get_db_session() -> Session:
    session_factory = get_data_storage_session()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database session not available")
    session = session_factory()
    if hasattr(session, "__next__"):
        session = next(session)
    return session


def _require_flag(enabled: bool, env_name: str) -> None:
    if not enabled:
        raise HTTPException(
            status_code=403,
            detail=f"Feature disabled: set {env_name}=true to enable schema bundles",
        )


def _map_error(exc: Exception) -> HTTPException:
    status = int(getattr(exc, "http_status", 500))
    if status == 500 and hasattr(exc, "message"):
        status = 422
    return HTTPException(status_code=status, detail=getattr(exc, "message", str(exc)))


class _LoadRequest(BaseModel):
    bundle_dir: str
    schema_id: Optional[str] = None


class _ProvisionRequest(BaseModel):
    bundle_dir: str
    database_url: Optional[str] = None
    schema_id: Optional[str] = None
    allow_destructive: bool = False


@router.post("/load")
async def load_bundle(request: _LoadRequest) -> dict[str, Any]:
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_schema_files_enabled,
    )
    from common_lib.modules.app_builder.schema_bundle.service import SchemaBundleService

    _require_flag(is_schema_files_enabled(), "APP_BUILDER_SCHEMA_FILES_ENABLED")
    try:
        bundle = SchemaBundleService().load_bundle(
            request.bundle_dir, schema_id=request.schema_id
        )
        return {
            "schema_id": bundle.schema_id,
            "store_targets": bundle.store_targets,
            "tables": [t.name for t in bundle.tables],
            "collections": [c.name for c in bundle.collections],
            "node_labels": [n.name for n in bundle.node_labels],
            "edge_types": [e.name for e in bundle.edge_types],
            "vectors": [v.name for v in bundle.vectors],
            "views": [v.name for v in bundle.views],
            "indexes": [i.name for i in bundle.indexes],
            "sources": bundle.sources,
            "normalized": bundle.to_dict(),
        }
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


@router.post("/provision")
async def provision_bundle(
    request: _ProvisionRequest, db: Session = Depends(get_db_session)
) -> dict[str, Any]:
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_schema_files_enabled,
    )
    from common_lib.modules.app_builder.schema_bundle.service import (
        SchemaBundleService,
        engine_from_url,
    )

    _require_flag(is_schema_files_enabled(), "APP_BUILDER_SCHEMA_FILES_ENABLED")
    engine = None
    try:
        if request.database_url:
            engine = engine_from_url(request.database_url)
            target_engine = engine
        else:
            target_engine = db.get_bind()
        return SchemaBundleService().provision_bundle(
            request.bundle_dir,
            target_engine,
            db=db,
            schema_id=request.schema_id,
            allow_destructive=request.allow_destructive,
        )
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc
    finally:
        if engine is not None:
            engine.dispose()


@router.get("/capabilities")
async def bundle_capabilities(
    database_url: Optional[str] = Query(None),
) -> dict[str, Any]:
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_schema_files_enabled,
    )
    from common_lib.modules.app_builder.schema_bundle.service import (
        SchemaBundleService,
        engine_from_url,
    )

    _require_flag(is_schema_files_enabled(), "APP_BUILDER_SCHEMA_FILES_ENABLED")
    if not database_url:
        return SchemaBundleService().store_capabilities(None)
    engine = engine_from_url(database_url)
    try:
        return SchemaBundleService().store_capabilities(engine)
    finally:
        engine.dispose()
