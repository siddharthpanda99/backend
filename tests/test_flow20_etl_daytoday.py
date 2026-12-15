"""FLOW20 ETL day-to-day executable workflows (catalogue rows 15-18, 21, 23).

Authored YAMLs live in
``common_lib/src/common_lib/templates/workflows/executable/etl/``:

=====  ====================  ==============================================
row    file                  tool_id chain (pinned below)
=====  ====================  ==============================================
15     api_land              api_extract -> quality_gate -> database_load
                             -> notify
16     aggregation_mart      database_extract -> aggregation ->
                             database_load -> notify
17     file_drop             database_extract -> filter -> rename_columns
                             -> file_load
18     query_explain         query_engine -> explain_analyze -> notify
21     atlas_migrate_load    migration_status -> run_migrations ->
                             database_load -> notify (nodes added 2026-12-15;
                             pinned in test_flow20_etl_atlas.py)
23     tabular_transform     database_extract -> python_transform
                             (TabularTransformService) -> quality_gate
                             -> database_load
=====  ====================  ==============================================

Honest execution findings (measured 2026-12-15 with
``Backend/.venv/bin/python`` probes against
``modules/workflows/standard/nodes/etl_nodes.py``):

* The DB-backed alias nodes (``database_extract``, ``database_load``,
  ``query_engine``, ``explain_analyze``, ``sql_transform``) cannot execute
  against a sqlite file today. ``connection_id`` is an admin_db connection
  *profile* id, not a path/URL, and each ``execute()`` resolves
  ``QueryExecuteRequest`` via ``getattr(get_schema_inspector(), ...)`` —
  the inspector instance has no such attribute, so it is ``None`` and the
  call fails with ``'NoneType' object is not callable`` (the bare names
  ``QueryExecutorService`` / ``SchemaInspectorService`` are also never
  imported into ``etl_nodes``). ``test_db_backed_nodes_do_not_run_on_sqlite``
  pins this measured behaviour; flip it when ``etl_nodes`` is fixed.
* The profile-based sqlite branch in
  ``admin_db.SchemaInspectorService._get_engine_for_profile`` is therefore
  unreachable from these nodes, so "execute on tmp sqlite" is done by
  seeding a tmp sqlite ``orders`` table, reading its rows back with
  ``sqlite3`` (the exact output shape ``database_extract`` returns), and
  driving the remaining YAML steps (``filter -> rename_columns ->
  file_load``) with their real ``static_inputs`` from the YAML. The CSV
  artefact is asserted end-to-end. State between steps uses the contract
  the nodes themselves read: ``StateAccessor`` var ``"rows"`` holding the
  previous node's output dict.
* Row 23: ``ETL_NODES`` has no ``etl.tabular_transform`` alias. The
  ``sql_transform`` node has no operations/transform-spec property (only
  ``sql`` + ``connection_id``; it ignores state rows), so it is NOT the
  tabular wiring. ``python_transform`` is the real wiring used by the
  sibling YAMLs (cdc_pipeline / multi_source_etl): its ``code`` imports
  the real ``TabularTransformService.transform_table`` and applies it to
  ``df`` (the node's documented list-of-dicts input). Executed below.
* Row 21 (resolved 2026-12-15): ``etl_nodes`` now has
  ``etl.migration_status`` / ``etl.run_migrations`` workflow nodes
  delegating to ``multi_source_etl.etl_migrations`` (plain functions, still
  no ``@node`` in that module) via the new
  ``integration/ports/multi_source_etl`` port, and ``atlas_migrate_load``
  is authored + chain-resolved here. Execution is pinned honestly in
  ``test_flow20_etl_atlas.py`` (atlas CLI absent on PATH; service has no
  migration-dir/sqlite parameters).
* ``WorkflowRegistry`` (standard/registry) only discovers YAMLs with a
  top-level ``id``; the identity-format ETL YAMLs (the existing four and
  these five) are not registered there. Discovery here means the
  executable/etl glob + parse, mirroring
  ``common_lib/tests/test_etl_and_dbt_gaps.py``.
"""

from __future__ import annotations

import re
import sqlite3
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

ETL_NODES_PY = (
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
)

ETL_MIGRATIONS_SERVICE = (
    Path(__file__).resolve().parents[2]
    / "Python Libs"
    / "common_lib"
    / "src"
    / "common_lib"
    / "modules"
    / "multi_source_etl"
    / "etl_migrations"
    / "service.py"
)

EXPECTED_CHAINS: dict[str, list[str]] = {
    "api_land": [
        "etl.api_extract",
        "etl.quality_gate",
        "etl.database_load",
        "etl.notify",
    ],
    "aggregation_mart": [
        "etl.database_extract",
        "etl.aggregation",
        "etl.database_load",
        "etl.notify",
    ],
    "file_drop": [
        "etl.database_extract",
        "etl.filter",
        "etl.rename_columns",
        "etl.file_load",
    ],
    "query_explain": [
        "etl.query_engine",
        "etl.explain_analyze",
        "etl.notify",
    ],
    "atlas_migrate_load": [
        "etl.migration_status",
        "etl.run_migrations",
        "etl.database_load",
        "etl.notify",
    ],
    "tabular_transform": [
        "etl.database_extract",
        "etl.python_transform",
        "etl.quality_gate",
        "etl.database_load",
    ],
}


def _load_yaml(workflow_id: str) -> dict[str, Any]:
    path = ETL_DIR / f"{workflow_id}.workflow.yaml"
    assert path.is_file(), f"missing authored workflow YAML: {path}"
    with path.open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh)
    assert isinstance(data, dict)
    return data


def _steps(workflow_id: str) -> list[dict[str, Any]]:
    return _load_yaml(workflow_id)["registry"]["steps"]


def _substitute(value: Any, inputs: dict[str, Any]) -> Any:
    """Resolve ``${inputs.NAME}`` scalars the way the YAMLs reference them."""
    if isinstance(value, str):

        def _rep(match: re.Match[str]) -> str:
            return str(inputs[match.group(1)])

        return re.sub(r"\$\{inputs\.([A-Za-z_][A-Za-z0-9_]*)\}", _rep, value)
    if isinstance(value, list):
        return [_substitute(item, inputs) for item in value]
    if isinstance(value, dict):
        return {key: _substitute(item, inputs) for key, item in value.items()}
    return value


def _run_step(
    tool_id: str, step_id: str, props: dict[str, Any], state: Any
) -> dict[str, Any]:
    from common_lib.modules.workflows.standard.nodes.etl_nodes import create_etl_node

    node = create_etl_node(tool_id, step_id)
    node.properties = props
    out = node.execute(state)
    assert isinstance(out, dict), f"{tool_id} returned non-dict: {out!r}"
    return out


def _seeded_state(rows: list[dict[str, Any]]):
    from common_lib.modules.workflows.standard.state import (
        StateAccessor,
        WorkflowState,
    )

    state = WorkflowState(execution_id="flow20-daytoday", workflow_id="daytoday")
    StateAccessor.set_var(
        "rows",
        {
            "rows": rows,
            "row_count": len(rows),
            "columns": list(rows[0]) if rows else [],
        },
        state=state,
    )
    return state


def _seed_sqlite_orders(db_path: Path) -> list[dict[str, Any]]:
    """Create + seed a tmp sqlite orders table; return database_extract-shaped rows."""
    con = sqlite3.connect(db_path)
    try:
        con.execute("CREATE TABLE orders (id INTEGER, region TEXT, amount REAL)")
        con.executemany(
            "INSERT INTO orders VALUES (?, ?, ?)",
            [(1, "eu", 10.0), (2, "us", 20.0), (3, "eu", 30.0)],
        )
        con.commit()
        con.row_factory = sqlite3.Row
        return [dict(row) for row in con.execute("SELECT * FROM orders ORDER BY id")]
    finally:
        con.close()


# ---------------------------------------------------------------------------
# 1. Discovery + parse + structure + tool_id resolution (all authored files)
# ---------------------------------------------------------------------------


class TestDiscoveryParseResolution:
    def test_etl_dir_discovers_authored_files(self):
        discovered = {p.name for p in ETL_DIR.glob("*.workflow.yaml")}
        for workflow_id in EXPECTED_CHAINS:
            assert f"{workflow_id}.workflow.yaml" in discovered

    @pytest.mark.parametrize("workflow_id", list(EXPECTED_CHAINS))
    def test_parse_identity_and_schemas(self, workflow_id):
        data = _load_yaml(workflow_id)
        assert data["identity"]["id"] == workflow_id
        assert data["identity"]["version"] == "1.0.0"
        assert data["metadata"]["category"] == "etl"
        assert data["schemas"]["inputs"], "schemas.inputs must be declared"

    @pytest.mark.parametrize("workflow_id", list(EXPECTED_CHAINS))
    def test_tool_id_chain_exact_and_resolves_in_alias_map(self, workflow_id):
        from common_lib.modules.workflows.standard.nodes.etl_nodes import (
            ETL_NODES,
            create_etl_node,
        )

        steps = _steps(workflow_id)
        tool_ids = [step["tool_id"] for step in steps]
        assert tool_ids == EXPECTED_CHAINS[workflow_id]
        for step in steps:
            tool_id = step["tool_id"]
            assert tool_id in ETL_NODES, f"{workflow_id}: {tool_id} not in ETL_NODES"
            node = create_etl_node(tool_id, step["id"])
            # Exact class from the alias map, not the base-Node fallback
            # create_etl_node returns for unknown tool_ids.
            assert type(node) is ETL_NODES[tool_id]

    @pytest.mark.parametrize("workflow_id", list(EXPECTED_CHAINS))
    def test_transitions_form_a_chain_and_inputs_are_declared(self, workflow_id):
        data = _load_yaml(workflow_id)
        steps = data["registry"]["steps"]
        step_ids = [step["id"] for step in steps]
        assert len(step_ids) == len(set(step_ids)), "duplicate step ids"

        for index, step in enumerate(steps):
            targets = [t["to"] for t in step.get("transitions", [])]
            assert all(target in step_ids for target in targets)
            if index < len(steps) - 1:
                assert targets == [step_ids[index + 1]], (
                    f"{workflow_id}: step {step['id']} must transition to "
                    f"{step_ids[index + 1]}, got {targets}"
                )
            else:
                assert targets == [], f"{workflow_id}: last step must be terminal"

        declared_inputs = set(data["schemas"]["inputs"])
        referenced = set()
        for step in steps:
            rendered = repr(step.get("static_inputs", {}))
            referenced.update(
                re.findall(r"\$\{inputs\.([A-Za-z_][A-Za-z0-9_]*)", rendered)
            )
        assert referenced <= declared_inputs, (
            f"{workflow_id}: undeclared input refs {referenced - declared_inputs}"
        )
        assert referenced, f"{workflow_id}: no input refs wired (unexpected)"


# ---------------------------------------------------------------------------
# 2. Row 21 — authored + resolves (blocker flipped 2026-12-15)
# ---------------------------------------------------------------------------


class TestAtlasMigrateLoadAuthored:
    def test_atlas_migrate_load_authored_and_resolves(self):
        """etl_nodes wraps etl_migrations via the multi_source_etl port.

        ``etl.migration_status`` / ``etl.run_migrations`` workflow nodes
        (delegating to ``migration_status(conn_id)`` /
        ``run_migrations(conn_id, dry_run)`` through
        ``integration/ports/multi_source_etl``) unblocked
        ``atlas_migrate_load``: the YAML is authored and its full chain
        resolves in ``ETL_NODES`` with exact node classes. Execution
        (incl. the atlas-absent honest pin) lives in
        ``test_flow20_etl_atlas.py``.
        """
        from common_lib.modules.workflows.standard.nodes.etl_nodes import (
            ETL_NODES,
            create_etl_node,
        )

        assert (ETL_DIR / "atlas_migrate_load.workflow.yaml").is_file()
        assert "etl.migration_status" in ETL_NODES
        assert "etl.run_migrations" in ETL_NODES

        steps = _steps("atlas_migrate_load")
        assert [step["tool_id"] for step in steps] == EXPECTED_CHAINS[
            "atlas_migrate_load"
        ]
        for step in steps:
            node = create_etl_node(step["tool_id"], step["id"])
            assert type(node) is ETL_NODES[step["tool_id"]]

        service_src = ETL_MIGRATIONS_SERVICE.read_text(encoding="utf-8")
        assert "def run_migrations" in service_src
        assert "def migration_status" in service_src
        # The service functions stay plain (no @node there); discoverability
        # is provided by the workflow nodes above, not by editing the service.
        assert "@node" not in service_src


# ---------------------------------------------------------------------------
# 3. Execution — file_drop representative (tmp sqlite seed, steps 2-4 real)
# ---------------------------------------------------------------------------


class TestFileDropExecution:
    def test_filter_rename_file_load_end_product(self, tmp_path):
        rows = _seed_sqlite_orders(tmp_path / "orders.db")
        assert rows == [
            {"id": 1, "region": "eu", "amount": 10.0},
            {"id": 2, "region": "us", "amount": 20.0},
            {"id": 3, "region": "eu", "amount": 30.0},
        ]

        steps = {step["id"]: step for step in _steps("file_drop")}
        csv_path = tmp_path / "eu_orders.csv"
        inputs = {
            "filter_column": "region",
            "filter_value": "eu",
            "file_path": str(csv_path),
            "file_type": "csv",
            "delimiter": ",",
        }

        from common_lib.modules.workflows.standard.state import StateAccessor

        state = _seeded_state(rows)

        filtered = _run_step(
            "etl.filter",
            "filter",
            _substitute(steps["filter"]["static_inputs"], inputs),
            state,
        )
        assert filtered["rows"] == [
            {"id": 1, "region": "eu", "amount": 10.0},
            {"id": 3, "region": "eu", "amount": 30.0},
        ]
        assert filtered["filtered_out"] == 1
        StateAccessor.set_var("rows", filtered, state=state)

        renamed = _run_step(
            "etl.rename_columns",
            "rename",
            _substitute(steps["rename"]["static_inputs"], inputs),
            state,
        )
        assert renamed["rows"] == [
            {"id": 1, "region": "eu", "total_amount": 10.0},
            {"id": 3, "region": "eu", "total_amount": 30.0},
        ]
        StateAccessor.set_var("rows", renamed, state=state)

        loaded = _run_step(
            "etl.file_load",
            "drop_file",
            _substitute(steps["drop_file"]["static_inputs"], inputs),
            state,
        )
        assert loaded["status"] == "success"
        assert loaded["rows_written"] == 2
        assert csv_path.read_text(encoding="utf-8").splitlines() == [
            "id,region,total_amount",
            "1,eu,10.0",
            "3,eu,30.0",
        ]


# ---------------------------------------------------------------------------
# 4. Execution — tabular_transform step (real TabularTransformService)
# ---------------------------------------------------------------------------


class TestTabularTransformExecution:
    def test_python_transform_applies_tabular_operations(self):
        steps = {step["id"]: step for step in _steps("tabular_transform")}
        # The YAML must wire the real tabular service, not an invented alias.
        code = steps["transform"]["static_inputs"]["code"]
        assert "TabularTransformService" in code
        assert "transform_table" in code

        rows = [
            {"id": 1, "region": "eu", "amount": 10.0, "junk": "x"},
            {"id": 2, "region": "us", "amount": 20.0, "junk": "y"},
        ]
        from common_lib.modules.workflows.standard.state import StateAccessor

        state = _seeded_state(rows)
        transformed = _run_step(
            "etl.python_transform",
            "transform",
            steps["transform"]["static_inputs"],
            state,
        )
        assert transformed["rows"] == [
            {"id": 1, "region": "eu", "amount": 10.0, "amount_with_tax": 11.0},
            {"id": 2, "region": "us", "amount": 20.0, "amount_with_tax": 22.0},
        ]
        StateAccessor.set_var("rows", transformed, state=state)

        quality = _run_step(
            "etl.quality_gate",
            "quality_check",
            steps["quality_check"]["static_inputs"],
            state,
        )
        assert quality["report"]["passed"] is True
        assert quality["row_count"] == 2


class TestAggregationExecution:
    def test_aggregation_step_from_yaml_props(self):
        steps = {step["id"]: step for step in _steps("aggregation_mart")}
        rows = [
            {"id": 1, "region": "eu", "amount": 10.0},
            {"id": 2, "region": "us", "amount": 20.0},
            {"id": 3, "region": "eu", "amount": 30.0},
        ]
        state = _seeded_state(rows)
        aggregated = _run_step(
            "etl.aggregation",
            "aggregate",
            steps["aggregate"]["static_inputs"],
            state,
        )
        assert aggregated["rows"] == [
            {"region": "eu", "total_amount": 40.0, "row_count": 2},
            {"region": "us", "total_amount": 20.0, "row_count": 1},
        ]


# ---------------------------------------------------------------------------
# 5. Measured DB-node limitation (pins the sqlite infeasibility honestly)
# ---------------------------------------------------------------------------


class TestDbBackedNodesOnSqlite:
    def test_db_backed_nodes_do_not_run_on_sqlite(self, tmp_path):
        """database_extract / query_engine cannot consume a sqlite path today.

        Measured behaviour (2026-12-15): both return an error dict and no
        rows because ``QueryExecuteRequest`` resolves to ``None`` inside
        ``etl_nodes``. This pins reality; when the nodes are fixed this
        test must be flipped to assert rows (and full-chain sqlite
        execution becomes possible).
        """
        db_path = tmp_path / "orders.db"
        _seed_sqlite_orders(db_path)

        state = _seeded_state([])
        extracted = _run_step(
            "etl.database_extract",
            "extract",
            {"connection_id": str(db_path), "table": "orders"},
            state,
        )
        assert extracted["rows"] == []
        assert "error" in extracted

        queried = _run_step(
            "etl.query_engine",
            "run_query",
            {"connection_id": str(db_path), "sql": "SELECT * FROM orders"},
            state,
        )
        assert "error" in queried
