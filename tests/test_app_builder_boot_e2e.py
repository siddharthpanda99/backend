"""Full ``create_app()`` lifespan boot e2e against a TEMP Postgres database.

Run it standalone (it is opt-in because a full boot takes minutes)::

    cd "Backend Monorepo/Backend"
    APPBUILDER_BOOT_E2E=1 .venv/bin/python -m pytest \
        tests/test_app_builder_boot_e2e.py -q -p no:warnings

What this boots (verified by running it, 2026-12-13):

* the real factory ``app.main:create_app`` (``Backend/app/main.py:1421``)
  under ``TestClient(app)`` as a context manager, so the FastAPI
  ``lifespan`` actually runs: DB verify + ``init_db()`` (586 tables on a
  fresh DB), then the entity auto-CRUD registrar sweep
  (``mount_all_provisioned``);
* ``/health`` responding 200;
* a fixture entity type provisioned on the temp DB, then a SECOND
  ``create_app()`` reboot whose lifespan sweep live-mounts
  ``/api/v1/entities/{entity_type_id}/{table}`` CRUD — asserted via
  POST/GET/PUT/DELETE after the reboot;
* app_builder routers mounted: the deferred entity-registry router
  lazy-hot-mounts onto the rebooted app (its routes appear in
  ``app.routes`` after a matching request). Its handlers currently
  500 on the session-generator bug below, so mount — not a 200 from
  those handlers — is what is asserted;
* alembic adoption on the temp DB: ``stamp e0f5c7d25156`` then
  ``upgrade head`` (single head ``drop_eco_app_releases``), done AFTER
  the first lifespan created the schema — see "why stamp after boot".

Database env discovery (from the code, not guessed):

* ``DATABASE_URL`` env var is the first-priority override in
  ``common_lib.modules.data_storage.database.connection.DbSettings``
  (``SQLALCHEMY_DATABASE_URI`` property) and in
  ``common_lib/alembic/env.py`` (``os.getenv("DATABASE_URL", ...)``).
  It must be set BEFORE the common_lib engine singleton is first
  materialised; this test resets that singleton and verifies the bound
  engine really points at the temp DB, otherwise it skips rather than
  risk touching the dev database.
* ``POSTGRES_*`` / ``DATABASE_URL`` in alembic env.py; Backend
  ``app.core.settings`` reads ``Backend.dev_mode`` from config.ini
  (env override ``DEV_MODE`` / ``BACKEND_DEV_MODE``). This test
  requires DEV_MODE (no-auth dev boot) and skips otherwise.

Why provision via SERVICE, not the HTTP API:

The entity-registry HTTP routes are currently broken on the full app:
``app/modules/app_builder/entity_registry/routes.py:get_db_session``
does ``session_factory()`` where the port returns the generator
function ``data_storage.get_session`` (yield-style), so handlers
receive a generator object and 500 with
``'generator' object has no attribute 'get'`` (observed live during
development of this test; the isolated runtime tests mask it by
overriding the dependency). That file is outside this test's scope;
the service path below is the task-sanctioned alternative and
exercises the same provisioning pipeline. The auto-CRUD routes
mounted by the registrar unwrap the generator correctly
(``live_mount._as_session_factory``), which is why CRUD works.

Why alembic stamp happens AFTER the first boot, not before:

``data_storage.connection.DatabaseService._is_fake_stamp`` treats a
stamped DB without ``governance.governance_policies`` as fake-stamped
and makes ``init_db()`` DROP every schema and replay the whole
migration chain. Stamping an empty temp DB before boot would trigger
exactly that. The platform's real adoption model (alembic/env.py
header) is the opposite order — schema from ``create_all``, then
stamp — so this test stamps after lifespan #1 has created the schema.

Known boot noise (not asserted on, outside this test's ownership):
the control_center router factory fails to import because
``app/modules/control_center/{routes,middleware/activity_logger}.py``
still import the pre-extraction path
``common_lib.modules.observability.control_center.service`` (the
package now lives at ``common_lib.modules.control_center``);
hot-mount logs and skips that one router. Boot still completes.

The temp database (``appbuilder_boot_test``) is dropped in a
``finally`` block. Allow at least 600s for the single test.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.environ.get("APPBUILDER_BOOT_E2E") != "1",
    reason=(
        "full-lifespan boot e2e is opt-in (multi-minute temp-Postgres boot); "
        "run with APPBUILDER_BOOT_E2E=1"
    ),
)

_TEMP_DB = "appbuilder_boot_test"
_ADMIN_URL = "postgresql://nexus:nexus_password@localhost:5432/postgres"
_TEMP_URL = f"postgresql://nexus:nexus_password@localhost:5432/{_TEMP_DB}"
_ENTITY_ID = "boot_e2e_app"
_ALEMBIC_PARENT = "e0f5c7d25156"  # head before drop_eco_app_releases
_DEFINITION = {
    "id": _ENTITY_ID,
    "name": "Boot E2E App",
    "category": "general",
    "version": "1.0.0",
    "schema": {
        "tables": [
            {
                "name": "item",
                "columns": [
                    {"name": "id", "type": "uuid", "primary_key": True},
                    {"name": "name", "type": "string", "required": True},
                ],
            }
        ],
        "relationships": [],
    },
    "api_config": {"auto_crud": True},
    "ui_config": {},
}


def _reset_engine_singletons() -> None:
    """Drop cached engine/service/settings so DATABASE_URL is re-read."""
    try:
        from common_lib.modules.data_storage.database import connection as _c

        _c._engine = None
        _c._db_service = None
    except Exception:  # noqa: BLE001 - reset is best-effort; bind check below guards
        pass
    try:
        from app.core.settings import get_settings

        get_settings.cache_clear()
    except Exception:  # noqa: BLE001
        pass


def _alembic(*args: str) -> subprocess.CompletedProcess:
    common_lib_root = Path(__file__).resolve().parents[2] / "Python Libs" / "common_lib"
    env = {**os.environ, "DATABASE_URL": _TEMP_URL}
    return subprocess.run(
        [sys.executable, "-m", "alembic", *args],
        cwd=common_lib_root,
        env=env,
        capture_output=True,
        text=True,
        timeout=600,
    )


def test_create_app_lifespan_boot_registrar_sweep_and_crud():
    import psycopg

    # ── temp DB (exact-name guarded) ──────────────────────────────────
    assert _TEMP_DB == "appbuilder_boot_test"
    try:
        with psycopg.connect(_ADMIN_URL, autocommit=True, connect_timeout=5) as conn:
            conn.execute(f'DROP DATABASE IF EXISTS "{_TEMP_DB}" WITH (FORCE)')
            conn.execute(f'CREATE DATABASE "{_TEMP_DB}"')
    except Exception as exc:  # noqa: BLE001 - env blocker, not a code failure
        pytest.skip(f"temp Postgres unavailable: {exc}")

    saved_env = {k: os.environ.get(k) for k in ("DATABASE_URL", "DEV_MODE")}
    os.environ["DATABASE_URL"] = _TEMP_URL
    os.environ["DEV_MODE"] = "true"
    os.environ["APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED"] = "true"
    _reset_engine_singletons()

    engine = None
    try:
        # ── engine must really be bound to the temp DB ────────────────
        from common_lib.modules.data_storage.database.connection import _get_engine

        engine = _get_engine()
        bound_db = engine.url.database
        if bound_db != _TEMP_DB:
            pytest.skip(
                f"engine singleton already bound to {bound_db!r} in this process; "
                "run this file standalone so DATABASE_URL takes effect first"
            )

        try:
            from app.core.settings import get_settings

            settings = get_settings()
            if not settings.DEV_MODE:
                pytest.skip("requires DEV_MODE boot (Backend.dev_mode=true)")
        except Exception:  # noqa: BLE001 - settings guard is best-effort here
            pass

        # Entity-registry tables are NOT created by lifespan init_db
        # (its model registration never imports them — observed
        # UndefinedTable on the sweep). Create exactly those four,
        # mirroring tests/test_app_builder_runtime.py's fixture.
        from sqlmodel import SQLModel

        from common_lib.modules.app_builder.entity_registry.models import (
            EntityInstanceRecord,
            EntityTypeDefinitionRecord,
            EntityTypeVersionRecord,
            PipelineExecutionRecord,
        )

        SQLModel.metadata.create_all(
            engine,
            tables=[
                m.__table__
                for m in (
                    EntityTypeDefinitionRecord,
                    EntityTypeVersionRecord,
                    EntityInstanceRecord,
                    PipelineExecutionRecord,
                )
            ],
            checkfirst=True,
        )

        from fastapi.testclient import TestClient

        from app.main import create_app

        # ── boot #1: lifespan + init_db + (empty) sweep ───────────────
        app1 = create_app()
        with TestClient(app1, raise_server_exceptions=False) as client1:
            health = client1.get("/health")
            assert health.status_code == 200, health.text
            assert health.json()["status"] == "ok"

            # Provision fixture via SERVICE (HTTP route session bug —
            # see module docstring).
            from sqlmodel import Session

            from common_lib.modules.app_builder.entity_registry.provisioner import (
                EntityProvisioner,
            )
            from common_lib.modules.app_builder.entity_registry.service import (
                EntityRegistryService,
            )

            with Session(engine) as db:
                EntityRegistryService().create_entity_type(db, dict(_DEFINITION))
            with Session(engine) as db:
                result = EntityProvisioner().provision_sync(
                    _ENTITY_ID, db=db, engine=engine
                )
            assert result["success"] is True, result
            assert result["tables_created"] == 1

            # Dynamic mount from provision path (same app, no reboot yet
            # would need the request object; CRUD is asserted post-reboot
            # below — here just prove the app serves health post-init).
            assert client1.get("/health").status_code == 200

        # ── alembic adoption on temp DB (stamp parent -> upgrade) ─────
        heads = _alembic("heads")
        assert heads.returncode == 0, heads.stderr[-2000:]
        head_lines = [ln for ln in heads.stdout.splitlines() if "(head)" in ln]
        assert len(head_lines) == 1, heads.stdout

        stamp = _alembic("stamp", _ALEMBIC_PARENT)
        assert stamp.returncode == 0, stamp.stderr[-2000:]
        upgrade = _alembic("upgrade", "head")
        assert upgrade.returncode == 0, upgrade.stderr[-2000:]
        current = _alembic("current")
        assert current.returncode == 0, current.stderr[-2000:]
        assert "drop_eco_app_releases" in current.stdout, current.stdout

        # ── boot #2 (reboot): sweep must mount the provisioned type ───
        app2 = create_app()
        with TestClient(app2, raise_server_exceptions=False) as client2:
            assert client2.get("/health").status_code == 200

            mounted = getattr(app2.state, "entity_crud_mounted_entity_ids", set())
            assert _ENTITY_ID in mounted, f"sweep did not mount: {mounted}"
            paths = [getattr(r, "path", "") for r in app2.routes]
            assert f"/api/v1/entities/{_ENTITY_ID}/item" in paths

            # Full auto-CRUD after reboot.
            created = client2.post(
                f"/api/v1/entities/{_ENTITY_ID}/item", json={"name": "boot1"}
            )
            assert created.status_code == 200, created.text
            record_id = created.json()["record"]["id"]
            assert created.json()["record"]["name"] == "boot1"

            listed = client2.get(f"/api/v1/entities/{_ENTITY_ID}/item")
            assert listed.status_code == 200, listed.text
            assert {i["name"] for i in listed.json()["items"]} == {"boot1"}

            fetched = client2.get(f"/api/v1/entities/{_ENTITY_ID}/item/{record_id}")
            assert fetched.status_code == 200, fetched.text
            assert fetched.json()["record"]["name"] == "boot1"

            updated = client2.put(
                f"/api/v1/entities/{_ENTITY_ID}/item/{record_id}",
                json={"name": "boot2"},
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["record"]["name"] == "boot2"

            deleted = client2.delete(f"/api/v1/entities/{_ENTITY_ID}/item/{record_id}")
            assert deleted.status_code == 200, deleted.text

            after = client2.get(f"/api/v1/entities/{_ENTITY_ID}/item")
            assert after.status_code == 200 and after.json()["total"] == 0

            # app_builder deferred router lazy-hot-mounts on first
            # matching request. The handler itself 500s on the
            # get_db_session generator bug (module docstring), so
            # assert the mount (routes present), not a 200.
            client2.get("/api/v1/entity-registry/")
            paths_after = [getattr(r, "path", "") for r in app2.routes]
            assert any(p.startswith("/api/v1/entity-registry") for p in paths_after), [
                p for p in paths_after if "entity" in p
            ][:10]
    finally:
        try:
            if engine is not None:
                engine.dispose()
        except Exception:  # noqa: BLE001
            pass
        _reset_engine_singletons()
        for key, prior in saved_env.items():
            if prior is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = prior
        os.environ.pop("APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED", None)
        try:
            with psycopg.connect(
                _ADMIN_URL, autocommit=True, connect_timeout=5
            ) as conn:
                conn.execute(f'DROP DATABASE IF EXISTS "{_TEMP_DB}" WITH (FORCE)')
        except Exception:  # noqa: BLE001 - cleanup best-effort; reported in output
            pass
