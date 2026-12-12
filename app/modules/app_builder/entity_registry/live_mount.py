"""Live-mount entity auto-CRUD routes onto the platform FastAPI app (Wave J item 1).

Provisioned entity types serve ``/api/v1/entities/{entity_type_id}/{table}``
CRUD on the *live* platform app:

* **startup** — ``mount_all_provisioned(app)`` (called from ``app.main``
  lifespan after DB init) mounts routes for every already-provisioned
  entity type found in the registry store;
* **dynamic** — ``mount_entity_type(app, entity_type_id)`` (called from
  the entity-registry provision route after a successful provision)
  mounts the newly provisioned type immediately.

Both paths are gated by ``APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED``
(default OFF; the registrar itself re-checks the flag). Mounting is
idempotent per app: a second call for the same entity type is a no-op,
so routes appear exactly once.

Why these routes bypass ``ROUTER_DEFINITIONS``: the registry in
``app/core/routers.py`` is a static, declarative list mounted through
the deferred/sync-only machinery. Auto-CRUD paths are *dynamic* — one
route set per (entity_type_id, table) pair, unbounded and only known at
provision time — so they cannot be enumerated there. They mount directly
onto the app (the same runtime-mount pattern the api-builder compile
endpoint uses for compiled ApiDefinitions), while the static
entity-registry router that provisions them stays in ROUTER_DEFINITIONS
and mounts through the normal deferred machinery exactly once.
"""

from __future__ import annotations

import logging
from typing import Any

logger = logging.getLogger(__name__)


def _mounted_ids(app: Any) -> set[str]:
    mounted = getattr(app.state, "entity_crud_mounted_entity_ids", None)
    if mounted is None:
        mounted = set()
        app.state.entity_crud_mounted_entity_ids = mounted
    return mounted


def _as_session_factory(factory: Any) -> Any:
    """Normalise a session factory to plain ``() -> Session``.

    The data-storage port may hand back a generator function (yield-style
    dependencies); unwrapping mirrors Backend's own get_db_session.
    """
    if factory is None:
        return None

    def _call() -> Any:
        produced = factory()
        if hasattr(produced, "__next__"):
            return next(produced)
        return produced

    return _call


def _get_registrar(app: Any, session_factory: Any = None) -> Any:
    """Return the per-app APIRegistrar singleton bound to the live app."""
    registrar = getattr(app.state, "entity_crud_registrar", None)
    if registrar is None:
        from common_lib.modules.app_builder.entity_registry.registrar import (
            APIRegistrar,
        )
        from common_lib.modules.integration.ports.data_storage.data_storage_port import (
            get_data_storage_session,
        )

        factory = _as_session_factory(session_factory or get_data_storage_session())
        registrar = APIRegistrar(app=app, session_factory=factory)
        app.state.entity_crud_registrar = registrar
    else:
        registrar.set_app(app)
    return registrar


def _load_definition(session: Any, entity_type_id: str) -> dict[str, Any] | None:
    from sqlalchemy import select

    from common_lib.modules.app_builder.entity_registry.models import (
        EntityTypeDefinitionRecord,
    )

    record = session.execute(
        select(EntityTypeDefinitionRecord).where(
            EntityTypeDefinitionRecord.id == entity_type_id
        )
    ).scalar_one_or_none()
    if record is None:
        return None
    return dict(record.definition_json or {})


def mount_entity_type(
    app: Any,
    entity_type_id: str,
    *,
    session: Any = None,
    session_factory: Any = None,
) -> int:
    """Mount auto-CRUD routes for one entity type (flag-gated, idempotent).

    Returns the number of routes registered (0 when the flag is OFF, the
    type is unknown, or it was already mounted on this app).
    """
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_auto_crud_enabled,
    )

    if not is_auto_crud_enabled():
        logger.debug(
            "entity_registry.live_mount.skipped flag_off entity_type_id=%s",
            entity_type_id,
        )
        return 0
    mounted = _mounted_ids(app)
    if entity_type_id in mounted:
        return 0
    registrar = _get_registrar(app, session_factory=session_factory)
    owns_session = session is None
    if owns_session:
        factory = registrar._session_factory or _as_session_factory(session_factory)
        if factory is None:
            logger.warning("entity_registry.live_mount.no_session_factory")
            return 0
        session = factory()
    try:
        definition = _load_definition(session, entity_type_id)
    finally:
        if owns_session:
            try:
                session.close()
            except Exception:  # noqa: BLE001 - close is best-effort
                pass
    if definition is None:
        logger.warning(
            "entity_registry.live_mount.unknown entity_type_id=%s", entity_type_id
        )
        return 0
    count = registrar.register_crud_routes(entity_type_id, definition)
    if count:
        mounted.add(entity_type_id)
    logger.info(
        "entity_registry.live_mount.completed entity_type_id=%s routes=%s",
        entity_type_id,
        count,
    )
    return int(count or 0)


def mount_all_provisioned(app: Any, *, session_factory: Any = None) -> dict[str, Any]:
    """Mount auto-CRUD routes for every active entity type (startup sweep)."""
    from common_lib.modules.app_builder.entity_registry.feature_flags import (
        is_auto_crud_enabled,
    )

    if not is_auto_crud_enabled():
        return {"mounted": [], "routes": 0, "skipped": "flag_off"}
    from sqlalchemy import select

    from common_lib.modules.app_builder.entity_registry.models import (
        EntityTypeDefinitionRecord,
    )

    registrar = _get_registrar(app, session_factory=session_factory)
    factory = session_factory or registrar._session_factory
    if factory is None:
        return {"mounted": [], "routes": 0, "skipped": "no_session_factory"}
    session = factory()
    try:
        records = session.execute(select(EntityTypeDefinitionRecord)).scalars().all()
        entity_ids = [
            str(record.id)
            for record in records
            if getattr(record, "status", "active") != "archived"
        ]
    finally:
        try:
            session.close()
        except Exception:  # noqa: BLE001 - close is best-effort
            pass
    mounted: list[str] = []
    routes = 0
    for entity_type_id in entity_ids:
        count = mount_entity_type(app, entity_type_id, session_factory=session_factory)
        if count:
            mounted.append(entity_type_id)
            routes += count
    logger.info(
        "entity_registry.live_mount.sweep.completed mounted=%s routes=%s",
        mounted,
        routes,
    )
    return {"mounted": mounted, "routes": routes, "skipped": None}


__all__ = ["mount_entity_type", "mount_all_provisioned"]
