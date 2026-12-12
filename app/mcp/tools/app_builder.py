"""MCP tools for app_builder-defined apps (Wave C).

Static tools are always registered: ``list_apps``, ``get_app_schema``,
``provision_app``, ``orchestrate_app_task``.
Dynamic per-entity tools (``appbuilder_<app_slug>_<entity>_<verb>``:
list/get/create/update/delete, plus submit/run_workflow where bindings
exist) are registered by :func:`refresh_dynamic_app_tools`, gated by
``APP_BUILDER_RUNTIME_MCP_DYNAMIC_ENABLED`` and callable on provision.

Every handler delegates to the SAME common_lib runtime service the REST
auto-CRUD and GraphQL descriptor executor use — one logic path, three
transports (Backend may import common_lib services directly as transport).
"""

from __future__ import annotations

import logging
from typing import Any, Callable

from app.mcp.fastmcp_compat import FastMCP

logger = logging.getLogger("mcp.tools.app_builder")

SessionFactory = Callable[[], Any]


def _default_session_factory() -> Any:
    from common_lib.modules.data_storage.database.connection import (
        get_session as _get_session,
    )

    return _get_session()


def _register(
    mcp: FastMCP, name: str, handler: Callable, registry: dict[str, Any] | None
) -> None:
    """Register ``handler`` under ``name`` on FastMCP (name-aware, compat-safe)."""
    handler.__name__ = name
    try:
        mcp.tool(name=name)(handler)
    except TypeError:
        mcp.tool()(handler)
    if registry is not None:
        registry[name] = handler


def _with_session(session_factory: SessionFactory, fn: Callable[[Any], Any]) -> Any:
    session = session_factory()
    # get_session may be a generator (FastAPI dep) or a plain Session.
    if hasattr(session, "__next__"):
        session = next(session)
    try:
        return fn(session)
    finally:
        try:
            session.close()
        except Exception:
            pass


def register_app_builder_tools(
    mcp: FastMCP,
    *,
    session_factory: SessionFactory | None = None,
    registry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Register static app_builder MCP tools. Returns captured handler registry."""
    factory = session_factory or _default_session_factory
    captured: dict[str, Any] = registry if registry is not None else {}

    async def list_apps() -> list[dict[str, Any]]:
        """List entity types (apps) defined through app_builder."""
        try:
            from common_lib.modules.app_builder.entity_registry.service import (
                EntityRegistryService,
            )

            def _run(db):
                result = EntityRegistryService().list_entity_types(
                    db, page=1, page_size=200
                )
                return [
                    {
                        "id": i.id,
                        "name": i.name,
                        "category": i.category,
                        "status": i.status,
                        "version": i.version,
                    }
                    for i in result.items
                ]

            return _with_session(factory, _run)
        except Exception as exc:
            logger.error("appbuilder list_apps failed: %s", exc)
            return [{"error": str(exc)}]

    async def get_app_schema(entity_type_id: str) -> dict[str, Any]:
        """Get the full entity definition (schema/api/ui/hooks/permissions) for an app."""
        try:
            from common_lib.modules.app_builder.entity_registry.runtime import (
                load_definition,
            )

            return _with_session(
                factory, lambda db: load_definition(db, entity_type_id)
            )
        except Exception as exc:
            logger.error("appbuilder get_app_schema failed: %s", exc)
            return {"error": str(exc)}

    async def provision_app(
        entity_type_id: str, environment: str = "dev", dry_run: bool = False
    ) -> dict[str, Any]:
        """Provision an app (create tables, register models/routes/UI metadata). Flag-gated."""
        try:
            from common_lib.modules.app_builder.entity_registry.feature_flags import (
                is_auto_crud_enabled,
            )

            if not is_auto_crud_enabled():
                return {
                    "success": False,
                    "error": "APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED is OFF",
                }
            from common_lib.modules.app_builder.entity_registry.provisioner import (
                EntityProvisioner,
            )

            return _with_session(
                factory,
                lambda db: EntityProvisioner().provision_sync(
                    entity_type_id, environment=environment, dry_run=dry_run, db=db
                ),
            )
        except Exception as exc:
            logger.error("appbuilder provision_app failed: %s", exc)
            return {"success": False, "error": str(exc)}

    async def orchestrate_app_task(
        entity_type_id: str,
        goal: str,
        verb: str = "create",
        table_name: str | None = None,
        payload: dict[str, Any] | None = None,
        record_id: str | None = None,
    ) -> dict[str, Any]:
        """Run one operation on an app through its dispatch policy (direct or orchestrated)."""
        try:
            from common_lib.modules.app_builder.entity_registry.feature_flags import (
                is_orchestration_enabled,
            )
            from common_lib.modules.app_builder.entity_registry.runtime import (
                EntityRuntimeService,
            )

            if not is_orchestration_enabled() and verb in (
                "create",
                "update",
                "delete",
            ):
                # Direct CRUD still allowed when the master switch is off and
                # the app itself is not orchestrated; runtime.orchestrate
                # raises a typed error only when orchestration is required.
                pass
            return _with_session(
                factory,
                lambda db: EntityRuntimeService().orchestrate(
                    db,
                    entity_type_id,
                    goal,
                    table_name=table_name,
                    verb=verb,
                    payload=payload,
                    record_id=record_id,
                ),
            )
        except Exception as exc:
            logger.error("appbuilder orchestrate_app_task failed: %s", exc)
            return {"error": str(exc)}

    _register(mcp, "appbuilder_list_apps", list_apps, captured)
    _register(mcp, "appbuilder_get_app_schema", get_app_schema, captured)
    _register(mcp, "appbuilder_provision_app", provision_app, captured)
    _register(mcp, "appbuilder_orchestrate_app_task", orchestrate_app_task, captured)
    logger.info("mcp.tools.app_builder registered static tools=%s", sorted(captured))
    return captured


def refresh_dynamic_app_tools(
    mcp: FastMCP,
    *,
    session_factory: SessionFactory | None = None,
    registry: dict[str, Any] | None = None,
    db: Any = None,
) -> list[str]:
    """(Re)register per-entity MCP tools for every provisioned app.

    Gated by ``APP_BUILDER_RUNTIME_MCP_DYNAMIC_ENABLED``. Call at MCP server
    startup and after each successful ``provision_app``. Handlers delegate to
    ``EntityRuntimeService`` (shared with REST/GraphQL).
    """
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_mcp_dynamic_enabled,
    )

    if not is_mcp_dynamic_enabled():
        logger.info(
            "mcp.tools.app_builder dynamic tools disabled by flag — skipping refresh"
        )
        return []

    factory = session_factory or _default_session_factory
    captured: dict[str, Any] = registry if registry is not None else {}
    registered: list[str] = []

    def _collect_definitions(session: Any) -> list[dict[str, Any]]:
        from common_lib.modules.app_builder.entity_registry.service import (
            EntityRegistryService,
        )

        svc = EntityRegistryService()
        result = svc.list_entity_types(session, page=1, page_size=200)
        definitions = []
        for item in result.items:
            record = svc.get_entity_type(session, item.id)
            if record is not None:
                definitions.append(dict(record.definition_json or {}))
        return definitions

    try:
        definitions = (
            _with_session(factory, _collect_definitions)
            if db is None
            else _collect_definitions(db)
        )
    except Exception as exc:
        logger.error("mcp.tools.app_builder dynamic refresh collect failed: %s", exc)
        return []

    from common_lib.modules.app_builder.entity_registry.dynamic_model_registry import (
        get_dynamic_model_registry,
    )
    from common_lib.modules.app_builder.entity_registry.orchestration import tool_name
    from common_lib.modules.app_builder.entity_registry.runtime import (
        EntityRuntimeService,
        tables_by_name,
    )

    model_registry = get_dynamic_model_registry()

    for definition in definitions:
        entity_type_id = str(definition.get("id") or "")
        if not entity_type_id:
            continue
        provisioned_tables = model_registry.get_all_models(entity_type_id) or []
        if not provisioned_tables:
            continue  # defined but not provisioned — no live tools yet

        for table_name in tables_by_name(definition):
            if table_name not in provisioned_tables:
                continue
            for verb in ("list", "get", "create", "update", "delete"):
                name = tool_name(entity_type_id, table_name, verb)

                def _make_handler(
                    verb=verb, table_name=table_name, entity_type_id=entity_type_id
                ):  # noqa: B008
                    async def _handler(
                        data: dict[str, Any] | None = None,
                        record_id: str | None = None,
                        id: str | None = None,
                        page: int = 1,
                        page_size: int | None = None,
                        search: str | None = None,
                    ) -> dict[str, Any]:
                        """Auto-generated app_builder runtime tool (see app definition)."""
                        rid = record_id or id

                        def _run(db):
                            svc = EntityRuntimeService()
                            if verb == "list":
                                return svc.list_records(
                                    db,
                                    entity_type_id,
                                    table_name,
                                    page=page,
                                    page_size=page_size,
                                    search=search,
                                )
                            if verb == "get":
                                return svc.get_record(
                                    db, entity_type_id, table_name, str(rid)
                                )
                            if verb == "create":
                                return svc.create_record(
                                    db, entity_type_id, table_name, dict(data or {})
                                )
                            if verb == "update":
                                return svc.update_record(
                                    db,
                                    entity_type_id,
                                    table_name,
                                    str(rid),
                                    dict(data or {}),
                                )
                            return svc.delete_record(
                                db, entity_type_id, table_name, str(rid)
                            )

                        try:
                            return _with_session(factory, _run)
                        except Exception as exc:
                            logger.error("appbuilder %s failed: %s", verb, exc)
                            return {"error": str(exc)}

                    return _handler

                _register(mcp, name, _make_handler(), captured)
                registered.append(name)

        orchestration = definition.get("orchestration") or {}
        if orchestration.get("pipeline"):
            name = tool_name(entity_type_id, "", "run_workflow").replace("__", "_")

            async def _run_workflow(
                goal: str,
                payload: dict[str, Any] | None = None,
                entity_type_id=entity_type_id,
            ) -> dict[str, Any]:
                """Run the app's configured orchestration pipeline for a goal."""
                try:
                    return _with_session(
                        factory,
                        lambda db: EntityRuntimeService().orchestrate(
                            db, entity_type_id, goal, verb="create", payload=payload
                        ),
                    )
                except Exception as exc:
                    logger.error("appbuilder run_workflow failed: %s", exc)
                    return {"error": str(exc)}

            _register(mcp, name, _run_workflow, captured)
            registered.append(name)

    # Form submit tools (where forms exist).
    try:
        from common_lib.modules.app_builder.forms.service import FormService

        def _collect_forms(session: Any) -> list[Any]:
            items, _total = FormService().list_forms(session, limit=200)
            return items

        forms = (
            _with_session(factory, _collect_forms) if db is None else _collect_forms(db)
        )
        for form in forms or []:
            slug = str(getattr(form, "id", "form")).replace("-", "_")
            name = f"appbuilder_forms_{slug}_submit_form"

            def _make_submit(form_id=str(getattr(form, "id", ""))):  # noqa: B008
                async def _submit(data: dict[str, Any] | None = None) -> dict[str, Any]:
                    """Submit a payload to a saved app_builder form (validate + dispatch)."""
                    try:
                        return _with_session(
                            factory,
                            lambda db: FormService().submit_form(
                                db, form_id, dict(data or {})
                            ),
                        )
                    except Exception as exc:
                        logger.error("appbuilder submit_form failed: %s", exc)
                        return {"error": str(exc)}

                return _submit

            _register(mcp, name, _make_submit(), captured)
            registered.append(name)
    except Exception as exc:
        logger.warning("mcp.tools.app_builder form tool collection failed: %s", exc)

    # API-defined routes as MCP tools (Wave D): same refresh path, tool
    # names/specs from common_lib api_tool_specs, dispatch via the shared
    # ApiBuilderService.execute_route_by_id (one logic path). Gated by
    # APP_BUILDER_API_BUILDER_ENABLED in addition to the MCP dynamic flag.
    try:
        from common_lib.modules.app_builder.entity_registry.feature_flags import (
            is_api_builder_enabled,
        )

        if is_api_builder_enabled():
            from common_lib.modules.app_builder.api_builder.compiler import (
                api_tool_specs,
            )
            from common_lib.modules.app_builder.api_builder.schemas import (
                validate_api_definition,
            )
            from common_lib.modules.app_builder.api_builder.service import (
                ApiBuilderService,
            )

            def _collect_api_definitions(session: Any) -> list[dict[str, Any]]:
                from sqlalchemy import select

                from common_lib.modules.app_builder.api_builder.models import (
                    ApiDefinitionRecord,
                )

                rows = session.execute(select(ApiDefinitionRecord)).scalars().all()
                return [dict(r.definition_json or {}) for r in rows]

            raw_definitions = (
                _with_session(factory, _collect_api_definitions)
                if db is None
                else _collect_api_definitions(db)
            )
            for raw in raw_definitions or []:
                try:
                    definition = validate_api_definition(raw)
                except Exception as exc:  # noqa: BLE001 - a bad record must not break refresh
                    logger.warning(
                        "mcp.tools.app_builder api definition invalid: %s", exc
                    )
                    continue
                for spec in api_tool_specs(definition):
                    name = spec["name"]
                    route_id = spec["route_id"]
                    api_id = spec["api_id"]

                    def _make_api_handler(
                        api_id=api_id, route_id=route_id, tool_name=name
                    ):  # noqa: B008
                        async def _handler(
                            payload: dict[str, Any] | None = None,
                            path_params: dict[str, Any] | None = None,
                            query: dict[str, Any] | None = None,
                        ) -> dict[str, Any]:
                            """Execute one API-builder route (Wave D dispatch core)."""
                            try:
                                return _with_session(
                                    factory,
                                    lambda db: ApiBuilderService().execute_route_by_id(
                                        db,
                                        api_id,
                                        route_id,
                                        payload=payload,
                                        path_params=path_params,
                                        query=query,
                                    ),
                                )
                            except Exception as exc:  # noqa: BLE001
                                logger.error(
                                    "appbuilder api tool %s failed: %s", tool_name, exc
                                )
                                return {"error": str(exc), "tool": tool_name}

                        return _handler

                    _register(mcp, name, _make_api_handler(), captured)
                    registered.append(name)
        else:
            logger.info(
                "mcp.tools.app_builder api tools disabled by APP_BUILDER_API_BUILDER_ENABLED — skipping"
            )
    except Exception as exc:
        logger.warning("mcp.tools.app_builder api tool collection failed: %s", exc)

    logger.info("mcp.tools.app_builder dynamic tools registered=%s", registered)
    return registered
