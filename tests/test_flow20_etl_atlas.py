"""FLOW20 ETL catalogue row 21 — Atlas migrate-then-load (atlas_migrate_load).

Chain (authored YAML in
``common_lib/src/common_lib/templates/workflows/executable/etl/``)::

    etl.migration_status -> etl.run_migrations -> etl.database_load -> etl.notify

Service reality (measured 2026-12-15 against
``multi_source_etl/etl_migrations/service.py`` with ``Backend/.venv/bin/python``):

* Signatures are plain functions (no ``@node`` in that module):
  ``list_migrations(conn_id)``, ``run_migrations(conn_id, dry_run=False)``,
  ``migration_status(conn_id)``, ``create_migration(conn_id, name,
  schema_path=None)``, ``rollback_migration(conn_id, version)``.
* There is **no** ``migration_dir``/sqlite-target parameter: the migration
  directory is derived from the connection's ``db_type``
  (``etl_migrations/sql/postgres`` or ``.../mysql``) and the connection is
  looked up in the static ``etl_seed`` ``CONNECTIONS`` registry. So a
  "tmp migration dir + tmp sqlite target" execution is not a shape the
  service accepts — it is not faked here.
* ``atlas`` CLI: **absent on PATH in this environment** (``shutil.which``
  returns nothing; the service logs a warning and proceeds with ``"atlas"``).
  A known Postgres connection therefore fails honestly at subprocess spawn
  (``[Errno 2] No such file or directory: 'atlas'``) for both
  ``list_migrations``/``migration_status`` and ``run_migrations(dry_run=True)``.
  Those paths are pinned below; the success-path plumbing (props -> service
  call -> output dict) is pinned by monkeypatching the service functions at
  the port boundary, which is exactly the seam the workflow nodes call.
* Cross-module access: ``workflows`` must not import ``multi_source_etl``
  directly (G2 / rule 06, shipped tier). The nodes delegate via
  ``integration/ports/multi_source_etl`` (new port, rule 18); the guard is
  asserted clean in the scoped ``--module workflows`` run, and the port
  accessor is asserted here.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path
from typing import Any

import pytest
import yaml

ETL_DIR = (
    Path(__file__).resolve().parents[2]
    / "Python Libs"
    / "common_lib"
    / "src"
    / "common_lib"
    / "templates"
    / "workflows"
    / "executable"
    / "etl"
)

KNOWN_PG_CONNECTION = "etl-pg-ecommerce"  # in etl_seed CONNECTIONS (postgresql)
UNKNOWN_CONNECTION = "nope__atlas_test"


def _load_yaml() -> dict[str, Any]:
    path = ETL_DIR / "atlas_migrate_load.workflow.yaml"
    assert path.is_file(), f"missing authored workflow YAML: {path}"
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    assert isinstance(data, dict)
    return data


def _steps() -> list[dict[str, Any]]:
    return _load_yaml()["registry"]["steps"]


def _substitute(value: Any, inputs: dict[str, Any]) -> Any:
    if isinstance(value, str):

        def _rep(match: re.Match[str]) -> str:
            return str(inputs[match.group(1)])

        return re.sub(r"\$\{inputs\.([A-Za-z_][A-Za-z0-9_]*)\}", _rep, value)
    if isinstance(value, list):
        return [_substitute(item, inputs) for item in value]
    if isinstance(value, dict):
        return {key: _substitute(item, inputs) for key, item in value.items()}
    return value


def _state():
    from common_lib.modules.workflows.standard.state import WorkflowState

    return WorkflowState(execution_id="flow20-atlas", workflow_id="atlas_migrate_load")


def _run_step(
    tool_id: str, step_id: str, props: dict[str, Any], state: Any
) -> dict[str, Any]:
    from common_lib.modules.workflows.standard.nodes.etl_nodes import create_etl_node

    node = create_etl_node(tool_id, step_id)
    node.properties = props
    out = node.execute(state)
    assert isinstance(out, dict), f"{tool_id} returned non-dict: {out!r}"
    return out


# ---------------------------------------------------------------------------
# 1. YAML discovery / parse / chain resolution
# ---------------------------------------------------------------------------


class TestAtlasYamlResolution:
    def test_parse_identity_and_schemas(self):
        data = _load_yaml()
        assert data["identity"]["id"] == "atlas_migrate_load"
        assert data["identity"]["version"] == "1.0.0"
        assert data["metadata"]["category"] == "etl"
        assert data["schemas"]["inputs"]["target_connection"]["required"] is True
        assert data["schemas"]["inputs"]["target_table"]["required"] is True

    def test_tool_id_chain_exact_and_resolves_in_alias_map(self):
        from common_lib.modules.workflows.standard.nodes.etl_nodes import (
            ETL_NODES,
            create_etl_node,
        )

        steps = _steps()
        assert [s["tool_id"] for s in steps] == [
            "etl.migration_status",
            "etl.run_migrations",
            "etl.database_load",
            "etl.notify",
        ]
        for step in steps:
            assert step["tool_id"] in ETL_NODES, f"{step['tool_id']} not in ETL_NODES"
            node = create_etl_node(step["tool_id"], step["id"])
            assert type(node) is ETL_NODES[step["tool_id"]]

    def test_transitions_form_a_chain_and_inputs_are_declared(self):
        data = _load_yaml()
        steps = data["registry"]["steps"]
        step_ids = [s["id"] for s in steps]
        assert len(step_ids) == len(set(step_ids))
        for index, step in enumerate(steps):
            targets = [t["to"] for t in step.get("transitions", [])]
            if index < len(steps) - 1:
                assert targets == [step_ids[index + 1]]
            else:
                assert targets == []

        declared = set(data["schemas"]["inputs"])
        referenced = set()
        for step in steps:
            referenced.update(
                re.findall(
                    r"\$\{inputs\.([A-Za-z_][A-Za-z0-9_]*)",
                    repr(step.get("static_inputs", {})),
                )
            )
        assert referenced <= declared
        assert referenced == {
            "target_connection",
            "target_table",
            "dry_run",
            "write_mode",
        }

    def test_migration_steps_wire_connection_and_dry_run(self):
        steps = {s["id"]: s for s in _steps()}
        assert steps["migration_status"]["static_inputs"] == {
            "connection_id": "${inputs.target_connection}"
        }
        assert steps["run_migrations"]["static_inputs"] == {
            "connection_id": "${inputs.target_connection}",
            "dry_run": "${inputs.dry_run || false}",
        }


# ---------------------------------------------------------------------------
# 2. Port accessor (G2 / rule 18) — no direct workflows->multi_source_etl import
# ---------------------------------------------------------------------------


class TestMigrationsPort:
    def test_port_returns_etl_migrations_service_module(self):
        from common_lib.modules.integration.ports.multi_source_etl.multi_source_etl_port import (
            etl_migrations_available,
            get_etl_migrations_module,
        )
        from common_lib.modules.multi_source_etl.etl_migrations import service

        assert etl_migrations_available() is True
        assert get_etl_migrations_module() is service
        assert callable(service.migration_status)
        assert callable(service.run_migrations)

    def test_etl_nodes_do_not_import_multi_source_etl_directly(self):
        src = (
            Path(__file__).resolve().parents[2]
            / "Python Libs"
            / "common_lib"
            / "src"
            / "common_lib"
            / "modules"
            / "workflows"
            / "standard"
            / "nodes"
            / "etl_nodes.py"
        ).read_text(encoding="utf-8")
        assert "from common_lib.modules.multi_source_etl" not in src
        assert "import common_lib.modules.multi_source_etl" not in src
        assert "integration.ports.multi_source_etl" in src


# ---------------------------------------------------------------------------
# 3. Node execution — real service, unknown connection (no atlas needed)
# ---------------------------------------------------------------------------


class TestMigrationNodesUnknownConnection:
    def test_migration_status_unknown_connection(self):
        out = _run_step(
            "etl.migration_status",
            "migration_status",
            {"connection_id": UNKNOWN_CONNECTION},
            _state(),
        )
        # service: list_migrations -> [{"error": "Connection ... not found"}],
        # migration_status counts that single entry, nothing pending.
        assert out["connection_id"] == UNKNOWN_CONNECTION
        assert out["pending_count"] == 0
        assert out["total"] == 1
        assert out["pending"] == []
        assert "duration_ms" in out

    def test_run_migrations_unknown_connection_dry_run(self):
        out = _run_step(
            "etl.run_migrations",
            "run_migrations",
            {"connection_id": UNKNOWN_CONNECTION, "dry_run": True},
            _state(),
        )
        assert out["success"] is False
        assert out["dry_run"] is True
        assert out["error"] == f"Connection '{UNKNOWN_CONNECTION}' not found"

    def test_run_migrations_defaults_dry_run_false(self):
        out = _run_step(
            "etl.run_migrations",
            "run_migrations",
            {"connection_id": UNKNOWN_CONNECTION},
            _state(),
        )
        assert out["dry_run"] is False
        assert out["success"] is False

    def test_missing_connection_id_is_an_error_dict_not_a_raise(self):
        status = _run_step("etl.migration_status", "s", {}, _state())
        assert status["error"] == "No connection_id provided"
        run = _run_step("etl.run_migrations", "r", {}, _state())
        assert run["success"] is False
        assert run["error"] == "No connection_id provided"

    def test_connection_id_falls_back_to_state_var(self):
        from common_lib.modules.workflows.standard.state import StateAccessor

        state = _state()
        StateAccessor.set_var("connection_id", UNKNOWN_CONNECTION, state=state)
        out = _run_step("etl.migration_status", "s", {}, state)
        assert out["connection_id"] == UNKNOWN_CONNECTION

    def test_conn_id_prop_alias_matches_service_param_name(self):
        out = _run_step(
            "etl.run_migrations",
            "r",
            {"conn_id": UNKNOWN_CONNECTION, "dry_run": "false"},
            _state(),
        )
        assert out["connection_id"] == UNKNOWN_CONNECTION
        assert out["dry_run"] is False  # string "false" coerced, not truthy
        assert out["error"] == f"Connection '{UNKNOWN_CONNECTION}' not found"


# ---------------------------------------------------------------------------
# 4. Node execution — real service, known connection, atlas binary absent
#    (honest pin: subprocess spawn fails; pinned at dry_run/list level)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    shutil.which("atlas") is not None, reason="atlas present: different pin"
)
class TestMigrationNodesAtlasAbsent:
    def test_known_connection_status_fails_at_atlas_spawn(self):
        out = _run_step(
            "etl.migration_status",
            "migration_status",
            {"connection_id": KNOWN_PG_CONNECTION},
            _state(),
        )
        assert out["connection_id"] == KNOWN_PG_CONNECTION
        assert out["pending_count"] == 0
        assert out["total"] == 1  # the single [{"error": ...}] list entry

    def test_known_connection_run_dry_run_fails_at_atlas_spawn(self):
        out = _run_step(
            "etl.run_migrations",
            "run_migrations",
            {"connection_id": KNOWN_PG_CONNECTION, "dry_run": True},
            _state(),
        )
        assert out["success"] is False
        assert out["dry_run"] is True
        assert "atlas" in out["error"].lower()


# ---------------------------------------------------------------------------
# 5. Node execution — success plumbing at the service boundary (monkeypatched)
# ---------------------------------------------------------------------------


class TestMigrationNodesSuccessPlumbing:
    def test_run_migrations_passes_dry_run_and_returns_success(self, monkeypatch):
        from common_lib.modules.multi_source_etl.etl_migrations import service

        captured: dict[str, Any] = {}

        def fake_run(conn_id, dry_run=False):
            captured["conn_id"] = conn_id
            captured["dry_run"] = dry_run
            return {"success": True, "output": "applied 001", "error": None}

        monkeypatch.setattr(service, "run_migrations", fake_run)
        out = _run_step(
            "etl.run_migrations",
            "run_migrations",
            {"connection_id": KNOWN_PG_CONNECTION, "dry_run": True},
            _state(),
        )
        assert captured == {"conn_id": KNOWN_PG_CONNECTION, "dry_run": True}
        assert out["success"] is True
        assert out["output"] == "applied 001"
        assert out["error"] is None
        assert "duration_ms" in out

    def test_migration_status_returns_pending_shape(self, monkeypatch):
        from common_lib.modules.multi_source_etl.etl_migrations import service

        def fake_status(conn_id):
            return {
                "connection_id": conn_id,
                "pending_count": 1,
                "total": 2,
                "pending": [{"Status": "PENDING", "Version": "20260101"}],
            }

        monkeypatch.setattr(service, "migration_status", fake_status)
        out = _run_step(
            "etl.migration_status",
            "migration_status",
            {"connection_id": KNOWN_PG_CONNECTION},
            _state(),
        )
        assert out["pending_count"] == 1
        assert out["total"] == 2
        assert out["pending"] == [{"Status": "PENDING", "Version": "20260101"}]


# ---------------------------------------------------------------------------
# 6. Full YAML chain execution with the real nodes (unknown connection)
# ---------------------------------------------------------------------------


class TestAtlasChainExecution:
    def test_all_four_steps_execute_from_yaml_props(self):
        steps = {s["id"]: s for s in _steps()}
        inputs = {
            "target_connection": UNKNOWN_CONNECTION,
            "target_table": "orders",
            "write_mode": "append",
            "dry_run": False,
        }
        state = _state()

        status = _run_step(
            "etl.migration_status",
            "migration_status",
            _substitute(steps["migration_status"]["static_inputs"], inputs),
            state,
        )
        assert status["connection_id"] == UNKNOWN_CONNECTION
        assert status["pending_count"] == 0

        ran = _run_step(
            "etl.run_migrations",
            "run_migrations",
            _substitute(steps["run_migrations"]["static_inputs"], inputs),
            state,
        )
        assert ran["success"] is False
        assert ran["error"] == f"Connection '{UNKNOWN_CONNECTION}' not found"

        loaded = _run_step(
            "etl.database_load",
            "load",
            _substitute(steps["load"]["static_inputs"], inputs),
            state,
        )
        # No rows in state after migrations: load is an honest no-op.
        assert loaded == {"rows_inserted": 0, "message": "No rows to load"}

        notified = _run_step(
            "etl.notify",
            "notify",
            _substitute(steps["notify"]["static_inputs"], inputs),
            state,
        )
        assert notified["status"] == "sent"
        assert notified["event_type"] == "db.pipeline.completed"
