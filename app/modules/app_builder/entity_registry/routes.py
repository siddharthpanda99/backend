"""
Entity Registry - FastAPI Routes

Mounted at /api/v1/entity-registry (ROUTER_DEFINITIONS entry; this router
carries NO own prefix — single-layer pattern, cf. etrm).

/ — CRUD for entity type definitions
/{id}/versions — Version history
/{id}/instances — Entity instances
/ingest — Ingest from YAML/JSON
/{id}/provision — Provision entity type (real pipeline)
/{id}/ui-metadata — Auto-generated UI form/list/detail metadata
/{id}/graphql/sdl|descriptor — GraphQL SDL + descriptor (Wave B)
/graphql + /{id}/graphql — Live GraphQL execution (Wave I, 3 engines)
/{id}/migrations/* — Per-app Alembic revisions (Wave A, flag-gated)
/{id}/orchestrate — Orchestration dispatch (flag-gated)
"""

import logging
from typing import Optional
from contextlib import contextmanager

from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Body,
    Path,
    Header,
    Request,
)
from pydantic import BaseModel
from sqlalchemy.orm import Session

from common_lib.modules.integration.ports.data_storage.data_storage_port import (
    get_data_storage_session,
)
from common_lib.modules.exceptions import NotFoundError, ConflictError

from common_lib.modules.app_builder.entity_registry.schemas import (
    APIResponse,
    EntityInstanceListResponse,
    EntityTypeCreate,
    EntityTypeListResponse,
    EntityTypeResponse,
    EntityTypeUpdate,
    EntityTypeVersionResponse,
    EntityInstanceListResponse,
    PipelineExecutionCreate,
    PipelineExecutionResponse,
    PipelineStatusResponse,
    IngestRequest,
    IngestResponse,
    ProvisionRequest,
    ProvisionResponse,
)
from common_lib.modules.app_builder.entity_registry.service import (
    EntityRegistryService,
    get_entity_registry_service,
)

logger = logging.getLogger(__name__)


# Database session dependency using integration port
def get_db_session() -> Session:
    """Get database session via integration port."""
    session_factory = get_data_storage_session()
    if session_factory is None:
        raise HTTPException(status_code=503, detail="Database session not available")
    return session_factory()


router = APIRouter(tags=["Entity Registry"])
service = EntityRegistryService()


# ─── Entity Type CRUD ──────────────────────────────────────────────


@router.get("/", response_model=EntityTypeListResponse)
async def list_entity_types(
    category: Optional[str] = Query(None, description="Filter by category"),
    status: Optional[str] = Query(
        None, description="Filter by status (active/deprecated/archived)"
    ),
    search: Optional[str] = Query(None, description="Search in name/description"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=200, description="Page size"),
    db: Session = Depends(get_db_session),
):
    """List all entity types with optional filtering."""
    result = service.list_entity_types(
        db,
        category=category,
        status=status,
        search=search,
        page=page,
        page_size=page_size,
    )
    # Service returns the response model directly (items already validated).
    if isinstance(result, EntityTypeListResponse):
        return result
    items, total = result
    return EntityTypeListResponse(
        items=[EntityTypeResponse.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/{entity_type_id}", response_model=EntityTypeResponse)
async def get_entity_type(
    entity_type_id: str,
    db: Session = Depends(get_db_session),
):
    """Get a single entity type by ID."""
    entity_type = service.get_entity_type(db, entity_type_id)
    if not entity_type:
        raise HTTPException(
            status_code=404, detail=f"Entity type '{entity_type_id}' not found"
        )
    return entity_type


@router.post("/", response_model=EntityTypeResponse, status_code=201)
async def create_entity_type(
    data: EntityTypeCreate,
    db: Session = Depends(get_db_session),
):
    """Create a new entity type definition."""
    try:
        definition = (
            data.definition.model_dump()
            if hasattr(data.definition, "model_dump")
            else data.definition
        )
        entity_type = service.create_entity_type(db, definition)
        return entity_type
    except ConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.put("/{entity_type_id}", response_model=EntityTypeResponse)
async def update_entity_type(
    entity_type_id: str,
    data: EntityTypeUpdate,
    db: Session = Depends(get_db_session),
):
    """Update an existing entity type definition."""
    try:
        updates = data.model_dump(exclude_unset=True)
        entity_type = service.update_entity_type(db, entity_type_id, updates)
        if not entity_type:
            raise HTTPException(
                status_code=404, detail=f"Entity type '{entity_type_id}' not found"
            )
        return entity_type
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ConflictError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.delete("/{entity_type_id}", response_model=APIResponse)
async def delete_entity_type(
    entity_type_id: str,
    db: Session = Depends(get_db_session),
):
    """Archive an entity type (soft delete)."""
    success = service.delete_entity_type(db, entity_type_id)
    if not success:
        raise HTTPException(
            status_code=404, detail=f"Entity type '{entity_type_id}' not found"
        )
    return APIResponse(success=True, message=f"Entity type '{entity_type_id}' archived")


# ─── Version History ───────────────────────────────────────────────


@router.get("/{entity_type_id}/versions", response_model=list)
async def get_entity_type_versions(
    entity_type_id: str,
    db: Session = Depends(get_db_session),
):
    """Get version history for an entity type."""
    from common_lib.modules.app_builder.entity_registry.schemas import (
        EntityTypeVersionResponse,
    )

    versions = service.get_entity_type_versions(db, entity_type_id)
    return [EntityTypeVersionResponse.model_validate(v) for v in versions]


@router.post(
    "/{entity_type_id}/versions/{version_id}/restore",
    response_model="EntityTypeResponse",
)
async def restore_entity_type_version(
    entity_type_id: str,
    version_id: str,
    db: Session = Depends(get_db_session),
):
    """Restore an entity type to a previous version."""
    try:
        entity_type = service.restore_entity_type_version(
            db, entity_type_id, version_id
        )
        return entity_type
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ─── Entity Instances ──────────────────────────────────────────────


@router.get("/{entity_type_id}/instances", response_model=EntityInstanceListResponse)
async def list_entity_instances(
    entity_type_id: str = Path(..., description="Entity type ID"),
    table_name: Optional[str] = Query(None, description="Filter by table name"),
    search: Optional[str] = Query(None, description="Search in instance data"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=200, description="Page size"),
    db: Session = Depends(get_db_session),
):
    """List entity instances with optional filtering."""
    items, total = service.list_entity_instances(
        db,
        entity_type_id=entity_type_id,
        table_name=table_name,
        search=search,
        page=page,
        page_size=page_size,
    )
    return EntityInstanceListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


# ─── Pipeline Executions ────────────────────────────────────────────


@router.post("/pipelines", response_model=PipelineExecutionResponse, status_code=201)
async def create_pipeline_execution(
    data: PipelineExecutionCreate,
    db: Session = Depends(get_db_session),
):
    """Create a new pipeline execution record."""
    execution = service.create_pipeline_execution(
        db,
        data.schema_definition,
        entity_type_id=data.entity_type_id,
        target_db_config=data.target_db_config,
    )
    return execution


@router.get("/pipelines/{execution_id}", response_model=PipelineExecutionResponse)
async def get_pipeline_execution(
    execution_id: str,
    db: Session = Depends(get_db_session),
):
    """Get pipeline execution by ID."""
    execution = service.get_pipeline_execution(db, execution_id)
    if not execution:
        raise HTTPException(
            status_code=404, detail=f"Pipeline execution '{execution_id}' not found"
        )
    return execution


@router.get("/pipelines", response_model=list)
async def list_pipeline_executions(
    entity_type_id: Optional[str] = Query(None, description="Filter by entity type"),
    status: Optional[str] = Query(None, description="Filter by status"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=200, description="Page size"),
    db: Session = Depends(get_db_session),
):
    """List pipeline executions with optional filtering."""
    executions = service.list_pipeline_executions(
        db,
        entity_type_id=entity_type_id,
        status=status,
        page=page,
        page_size=page_size,
    )
    return executions


@router.patch("/pipelines/{execution_id}", response_model=PipelineExecutionResponse)
async def update_pipeline_execution(
    execution_id: str,
    status: Optional[str] = Body(None, description="Status"),
    current_step: Optional[str] = Body(None, description="Current step"),
    checkpoint: Optional[dict] = Body(None, description="Checkpoint data"),
    error: Optional[str] = Body(None, description="Error message"),
    db: Session = Depends(get_db_session),
):
    """Update pipeline execution status."""
    execution = service.update_pipeline_execution(
        db,
        execution_id,
        status=status,
        current_step=current_step,
        checkpoint=checkpoint,
        error=error,
    )
    if not execution:
        raise HTTPException(
            status_code=404, detail=f"Pipeline execution '{execution_id}' not found"
        )
    return execution


@router.get("/pipelines", response_model=list)
async def list_pipelines(
    entity_type_id: Optional[str] = Query(None, description="Filter by entity type"),
    status: Optional[str] = Query(None, description="Filter by status"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=200, description="Page size"),
    db: Session = Depends(get_db_session),
):
    """List pipeline executions."""
    executions = service.list_pipeline_executions(
        db,
        entity_type_id=entity_type_id,
        status=status,
        page=page,
        page_size=page_size,
    )
    return executions


# ─── Ingest / Provision ────────────────────────────────────────────


@router.post("/ingest", response_model=IngestResponse)
async def ingest_entity_type(
    request: IngestRequest,
    db: Session = Depends(get_db_session),
):
    """Ingest entity type definition from YAML/JSON content."""
    from common_lib.modules.app_builder.entity_registry.service import (
        ingest_entity_type,
    )

    result = ingest_entity_type(db, request.content, request.format, request.overwrite)
    return result


@router.post("/{entity_type_id}/provision", response_model=ProvisionResponse)
async def provision_entity_type(
    entity_type_id: str,
    request: ProvisionRequest,
    http_request: Request,
    db: Session = Depends(get_db_session),
):
    """Provision an entity type (run full pipeline)."""
    from common_lib.modules.app_builder.entity_registry.service import (
        provision_entity_type,
    )

    result = provision_entity_type(
        db,
        entity_type_id,
        environment=request.environment,
        dry_run=request.dry_run,
        skip_migrations=request.skip_migrations,
        skip_seeding=request.skip_seeding,
        skip_testing=request.skip_testing,
    )
    # Wave J item 1: mount auto-CRUD routes for the newly provisioned type
    # onto the live app (flag-gated inside live_mount; idempotent).
    _success = (
        result.get("success")
        if isinstance(result, dict)
        else getattr(result, "success", None)
    )
    if _success:
        try:
            from app.modules.app_builder.entity_registry.live_mount import (
                mount_entity_type,
            )

            mount_entity_type(http_request.app, entity_type_id, session=db)
        except Exception as exc:  # noqa: BLE001 - provision already succeeded
            logger.warning(
                "entity_registry.live_mount.failed entity_type_id=%s error=%s",
                entity_type_id,
                exc,
            )
    return result


@router.get("/{entity_type_id}/status", response_model=PipelineStatusResponse)
async def get_provision_status(
    entity_type_id: str,
    db: Session = Depends(get_db_session),
):
    """Get provisioning status for an entity type."""
    # Get latest pipeline execution for this entity type
    executions = service.list_pipeline_executions(
        db, entity_type_id=entity_type_id, page=1, page_size=1
    )
    if not executions:
        raise HTTPException(
            status_code=404,
            detail=f"No provisioning found for entity type '{entity_type_id}'",
        )

    latest = executions[0]
    return PipelineStatusResponse(
        id=latest.id,
        status=latest.status,
        current_step=latest.current_step,
        checkpoints=latest.checkpoints,
        error=latest.error,
        progress_percent=100
        if latest.status == "completed"
        else 50
        if latest.status == "running"
        else 0,
    )


# ─── Search / Discovery ────────────────────────────────────────────


@router.get("/search", response_model=EntityTypeListResponse)
async def search_entity_types(
    q: str = Query(..., description="Search query"),
    category: Optional[str] = Query(None, description="Filter by category"),
    status: Optional[str] = Query(None, description="Filter by status"),
    page: int = Query(1, ge=1, description="Page number"),
    page_size: int = Query(20, ge=1, le=200, description="Page size"),
    db: Session = Depends(get_db_session),
):
    """Search entity types by query."""
    result = service.list_entity_types(
        db, category=category, status=status, search=q, page=page, page_size=page_size
    )
    if isinstance(result, EntityTypeListResponse):
        return result
    items, total = result
    return EntityTypeListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/categories", response_model=list[str])
async def list_categories(
    db: Session = Depends(get_db_session),
):
    """List all unique categories."""
    from sqlalchemy import select, distinct
    from common_lib.modules.app_builder.entity_registry.models import (
        EntityTypeDefinitionRecord,
    )

    categories = (
        db.execute(
            select(distinct(EntityTypeDefinitionRecord.category)).where(
                EntityTypeDefinitionRecord.status == "active"
            )
        )
        .scalars()
        .all()
    )
    return sorted([c for c in categories if c])


@router.get("/stats", response_model=dict)
async def get_registry_stats(
    db: Session = Depends(get_db_session),
):
    """Get registry statistics."""
    from sqlalchemy import select, func
    from common_lib.modules.app_builder.entity_registry.models import (
        EntityTypeDefinitionRecord,
        EntityInstanceRecord,
        PipelineExecutionRecord,
    )

    total_types = (
        db.execute(select(func.count(EntityTypeDefinitionRecord.id))).scalar() or 0
    )
    active_types = (
        db.execute(
            select(func.count(EntityTypeDefinitionRecord.id)).where(
                EntityTypeDefinitionRecord.status == "active"
            )
        ).scalar()
        or 0
    )
    total_instances = (
        db.execute(select(func.count(EntityInstanceRecord.id))).scalar() or 0
    )
    total_pipelines = (
        db.execute(select(func.count(PipelineExecutionRecord.id))).scalar() or 0
    )
    running_pipelines = (
        db.execute(
            select(func.count(PipelineExecutionRecord.id)).where(
                PipelineExecutionRecord.status == "running"
            )
        ).scalar()
        or 0
    )

    # Category breakdown
    categories = db.execute(
        select(
            EntityTypeDefinitionRecord.category,
            func.count(EntityTypeDefinitionRecord.id),
        )
        .where(EntityTypeDefinitionRecord.status == "active")
        .group_by(EntityTypeDefinitionRecord.category)
    ).all()
    category_counts = {cat: count for cat, count in categories}

    return {
        "entity_types": {
            "total": total_types,
            "active": active_types,
            "by_category": category_counts,
        },
        "instances": {
            "total": total_instances,
        },
        "pipelines": {
            "total": total_pipelines,
            "running": running_pipelines,
        },
    }


# ─── Runtime surface: UI metadata / GraphQL / migrations / orchestrate ──
# Thin transport: parse, flag-gate, delegate to common_lib services.


def _require_flag(enabled: bool, env_name: str) -> None:
    if not enabled:
        raise HTTPException(
            status_code=403,
            detail=f"Feature disabled: set {env_name}=true to enable this runtime surface",
        )


@router.get("/{entity_type_id}/ui-metadata")
async def get_ui_metadata(
    entity_type_id: str,
    db: Session = Depends(get_db_session),
):
    """Auto-generated form/list/detail UI metadata for a defined entity."""
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_auto_crud_enabled,
    )
    from common_lib.modules.app_builder.entity_registry.ui_registrar import (
        get_ui_registrar,
    )

    _require_flag(is_auto_crud_enabled(), "APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED")
    entity_type = service.get_entity_type(db, entity_type_id)
    if not entity_type:
        raise HTTPException(
            status_code=404, detail=f"Entity type '{entity_type_id}' not found"
        )
    registrar = get_ui_registrar()
    metadata = registrar.get_ui_metadata(entity_type_id)
    if metadata.get("form") is None:
        # Generate on demand from the stored definition (provision normally does this).
        definition = dict(entity_type.definition_json or {})
        ui_config = definition.get("ui_config") or {}
        registrar.register_forms(entity_type_id, definition, ui_config)
        registrar.register_list_view(entity_type_id, definition, ui_config)
        registrar.register_detail_view(entity_type_id, definition, ui_config)
        metadata = registrar.get_ui_metadata(entity_type_id)
    return metadata


@router.get("/{entity_type_id}/graphql/sdl")
async def get_graphql_sdl(
    entity_type_id: str,
    db: Session = Depends(get_db_session),
):
    """GraphQL SDL text for a defined entity (Wave B; runtime mount deferred)."""
    from fastapi.responses import PlainTextResponse

    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_graphql_enabled,
    )
    from common_lib.modules.app_builder.entity_registry.graphql_sdl import build_sdl

    _require_flag(is_graphql_enabled(), "APP_BUILDER_RUNTIME_GRAPHQL_ENABLED")
    entity_type = service.get_entity_type(db, entity_type_id)
    if not entity_type:
        raise HTTPException(
            status_code=404, detail=f"Entity type '{entity_type_id}' not found"
        )
    return PlainTextResponse(build_sdl(dict(entity_type.definition_json or {})))


@router.get("/{entity_type_id}/graphql/descriptor")
async def get_graphql_descriptor(
    entity_type_id: str,
    db: Session = Depends(get_db_session),
):
    """Machine-readable GraphQL descriptor (operations -> runtime verbs)."""
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_graphql_enabled,
    )
    from common_lib.modules.app_builder.entity_registry.graphql_sdl import (
        build_graphql_descriptor,
    )

    _require_flag(is_graphql_enabled(), "APP_BUILDER_RUNTIME_GRAPHQL_ENABLED")
    entity_type = service.get_entity_type(db, entity_type_id)
    if not entity_type:
        raise HTTPException(
            status_code=404, detail=f"Entity type '{entity_type_id}' not found"
        )
    return build_graphql_descriptor(dict(entity_type.definition_json or {}))


# ─── Live GraphQL execution (Wave I: strawberry | ariadne | graphene) ──
# Thin transport: flag-gate, resolve engine (query param > env
# APP_BUILDER_GRAPHQL_ENGINE > manifest > strawberry), delegate to the
# common_lib GraphQLExecutionService (same EntityRuntimeService store as
# REST). GraphQL field/validation errors return HTTP 200 with
# {data, errors}; engine-config errors are typed HTTP errors.


class _GraphQLExecuteRequest(BaseModel):
    query: str
    variables: Optional[dict] = None
    operationName: Optional[str] = None
    entity_type_id: Optional[str] = None


def _graphql_roles(x_roles: Optional[str]) -> Optional[list[str]]:
    if not x_roles:
        return None
    roles = [part.strip() for part in x_roles.split(",") if part.strip()]
    return roles or None


def _execute_graphql(
    definitions: dict,
    request: _GraphQLExecuteRequest,
    engine: Optional[str],
    db: Session,
    x_roles: Optional[str],
) -> dict:
    from common_lib.modules.app_builder.entity_registry.errors import (
        EntityValidationError,
    )
    from common_lib.modules.app_builder.entity_registry.graphql_engines import (
        GraphQLExecutionService,
    )
    from common_lib.modules.app_builder.entity_registry.graphql_engines.errors import (
        EngineUnavailableError,
        UnknownGraphQLEngineError,
    )

    try:
        return GraphQLExecutionService().execute_for_definitions(
            definitions,
            request.query,
            variables=request.variables,
            context={"db": db, "roles": _graphql_roles(x_roles)},
            engine=engine,
            operation_name=request.operationName,
        )
    except UnknownGraphQLEngineError as exc:
        raise HTTPException(
            status_code=422,
            detail=f"{exc.message} Valid engines: {', '.join(exc.valid_engines)}",
        ) from exc
    except EngineUnavailableError as exc:
        raise HTTPException(status_code=503, detail=exc.message) from exc
    except EntityValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc


@router.post("/graphql")
async def execute_graphql_aggregate(
    request: _GraphQLExecuteRequest,
    engine: Optional[str] = Query(
        None, description="GraphQL engine: strawberry | ariadne | graphene"
    ),
    x_roles: Optional[str] = Header(None, alias="X-Roles"),
    db: Session = Depends(get_db_session),
):
    """Execute a GraphQL document against ALL active entity definitions.

    This is the platform default execution path
    (``POST /api/v1/entity-registry/graphql``; frontend
    ``DEFAULT_GRAPHQL_ENDPOINT``). Set ``entity_type_id`` in the body to
    scope execution to one entity type.
    """
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_graphql_enabled,
    )
    from common_lib.modules.app_builder.entity_registry.models import (
        EntityTypeDefinitionRecord,
    )

    _require_flag(is_graphql_enabled(), "APP_BUILDER_RUNTIME_GRAPHQL_ENABLED")
    from sqlalchemy import select

    records = db.execute(select(EntityTypeDefinitionRecord)).scalars().all()
    definitions = {
        str(record.id): dict(record.definition_json or {})
        for record in records
        if getattr(record, "status", "active") != "archived"
    }
    if request.entity_type_id:
        scoped = definitions.get(request.entity_type_id)
        if scoped is None:
            raise HTTPException(
                status_code=404,
                detail=f"Entity type '{request.entity_type_id}' not found",
            )
        definitions = {request.entity_type_id: scoped}
    if not definitions:
        raise HTTPException(
            status_code=422,
            detail="No active entity definitions to execute GraphQL against",
        )
    return _execute_graphql(definitions, request, engine, db, x_roles)


@router.post("/{entity_type_id}/graphql")
async def execute_graphql_for_entity(
    entity_type_id: str,
    request: _GraphQLExecuteRequest,
    engine: Optional[str] = Query(
        None, description="GraphQL engine: strawberry | ariadne | graphene"
    ),
    x_roles: Optional[str] = Header(None, alias="X-Roles"),
    db: Session = Depends(get_db_session),
):
    """Execute a GraphQL document against one entity type's schema."""
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_graphql_enabled,
    )

    _require_flag(is_graphql_enabled(), "APP_BUILDER_RUNTIME_GRAPHQL_ENABLED")
    entity_type = service.get_entity_type(db, entity_type_id)
    if not entity_type:
        raise HTTPException(
            status_code=404, detail=f"Entity type '{entity_type_id}' not found"
        )
    definitions = {entity_type_id: dict(entity_type.definition_json or {})}
    return _execute_graphql(definitions, request, engine, db, x_roles)


class _MigrationGenerateRequest(BaseModel):
    message: Optional[str] = None


class _MigrationApplyRequest(BaseModel):
    target: str = "head"
    database_url: Optional[str] = None


class _MigrationDowngradeRequest(BaseModel):
    target: str
    database_url: Optional[str] = None


class _OrchestrateRequest(BaseModel):
    goal: str
    verb: str = "create"
    table_name: Optional[str] = None
    payload: Optional[dict] = None
    record_id: Optional[str] = None
    context: Optional[dict] = None


@router.post("/{entity_type_id}/migrations/generate")
async def generate_app_migration(
    entity_type_id: str,
    request: _MigrationGenerateRequest,
    db: Session = Depends(get_db_session),
):
    """Generate the next per-app Alembic revision from the current definition."""
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_migrations_enabled,
    )
    from common_lib.modules.app_builder.entity_registry.migrations import (
        get_app_migration_service,
    )

    _require_flag(is_migrations_enabled(), "APP_BUILDER_RUNTIME_MIGRATIONS_ENABLED")
    entity_type = service.get_entity_type(db, entity_type_id)
    if not entity_type:
        raise HTTPException(
            status_code=404, detail=f"Entity type '{entity_type_id}' not found"
        )
    result = get_app_migration_service().generate_revision(
        entity_type_id, dict(entity_type.definition_json or {}), message=request.message
    )
    return {
        "revision": result["revision"],
        "down_revision": result["down_revision"],
        "path": result["path"],
        "operations": result["operations"],
        "message": result["message"],
    }


@router.post("/{entity_type_id}/migrations/apply")
async def apply_app_migration(
    entity_type_id: str,
    request: _MigrationApplyRequest,
    db: Session = Depends(get_db_session),
):
    """Apply per-app revisions up to target (default head) on the target engine."""
    from common_lib.modules.app_builder.entity_registry.errors import (
        MigrationGenerationError,
    )
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_migrations_enabled,
    )
    from common_lib.modules.app_builder.entity_registry.migrations import (
        get_app_migration_service,
    )

    _require_flag(is_migrations_enabled(), "APP_BUILDER_RUNTIME_MIGRATIONS_ENABLED")
    try:
        return get_app_migration_service().apply(
            entity_type_id,
            url=request.database_url,
            engine=db.get_bind() if request.database_url is None else None,
            target=request.target,
            db_session=db,
        )
    except MigrationGenerationError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc


@router.post("/{entity_type_id}/migrations/downgrade")
async def downgrade_app_migration(
    entity_type_id: str,
    request: _MigrationDowngradeRequest,
    db: Session = Depends(get_db_session),
):
    """Downgrade per-app revisions to target revision."""
    from common_lib.modules.app_builder.entity_registry.errors import (
        MigrationGenerationError,
    )
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_migrations_enabled,
    )
    from common_lib.modules.app_builder.entity_registry.migrations import (
        get_app_migration_service,
    )

    _require_flag(is_migrations_enabled(), "APP_BUILDER_RUNTIME_MIGRATIONS_ENABLED")
    try:
        return get_app_migration_service().downgrade(
            entity_type_id,
            request.target,
            url=request.database_url,
            engine=db.get_bind() if request.database_url is None else None,
        )
    except MigrationGenerationError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc


@router.get("/{entity_type_id}/migrations/history")
async def get_app_migration_history(
    entity_type_id: str,
    db: Session = Depends(get_db_session),
):
    """List per-app revision history + currently applied revision."""
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_migrations_enabled,
    )
    from common_lib.modules.app_builder.entity_registry.migrations import (
        get_app_migration_service,
    )

    _require_flag(is_migrations_enabled(), "APP_BUILDER_RUNTIME_MIGRATIONS_ENABLED")
    return get_app_migration_service().history(entity_type_id, engine=db.get_bind())


@router.post("/{entity_type_id}/orchestrate")
async def orchestrate_entity_operation(
    entity_type_id: str,
    request: _OrchestrateRequest,
    db: Session = Depends(get_db_session),
):
    """Run one operation through the app's dispatch policy (direct/orchestrated)."""
    from common_lib.modules.app_builder.entity_registry.errors import (
        EntityNotFoundError,
        EntityPermissionError,
        EntityValidationError,
        OrchestrationError,
    )
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_orchestration_enabled,
    )
    from common_lib.modules.app_builder.entity_registry.runtime import (
        EntityRuntimeService,
    )

    _require_flag(
        is_orchestration_enabled(), "APP_BUILDER_RUNTIME_ORCHESTRATION_ENABLED"
    )
    try:
        return EntityRuntimeService().orchestrate(
            db,
            entity_type_id,
            request.goal,
            table_name=request.table_name,
            verb=request.verb,
            payload=request.payload,
            record_id=request.record_id,
            context=request.context,
        )
    except EntityNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from exc
    except EntityPermissionError as exc:
        raise HTTPException(status_code=403, detail=exc.message) from exc
    except EntityValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from exc
    except OrchestrationError as exc:
        raise HTTPException(status_code=409, detail=exc.message) from exc
