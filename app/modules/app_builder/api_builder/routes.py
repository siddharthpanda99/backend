"""
API Builder + Packet + Container Export routes (Waves D-F).

Mounted at /api/v1/api-builder (ROUTER_DEFINITIONS entry; no own prefix).

POST /definitions                    save ApiDefinition (flag-gated)
GET  /definitions                    list definitions
GET  /definitions/{id}               get definition
GET  /definitions/{id}/manifest      route manifest (UI contract)
GET  /definitions/{id}/openapi       standalone OpenAPI spec
GET  /definitions/{id}/graphql       GraphQL SDL+descriptor surface
POST /definitions/{id}/compile       compile and mount onto the live app
POST /preview                        manifest+openapi for an unsaved definition
POST /packets/build                  build an app packet (Wave F)
GET  /packets/check                  platform-import capability report
POST /nodes/publish                  publish app nodes upstream (Wave H)
GET/POST /nodes/grants               list/upsert node permission records (Wave J)
GET/DELETE /nodes/grants/{node_id}   get/delete one permission record
POST /export                         generate a container bundle (Wave E)
GET  /export/{app_id}/download       download the bundle as zip

Thin transport only: parse, flag-gate, delegate to common_lib services,
map typed errors to HTTP at this boundary.
"""

import logging
import os
from pathlib import Path
from typing import Any, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy.orm import Session

from common_lib.modules.integration.ports.data_storage.data_storage_port import (
    get_data_storage_session,
)

logger = logging.getLogger(__name__)


def get_db_session() -> Session:
    session_factory = get_data_storage_session()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database session not available")
    session = session_factory()
    if hasattr(session, "__next__"):
        session = next(session)
    return session


router = APIRouter(tags=["API Builder", "Packets", "Container Export"])
_mounted_api_ids: set[str] = set()


def _require_flag(enabled: bool, env_name: str) -> None:
    if not enabled:
        raise HTTPException(
            status_code=403,
            detail=f"Feature disabled: set {env_name}=true to enable this surface",
        )


def _map_error(exc: Exception) -> HTTPException:
    status = int(getattr(exc, "http_status", 500))
    detail = getattr(exc, "message", None) or str(exc)
    return HTTPException(status_code=status, detail=detail)


class _DefinitionRequest(BaseModel):
    definition: dict[str, Any]


class _PacketBuildRequest(BaseModel):
    source_dir: str
    output_dir: str
    include_workflow_files: bool = True


class _ScaffoldRequest(BaseModel):
    output_dir: str
    packet_dir: Optional[str] = None
    api_definition: Optional[dict[str, Any]] = None
    entity_definitions: Optional[list[dict[str, Any]]] = None
    ui_app: Optional[dict[str, Any]] = None
    app_id: Optional[str] = None
    app_name: Optional[str] = None
    platform_api_dependencies: Optional[list[dict[str, Any]]] = None
    manifest_nodes: Optional[list[dict[str, Any]]] = None


class _ExportRequest(BaseModel):
    app_id: str
    output_dir: Optional[str] = None
    packet_dir: Optional[str] = None
    api_definition: Optional[dict[str, Any]] = None
    entity_definitions: Optional[list[dict[str, Any]]] = None
    schema_bundle_dir: Optional[str] = None
    ui_dir: Optional[str] = None
    targets: Optional[list[str]] = None
    include_ui: bool = True
    image_tag: Optional[str] = None


def _export_root() -> Path:
    root = Path(os.getenv("APP_BUILDER_EXPORT_DIR") or "/tmp/opencode/app-exports")
    root.mkdir(parents=True, exist_ok=True)
    return root


# ─── Definitions ──────────────────────────────────────────────────────


@router.post("/definitions")
async def save_definition(
    request: _DefinitionRequest, db: Session = Depends(get_db_session)
):
    from common_lib.modules.app_builder.api_builder.service import ApiBuilderService
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_api_builder_enabled,
    )

    _require_flag(is_api_builder_enabled(), "APP_BUILDER_API_BUILDER_ENABLED")
    try:
        record = ApiBuilderService().save_definition(db, request.definition)
    except Exception as exc:  # noqa: BLE001 - mapped at transport boundary
        raise _map_error(exc) from exc
    return {
        "id": record.id,
        "name": record.name,
        "base_path": record.base_path,
        "version": record.version,
        "content_hash": record.content_hash,
        "definition": record.definition_json,
    }


@router.get("/definitions")
async def list_definitions(db: Session = Depends(get_db_session)):
    from common_lib.modules.app_builder.api_builder.service import ApiBuilderService
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_api_builder_enabled,
    )

    _require_flag(is_api_builder_enabled(), "APP_BUILDER_API_BUILDER_ENABLED")
    records = ApiBuilderService().list_definitions(db)
    return {
        "items": [
            {
                "id": r.id,
                "name": r.name,
                "base_path": r.base_path,
                "version": r.version,
                "content_hash": r.content_hash,
            }
            for r in records
        ],
        "total": len(records),
    }


@router.get("/definitions/{api_id}")
async def get_definition(api_id: str, db: Session = Depends(get_db_session)):
    from common_lib.modules.app_builder.api_builder.service import ApiBuilderService
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_api_builder_enabled,
    )

    _require_flag(is_api_builder_enabled(), "APP_BUILDER_API_BUILDER_ENABLED")
    try:
        definition = ApiBuilderService().load_definition(db, api_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc
    return definition.model_dump(mode="json")


@router.get("/definitions/{api_id}/manifest")
async def get_manifest(api_id: str, db: Session = Depends(get_db_session)):
    from common_lib.modules.app_builder.api_builder.service import ApiBuilderService
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_api_builder_enabled,
    )

    _require_flag(is_api_builder_enabled(), "APP_BUILDER_API_BUILDER_ENABLED")
    try:
        definition = ApiBuilderService().load_definition(db, api_id)
        return ApiBuilderService().build_manifest(definition)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


@router.get("/definitions/{api_id}/openapi")
async def get_openapi(api_id: str, db: Session = Depends(get_db_session)):
    from common_lib.modules.app_builder.api_builder.service import ApiBuilderService
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_api_builder_enabled,
    )

    _require_flag(is_api_builder_enabled(), "APP_BUILDER_API_BUILDER_ENABLED")
    try:
        definition = ApiBuilderService().load_definition(db, api_id)

        def _factory():
            return get_db_session()

        return ApiBuilderService().build_openapi_spec(definition, _factory)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


@router.get("/definitions/{api_id}/graphql")
async def get_graphql_surface(api_id: str, db: Session = Depends(get_db_session)):
    from common_lib.modules.app_builder.api_builder.service import ApiBuilderService
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_api_builder_enabled,
        is_graphql_enabled,
    )
    from common_lib.modules.app_builder.entity_registry.service import (
        EntityRegistryService,
    )

    _require_flag(is_api_builder_enabled(), "APP_BUILDER_API_BUILDER_ENABLED")
    _require_flag(is_graphql_enabled(), "APP_BUILDER_RUNTIME_GRAPHQL_ENABLED")
    try:
        definition = ApiBuilderService().load_definition(db, api_id)
        entity_definitions: dict[str, Any] = {}
        result = EntityRegistryService().list_entity_types(db, page=1, page_size=200)
        for item in result.items:
            record = EntityRegistryService().get_entity_type(db, item.id)
            if record is not None:
                entity_definitions[item.id] = dict(record.definition_json or {})
        return ApiBuilderService().build_graphql_surface(definition, entity_definitions)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


@router.post("/definitions/{api_id}/compile")
async def compile_definition(
    api_id: str, http_request: Request, db: Session = Depends(get_db_session)
):
    from common_lib.modules.app_builder.api_builder.service import ApiBuilderService
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_api_builder_enabled,
    )

    _require_flag(is_api_builder_enabled(), "APP_BUILDER_API_BUILDER_ENABLED")
    if api_id in _mounted_api_ids:
        raise HTTPException(
            status_code=409, detail=f"ApiDefinition '{api_id}' is already mounted"
        )
    try:
        definition = ApiBuilderService().load_definition(db, api_id)

        def _factory():
            session = get_db_session()
            return session

        compiled = ApiBuilderService().compile_router(definition, _factory)
        http_request.app.include_router(compiled, prefix="/api/v1")
        _mounted_api_ids.add(api_id)
        return {
            "api_id": api_id,
            "mounted": True,
            "manifest": ApiBuilderService().build_manifest(definition),
        }
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


@router.post("/preview")
async def preview_definition(
    request: _DefinitionRequest, db: Session = Depends(get_db_session)
):
    from common_lib.modules.app_builder.api_builder.schemas import (
        validate_api_definition,
    )
    from common_lib.modules.app_builder.api_builder.service import ApiBuilderService
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_api_builder_enabled,
    )

    _require_flag(is_api_builder_enabled(), "APP_BUILDER_API_BUILDER_ENABLED")
    try:
        definition = validate_api_definition(request.definition)

        def _factory():
            return get_db_session()

        service = ApiBuilderService()
        return {
            "manifest": service.build_manifest(definition),
            "openapi": service.build_openapi_spec(definition, _factory),
        }
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


# ─── Packets (Wave F) ─────────────────────────────────────────────────


@router.post("/packets/build")
async def build_packet(request: _PacketBuildRequest):
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_packet_enabled,
    )
    from common_lib.modules.app_builder.packet.service import PacketService

    _require_flag(is_packet_enabled(), "APP_BUILDER_PACKET_ENABLED")
    try:
        return PacketService().build_packet(
            request.source_dir,
            request.output_dir,
            include_workflow_files=request.include_workflow_files,
        )
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


@router.get("/packets/check")
async def check_packet(path: str = Query(..., description="Packet directory to check")):
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_packet_enabled,
    )
    from common_lib.modules.app_builder.packet.service import PacketService

    _require_flag(is_packet_enabled(), "APP_BUILDER_PACKET_ENABLED")
    try:
        return PacketService().check_imports_for_packet(path)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


# ─── Standalone scaffold (Wave G) ─────────────────────────────────────


@router.post("/scaffold")
async def generate_scaffold(request: _ScaffoldRequest):
    """Generate a self-contained standalone app scaffold tree (flag-gated).

    Writes files to ``output_dir`` on the server and returns the
    deterministic index. No installs or docker builds are performed.
    """
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_scaffold_enabled,
    )
    from common_lib.modules.app_builder.scaffold.service import ScaffoldService

    _require_flag(is_scaffold_enabled(), "APP_BUILDER_SCAFFOLD_ENABLED")
    try:
        return ScaffoldService().generate(
            request.output_dir,
            packet_dir=request.packet_dir,
            api_definition=request.api_definition,
            entity_definitions=request.entity_definitions,
            ui_app=request.ui_app,
            app_id=request.app_id,
            app_name=request.app_name,
            platform_api_dependencies=request.platform_api_dependencies,
            manifest_nodes=request.manifest_nodes,
        )
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


# ─── Node publish-upstream (Wave H) ───────────────────────────────────


class _NodePublishRequest(BaseModel):
    app_slug: str
    node_ids: list[str]
    node_specs: list[dict[str, Any]]
    confirm: bool = False
    publish_root: Optional[str] = None
    source_version: Optional[str] = None
    source_packet: Optional[str] = None


@router.post("/nodes/publish")
async def publish_nodes(request: _NodePublishRequest):
    """Plan (default) or execute publish-upstream of app nodes (flag-gated).

    Dry-run unless ``confirm=true``: returns artifacts + validation
    without writing. On confirm, writes under ``publish_root`` and
    records shared permission records when a DB session is available.
    """
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_node_publish_enabled,
    )
    from common_lib.modules.app_builder.node_permissions.publish import (
        NodePublishService,
    )

    _require_flag(is_node_publish_enabled(), "APP_BUILDER_NODE_PUBLISH_ENABLED")
    db = None
    if request.confirm:
        try:
            db = get_db_session()
        except Exception:  # noqa: BLE001 - publish works without permission-store DB
            db = None
    try:
        return NodePublishService().publish(
            request.app_slug,
            request.node_ids,
            node_specs=request.node_specs,
            confirm=request.confirm,
            publish_root=request.publish_root,
            source_version=request.source_version,
            source_packet=request.source_packet,
            db=db,
        )
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc
    finally:
        if db is not None:
            try:
                db.close()
            except Exception:  # noqa: BLE001
                pass


# ─── Node permission grants (Wave H store, Wave J transport) ──────────
# CRUD over NodePermissionRecord via the integration port (rule 06/18 —
# Backend transport never imports the business service directly).
# Flag app_builder.node_permissions OFF → 403, matching the publish
# endpoint's gating pattern in this module.


class _NodeGrantRequest(BaseModel):
    node_id: str
    visibility: str = "private"
    allowed_roles: list[str] = []
    allowed_users: list[str] = []
    owner_app: Optional[str] = None
    source_packet: Optional[str] = None
    source_version: Optional[str] = None


def _node_permission_service() -> Any:
    from common_lib.modules.integration.ports.app_builder.node_permissions_port import (
        get_node_permission_service,
    )

    service = get_node_permission_service()
    if service is None:
        raise HTTPException(
            status_code=503, detail="node_permissions service unavailable"
        )
    return service


def _require_node_permissions_flag() -> None:
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_node_permissions_enabled,
    )

    _require_flag(is_node_permissions_enabled(), "APP_BUILDER_NODE_PERMISSIONS_ENABLED")


@router.get("/nodes/grants")
async def list_node_grants(
    owner_app: Optional[str] = Query(None, description="Filter by owning app slug"),
    db: Session = Depends(get_db_session),
):
    """List node permission records (optionally scoped to one owner app)."""
    _require_node_permissions_flag()
    try:
        items = _node_permission_service().list_permissions(db, owner_app=owner_app)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc
    return {"items": items, "total": len(items)}


@router.post("/nodes/grants")
async def upsert_node_grant(
    request: _NodeGrantRequest, db: Session = Depends(get_db_session)
):
    """Create or replace the permission record for one node id."""
    _require_node_permissions_flag()
    try:
        return _node_permission_service().upsert_permission(
            db,
            node_id=request.node_id,
            visibility=request.visibility,
            allowed_roles=request.allowed_roles,
            allowed_users=request.allowed_users,
            owner_app=request.owner_app,
            source_packet=request.source_packet,
            source_version=request.source_version,
        )
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


@router.get("/nodes/grants/{node_id}")
async def get_node_grant(node_id: str, db: Session = Depends(get_db_session)):
    """Get the permission record for one node id (404 when none exists)."""
    _require_node_permissions_flag()
    try:
        record = _node_permission_service().get_permission(db, node_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc
    if record is None:
        raise HTTPException(
            status_code=404, detail=f"No grant record for node '{node_id}'"
        )
    return record


@router.delete("/nodes/grants/{node_id}")
async def delete_node_grant(node_id: str, db: Session = Depends(get_db_session)):
    """Delete the permission record for one node id (404 when none exists)."""
    _require_node_permissions_flag()
    try:
        deleted = _node_permission_service().delete_permission(db, node_id)
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc
    if not deleted:
        raise HTTPException(
            status_code=404, detail=f"No grant record for node '{node_id}'"
        )
    return {"node_id": node_id, "deleted": True}


# ─── Container export (Wave E) ────────────────────────────────────────


@router.post("/export")
async def export_container(request: _ExportRequest):
    from common_lib.modules.app_builder.container_host.exporter import (
        ContainerExportService,
        ContainerExportError,
    )
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_container_export_enabled,
    )

    _require_flag(is_container_export_enabled(), "APP_BUILDER_CONTAINER_EXPORT_ENABLED")
    output_dir = request.output_dir or str(_export_root() / request.app_id)
    try:
        return ContainerExportService().export_app(
            request.app_id,
            output_dir=output_dir,
            packet_dir=request.packet_dir,
            api_definition=request.api_definition,
            entity_definitions=request.entity_definitions,
            schema_bundle_dir=request.schema_bundle_dir,
            ui_dir=request.ui_dir,
            targets=request.targets,
            include_ui=request.include_ui,
            image_tag=request.image_tag,
        )
    except ContainerExportError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc
    except Exception as exc:  # noqa: BLE001
        raise _map_error(exc) from exc


@router.get("/export/{app_id}/download")
async def download_export(app_id: str, dir: Optional[str] = Query(None)):
    from common_lib.modules.app_builder.container_host.exporter import (
        ContainerExportService,
    )
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_container_export_enabled,
    )

    _require_flag(is_container_export_enabled(), "APP_BUILDER_CONTAINER_EXPORT_ENABLED")
    bundle_dir = Path(dir) if dir else (_export_root() / app_id)
    if not bundle_dir.is_dir():
        raise HTTPException(
            status_code=404, detail=f"No exported bundle for '{app_id}' at {bundle_dir}"
        )
    data = ContainerExportService().export_zip(bundle_dir)
    return Response(
        content=data,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{app_id}-container.zip"'
        },
    )
