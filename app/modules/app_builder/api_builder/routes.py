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

import json
import logging
import os
import tempfile
from pathlib import Path
from typing import Any, Optional

from fastapi import (
    APIRouter,
    Body,
    Depends,
    FastAPI,
    Header,
    HTTPException,
    Query,
    Request,
    WebSocket,
)
from fastapi.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session
from sqlmodel import SQLModel

from common_lib.modules.app_builder.container_host.config import HostConfig
from common_lib.modules.app_builder.container_host.host import (
    EntityEventBus,
    _ensure_metadata_tables,
    _load_definition_source,
)
from common_lib.modules.integration.ports.data_storage.data_storage_port import (
    get_data_storage_session,
)
from common_lib.modules.app_builder.yaml_app.bundle import BundleBuilder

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


# ──────────────────────────────────────────────────────────────────
# Container host app factory (moved here from common_lib per rule 07)
# ──────────────────────────────────────────────────────────────────


def create_host_app(
    definition_dir: str | Path | None = None,
    database_url: str | None = None,
    *,
    engine: Any = None,
    session_factory: Any = None,
    workflow_runner: Any = None,
    node_executor: Any = None,
) -> Any:
    """Build the generic host FastAPI app for a packet/definition dir."""
    config = HostConfig.from_env(
        {
            **({"APP_DEFINITION_DIR": str(definition_dir)} if definition_dir else {}),
            **({"DATABASE_URL": database_url} if database_url else {}),
        }
    )
    engine = engine or create_engine(
        config.database_url,
        connect_args={"check_same_thread": False}
        if config.database_url.startswith("sqlite")
        else {},
    )
    session_factory = session_factory or (lambda: Session(engine))
    # Wave J item 2: entity-change events for GraphQL subscriptions.
    event_bus = EntityEventBus()

    source = _load_definition_source(config.definition_dir)
    manifest = source["manifest"]

    # 1. platform imports FIRST — required miss fails the boot, nothing mounted.
    import_report: dict[str, Any] | None = None
    if manifest is not None:
        from common_lib.modules.app_builder.packet.service import PacketService

        import_report = PacketService().assert_imports(
            manifest, engine=engine
        )  # raises PlatformImportError

    app = FastAPI(
        title=(manifest.app.name if manifest else "app-builder host"), version="1.0.0"
    )
    boot_errors: list[str] = []
    provisioned_entities: list[str] = []

    _ensure_metadata_tables(engine)

    # 2. schema bundle
    schema_result: dict[str, Any] | None = None
    if source["schema_bundle"] is not None:
        from common_lib.modules.app_builder.schema_bundle.service import (
            SchemaBundleService,
        )

        try:
            with session_factory() as db:
                schema_result = SchemaBundleService().provision_normalized(
                    source["schema_bundle"], engine, db=db
                )
        except Exception as exc:  # noqa: BLE001 - degrade with health visibility
            boot_errors.append(f"schema_bundle: {exc}")
            logger.error("container_host.schema.provision_failed error=%s", exc)

    # 3. entity definitions -> registry + provisioner (real tables)
    for raw_definition in source["entity_definitions"]:
        entity_id = str(
            raw_definition.get("id") or (manifest.app.id if manifest else "app")
        )
        definition = {**raw_definition, "id": entity_id}
        try:
            from common_lib.modules.app_builder.entity_registry.provisioner import (
                EntityProvisioner,
            )
            from common_lib.modules.app_builder.entity_registry.service import (
                EntityRegistryService,
            )

            with session_factory() as db:
                service = EntityRegistryService()
                if service.get_entity_type(db, entity_id) is None:
                    service.create_entity_type(db, definition)
            with session_factory() as db:
                result = EntityProvisioner().provision_sync(
                    entity_id, db=db, engine=engine
                )
            if result.get("success"):
                provisioned_entities.append(entity_id)
            else:
                boot_errors.append(
                    f"entity {entity_id}: provisioning failed: {result.get('message')}"
                )
        except Exception as exc:  # noqa: BLE001
            boot_errors.append(f"entity {entity_id}: {exc}")
            logger.error(
                "container_host.entity.provision_failed entity=%s error=%s",
                entity_id,
                exc,
            )

    # 3b. optional forms/ dir (legacy layout): <id>.json form definitions
    forms_dir = config.definition_dir / "forms"
    if forms_dir.is_dir():
        from common_lib.modules.app_builder.forms.schemas import FormDefinitionCreate
        from common_lib.modules.app_builder.forms.service import FormService

        for path in sorted(forms_dir.glob("*.json")):
            try:
                with session_factory() as db:
                    FormService().create_form(
                        db,
                        FormDefinitionCreate.model_validate_json(
                            path.read_text(encoding="utf-8")
                        ),
                    )
            except Exception as exc:  # noqa: BLE001
                boot_errors.append(f"form {path.name}: {exc}")

    # 4. API definition: persist + compile + mount under /api/v1
    api_definition = source["api_definition"]
    workflow_routes_covered: set[str] = set()
    if api_definition is not None:
        from common_lib.modules.app_builder.api_builder.service import ApiBuilderService
        from common_lib.modules.app_builder.entity_registry.feature_flags import (
            is_api_builder_enabled,
        )

        with session_factory() as db:
            ApiBuilderService().save_definition(
                db, api_definition.model_dump(mode="json")
            )
        for route in api_definition.routes:
            if route.handler.kind == "workflow":
                ref = route.handler.ref or {}
                wid = str(
                    ref.get("workflow_id") or ref.get("workflow") or ref.get("id") or ""
                )
                if wid:
                    workflow_routes_covered.add(wid)
        if is_api_builder_enabled():
            router = ApiBuilderService().compile_router(
                api_definition,
                session_factory,
                workflow_runner=workflow_runner,
                node_executor=node_executor,
                mutation_publisher=event_bus.publish,
            )
            app.include_router(router, prefix="/api/v1")
        else:
            boot_errors.append(
                "api_builder flag OFF (APP_BUILDER_API_BUILDER_ENABLED) — compiled routes not mounted"
            )
            logger.warning(
                "container_host.api_routes.not_mounted flag_off api_id=%s",
                api_definition.id,
            )

    # 5. auto-expose workflow entrypoints not already covered by an api route
    expansion = source["workflow_expansion"] or {}
    expose_map: dict[str, list[str]] = {}
    for exp in expansion.get("expansions", []):
        for wid in exp.get("entrypoints", []):
            expose_map[wid] = list(exp.get("expose_as") or ["api", "mcp", "ui_binding"])
    auto_workflows: list[str] = []
    for wid, surfaces in sorted(expose_map.items()):
        if "api" not in surfaces or wid in workflow_routes_covered:
            continue

        async def _run_workflow(
            request: Request, workflow_id: str = wid
        ) -> dict[str, Any]:
            payload = {}
            try:
                payload = await request.json()
            except Exception:  # noqa: BLE001 - empty body is a valid run input
                payload = {}
            from common_lib.modules.app_builder.api_builder.compiler import (
                default_workflow_runner,
            )

            runner = workflow_runner or default_workflow_runner
            try:
                result = runner(
                    workflow_id,
                    payload if isinstance(payload, dict) else {"value": payload},
                )
            except Exception as exc:  # noqa: BLE001 - typed mapping below
                status = int(getattr(exc, "http_status", 502))
                raise HTTPException(
                    status_code=status, detail=getattr(exc, "message", str(exc))
                ) from exc
            return {"workflow_id": workflow_id, "result": result}

        slug = "".join(c if c.isalnum() or c == "_" else "_" for c in wid).strip("_")
        _run_workflow.__name__ = f"run_workflow_{slug}"
        _run_workflow.__annotations__ = {"request": Request, "return": dict}
        app.post(
            f"/api/v1/workflows/{slug}/run",
            operation_id=f"run_workflow_{slug}",
            tags=["Workflows"],
            summary=f"Run workflow {wid}",
        )(_run_workflow)
        auto_workflows.append(wid)

    # 6. GraphQL SDL/descriptor endpoints (Wave B machinery; flag-gated)
    #    + live execution (Wave I): schema built at boot from the packet's
    #    entity definitions + ApiDefinition graphql_operation routes via the
    #    selected engine (env APP_BUILDER_GRAPHQL_ENGINE > manifest
    #    graphql.engine > strawberry). The APP_BUILDER_RUNTIME_GRAPHQL_ENABLED
    #    flag still gates every GraphQL surface; a manifest
    #    graphql.enabled=false disables live execution for this packet.
    entity_definitions_by_id = {
        str(d.get("id") or (manifest.app.id if manifest else "")): d
        for d in source["entity_definitions"]
    }

    def _graphql_gate() -> None:
        from common_lib.modules.app_builder.entity_registry.feature_flags import (
            is_graphql_enabled,
        )

        if not is_graphql_enabled():
            raise HTTPException(
                status_code=403,
                detail="Feature disabled: set APP_BUILDER_RUNTIME_GRAPHQL_ENABLED=true",
            )

    manifest_graphql: dict[str, Any] | None = None
    if manifest is not None and getattr(manifest, "graphql", None) is not None:
        manifest_graphql = {
            "engine": manifest.graphql.engine,
            "enabled": manifest.graphql.enabled,
        }
    graphql_service: Any = None
    graphql_built_schema: Any = None
    graphql_engine_name: str | None = None
    try:
        from common_lib.modules.app_builder.entity_registry.feature_flags import (
            is_graphql_enabled,
        )

        if is_graphql_enabled() and (manifest_graphql or {}).get("enabled", True):
            from common_lib.modules.app_builder.entity_registry.graphql_engines import (
                GraphQLExecutionService,
            )

            graphql_service = GraphQLExecutionService()
            graphql_engine_name = graphql_service.resolve_engine(manifest_graphql)
            if entity_definitions_by_id:
                # Subscriptions: strawberry only (Wave J item 2). Ariadne/
                # Graphene stay sync-only (documented in the adapter).
                graphql_built_schema = graphql_service.build_schema(
                    entity_definitions_by_id,
                    api_definition=api_definition,
                    manifest_graphql=manifest_graphql,
                    include_subscriptions=(graphql_engine_name == "strawberry"),
                )
    except Exception as exc:  # noqa: BLE001 - degraded boot, visible in /health
        boot_errors.append(f"graphql: {getattr(exc, 'message', str(exc))}")
        logger.error("container_host.graphql.build_failed error=%s", exc)
        graphql_built_schema = None

    def _graphql_execution_gate() -> None:
        _graphql_gate()
        if manifest_graphql is not None and not manifest_graphql.get("enabled", True):
            raise HTTPException(
                status_code=403,
                detail="GraphQL disabled by packet manifest (graphql.enabled=false)",
            )
        if graphql_built_schema is None:
            raise HTTPException(
                status_code=503,
                detail="GraphQL live schema not built (see /health boot_errors)",
            )

    def _graphql_roles(raw_header: str | None) -> list[str] | None:
        if not raw_header:
            return None
        roles = [part.strip() for part in raw_header.split(",") if part.strip()]
        return roles or None

    def _graphql_execute_document(
        *, query: str, variables: Any, operation_name: Any, roles: list[str] | None
    ) -> Any:
        result = graphql_service.execute(
            graphql_built_schema,
            query,
            variables=variables if isinstance(variables, dict) else None,
            context={
                "session_factory": session_factory,
                "roles": roles,
                "api_definition": api_definition,
                "event_bus": event_bus,
                "mutation_publisher": event_bus.publish,
            },
            operation_name=operation_name if isinstance(operation_name, str) else None,
        )
        return JSONResponse(result)

    async def graphql_descriptor() -> Any:
        _graphql_gate()
        from common_lib.modules.app_builder.entity_registry.graphql_sdl import (
            build_graphql_descriptor,
        )

        out: dict[str, Any] = {
            "entities": {
                eid: build_graphql_descriptor(d)
                for eid, d in entity_definitions_by_id.items()
                if eid
            }
        }
        if api_definition is not None:
            from common_lib.modules.app_builder.api_builder.graphql_ops import (
                build_api_graphql_surface,
            )

            out["api"] = build_api_graphql_surface(
                api_definition, entity_definitions_by_id
            )
        return out

    async def graphql_sdl() -> Any:
        _graphql_gate()

        from common_lib.modules.app_builder.entity_registry.graphql_sdl import build_sdl

        parts = [build_sdl(d) for d in entity_definitions_by_id.values() if d]
        if api_definition is not None:
            from common_lib.modules.app_builder.api_builder.graphql_ops import (
                build_api_graphql_surface,
            )

            parts.append(
                build_api_graphql_surface(api_definition, entity_definitions_by_id)[
                    "sdl_additions"
                ]
            )
        return PlainTextResponse("\n".join(parts))

    # Wave I live execution: POST /graphql, GET /graphql (sdl|query), GET /graphql/sdl.
    # NOTE: handlers avoid a bare `Request` parameter — with postponed
    # annotations FastAPI cannot resolve the locally-imported Request type
    # and would treat it as a query param (cf. _run_workflow above).
    async def graphql_execute(
        body: dict[str, Any] = Body(...),
        x_roles: str | None = Header(None, alias="X-Roles"),
    ) -> Any:
        _graphql_execution_gate()
        if not isinstance(body, dict) or not isinstance(body.get("query"), str):
            raise HTTPException(
                status_code=400,
                detail="GraphQL execution requires a JSON body with a 'query' string",
            )
        return _graphql_execute_document(
            query=body["query"],
            variables=body.get("variables"),
            operation_name=body.get("operationName"),
            roles=_graphql_roles(x_roles),
        )

    async def graphql_live_sdl() -> Any:
        _graphql_execution_gate()

        return PlainTextResponse(graphql_service.get_sdl(graphql_built_schema))

    async def graphql_get(
        query: str | None = Query(None),
        variables: str | None = Query(None),
        operationName: str | None = Query(None),
        sdl: str | None = Query(None),
        x_roles: str | None = Header(None, alias="X-Roles"),
    ) -> Any:
        _graphql_execution_gate()

        if sdl is not None or not query:
            return PlainTextResponse(graphql_service.get_sdl(graphql_built_schema))
        parsed_variables: Any = None
        if variables:
            try:
                parsed_variables = json.loads(variables)
            except Exception:  # noqa: BLE001 - bad JSON variables treated as absent
                parsed_variables = None
        return _graphql_execute_document(
            query=query,
            variables=parsed_variables,
            operation_name=operationName,
            roles=_graphql_roles(x_roles),
        )

    # Wave J item 2: GraphQL subscriptions over WS (strawberry only).
    # Minimal graphql-transport-ws protocol: connection_init/ack,
    # subscribe -> next..., ping/pong, complete. Registered only when the
    # built schema carries subscriptions; flag-gated like every other
    # GraphQL surface (APP_BUILDER_RUNTIME_GRAPHQL_ENABLED).
    if graphql_built_schema is not None and getattr(
        graphql_built_schema, "include_subscriptions", False
    ):

        async def graphql_ws(websocket: WebSocket) -> None:
            import asyncio

            from fastapi import WebSocketDisconnect

            from common_lib.modules.app_builder.entity_registry.graphql_engines.base import (
                EngineContext,
                format_errors,
            )

            await websocket.accept()
            try:
                _graphql_execution_gate()
            except HTTPException:
                await websocket.close(code=4403)
                return

            pumps: dict[str, Any] = {}

            async def _pump(sub_id: str, result_gen: Any) -> None:
                try:
                    async for result in result_gen:
                        payload: dict[str, Any] = {"data": result.data}
                        errors = format_errors(result.errors)
                        if errors:
                            payload["errors"] = errors
                        await websocket.send_json(
                            {"id": sub_id, "type": "next", "payload": payload}
                        )
                except Exception as exc:  # noqa: BLE001 - surfaced in-band below
                    logger.warning(
                        "container_host.graphql_ws.pump_failed error=%s", exc
                    )
                finally:
                    try:
                        await websocket.send_json({"id": sub_id, "type": "complete"})
                    except Exception as exc:  # noqa: BLE001 - socket may already be gone
                        logger.warning("suppressed exception (rule 22): %s", exc)
                        pass

            try:
                while True:
                    message = await websocket.receive_json()
                    msg_type = message.get("type")
                    if msg_type == "connection_init":
                        await websocket.send_json({"type": "connection_ack"})
                    elif msg_type == "ping":
                        pong: dict[str, Any] = {"type": "pong"}
                        if message.get("id") is not None:
                            pong["id"] = message["id"]
                        await websocket.send_json(pong)
                    elif msg_type == "complete":
                        task = pumps.pop(str(message.get("id")), None)
                        if task is not None:
                            task.cancel()
                    elif msg_type == "subscribe":
                        sub_id = str(message.get("id") or "1")
                        payload = message.get("payload") or {}
                        context = EngineContext(
                            session_factory=session_factory,
                            api_definition=api_definition,
                            event_bus=event_bus,
                            mutation_publisher=event_bus.publish,
                        )
                        result_gen = await graphql_built_schema.schema.subscribe(
                            payload.get("query") or "",
                            variable_values=payload.get("variables") or {},
                            context_value=context,
                            operation_name=payload.get("operationName"),
                        )
                        pumps[sub_id] = asyncio.create_task(_pump(sub_id, result_gen))
            except WebSocketDisconnect:
                logger.debug("container_host.graphql_ws.disconnected")
            finally:
                for task in pumps.values():
                    task.cancel()

        # Manual annotations: `WebSocket` is imported inside create_host_app,
        # so FastAPI cannot resolve it from module globals under postponed
        # annotations (same trap as _run_workflow above).
        graphql_ws.__annotations__ = {"websocket": WebSocket, "return": type(None)}
        app.websocket("/graphql/ws", name="packet_graphql_ws")(graphql_ws)

    # 7. UI statics / yarn bundle
    ui_dir: Path | None = source.get("ui_dir")
    ui_bundle_dir: Path | None = None
    if source.get("ui_app") is not None:
        try:
            import tempfile

            ui_bundle_dir = Path(tempfile.mkdtemp(prefix="packet-ui-"))
            BundleBuilder().build_from_dict(source["ui_app"], ui_bundle_dir)
        except Exception as exc:  # noqa: BLE001
            boot_errors.append(f"ui_bundle: {exc}")
            ui_bundle_dir = None
    static_root = ui_bundle_dir or ui_dir
    if static_root is not None and Path(static_root).is_dir():
        app.mount("/ui", StaticFiles(directory=str(static_root), html=True), name="ui")

    # 8. health + root
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        FLAG_ENV_VARS,
    )

    # Route definition moved to app/modules per rule 07 — @app.get decorator removed
    async def health() -> dict[str, Any]:
        db_ok = False
        try:
            with engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            db_ok = True
        except Exception:  # noqa: BLE001
            db_ok = False
        try:
            from common_lib.modules.app_builder.entity_registry.dynamic_model_registry import (
                get_dynamic_model_registry,
            )

            registry = get_dynamic_model_registry()
            provisioned = {
                eid: len(registry.get_all_models(eid) or [])
                for eid in entity_definitions_by_id
                if eid
            }
        except Exception:  # noqa: BLE001
            provisioned = {}
        status = (
            "ok" if db_ok and not boot_errors else ("degraded" if db_ok else "error")
        )
        return {
            "status": status,
            "definition_dir": str(config.definition_dir),
            "definition_kind": source["kind"],
            "app": manifest.app.model_dump(mode="json") if manifest else None,
            "api_id": api_definition.id if api_definition else None,
            "database": {"reachable": db_ok, "dialect": str(engine.dialect.name)},
            "provisioned_entities": provisioned,
            "provisioned_entity_ids": provisioned_entities,
            "schema": {
                "schema_id": source["schema_bundle"].schema_id
                if source["schema_bundle"]
                else None,
                "targets": source["schema_bundle"].store_targets
                if source["schema_bundle"]
                else [],
                "result_tables": (schema_result or {}).get("tables_created", []),
            },
            "workflows": {
                "entrypoints": expansion.get("entrypoint_workflow_ids", []),
                "auto_exposed_routes": auto_workflows,
                "covered_by_api_routes": sorted(workflow_routes_covered),
            },
            "imports": import_report,
            "boot_errors": boot_errors,
            "flags": {key: _flag_on(key) for key in FLAG_ENV_VARS},
            "graphql": {
                "engine": graphql_engine_name,
                "enabled": bool(graphql_built_schema is not None),
                "manifest": manifest_graphql,
                "execute_path": "/graphql",
                "sdl_path": "/graphql/sdl",
                "ws_path": "/graphql/ws"
                if (
                    graphql_built_schema is not None
                    and getattr(graphql_built_schema, "include_subscriptions", False)
                )
                else None,
                "subscriptions_supported": bool(
                    graphql_built_schema is not None
                    and getattr(graphql_built_schema, "include_subscriptions", False)
                ),
            },
            "mcp_exposed": bool(manifest and manifest.mcp.expose),
        }

    def _flag_on(key: str) -> bool:
        from common_lib.modules.app_builder.entity_registry.feature_flags import (
            is_flag_enabled,
        )

        return is_flag_enabled(key)

    # Route definition moved to app/modules per rule 07 — @app.get decorator removed
    async def root() -> Any:
        index = (static_root / "index.html") if static_root else None
        if index is not None and Path(index).exists():
            return HTMLResponse(Path(index).read_text(encoding="utf-8"))
        return JSONResponse(
            {
                "host": "app_builder generic host",
                "app_id": manifest.app.id if manifest else None,
                "health": "/health",
                "ui": "/ui/" if static_root else None,
            }
        )

    app.state.graphql_built_schema = graphql_built_schema
    app.state.graphql_engine_name = graphql_engine_name
    app.state.graphql_event_bus = event_bus
    app.state.host_config = config
    app.state.host_engine = engine
    app.state.host_session_factory = session_factory
    app.state.host_source = source
    app.state.host_import_report = import_report
    app.state.host_boot_errors = boot_errors
    logger.info(
        "container_host.boot.completed kind=%s app=%s entities=%s auto_workflows=%s errors=%s",
        source["kind"],
        manifest.app.id if manifest else None,
        provisioned_entities,
        auto_workflows,
        boot_errors,
    )
    return app


def create_app_from_env() -> Any:
    """uvicorn --factory entrypoint: build the host from env config."""
    return create_host_app()
