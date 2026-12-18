"""FLOWVERIF Wave-0 PILOT L1 — ``lca_quality_gate`` triple-run verification.

One gate (health probe + four-level model validation), exercised three ways:

1. **NODE mode** — the real ``lca.health`` / ``lca.validate_model`` ``@node``
   wrappers against a tmp SQLite engine seeded with reference data
   (``ensure_seed_data``). A minimal broken model (a process with no exchanges
   and a product system with no reference process) must be *refused by design*:
   a structured report with ``ok=False`` and error-severity domain findings,
   never a fabricated success payload.

2. **FLOW mode** — the ``lca_quality_gate`` subflow YAML executed through
   ``WorkflowRegistry`` + ``WorkflowService.run_workflow_stream`` with real node
   calls (the pattern in ``Backend/tests/test_lca_workflow_composition_e2e.py``
   and ``StageRunService._run_subflow``), plus a pack stage-1 state-machine walk
   of pack ``lca`` / stage ``model_check`` with storage fakes and a stubbed
   ``_chat`` seam (the pattern in ``workflows/tests/test_stage_runtime.py``) so
   no live LLM is called. ``_run_subflow`` itself is **not** patched: the stage
   runs the real subflow.

3. **CHAT mode (no LLM)** — the ``flow20`` orchestrator preset resolved through
   the ``cli.orchestrator.plan`` APIs, and ``orchestration.universal_search``
   over the pre-rescanned DB node catalog (``load_nodes_from_db``, read-only;
   no AST rescan is triggered). The preset test injects a catalog built by
   AST-reading the on-disk ``@node(name=...)`` declarations under
   ``life_cycle_assessment/nodes/`` so it is deterministic without a DB; the
   universal-search test xfails with a reason when the DB catalog is
   unavailable or stale instead of rescanning or fabricating a pass.

Safety invariants: tmp engines only for every write path (the ``@node``
wrappers construct ``LCAService()`` with no session, so the integration DB
adapter and the data-storage port are both monkeypatched to the tmp engine —
the pattern in ``agentic_pipelines/tests/conftest.py``); LCA flags are
fail-closed and enabled explicitly per-test via env; no live LLM; no commits.
"""

from __future__ import annotations

import ast
import asyncio
import copy
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine

from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core import constants as C
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core import models as M
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.analysis_nodes import (
    health,
    validate_model,
)
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.service import (
    LCAService,
    ensure_seed_data,
)

_LCA_ENV = {
    "LIFE_CYCLE_ASSESSMENT__ENABLED": "1",
    "LIFE_CYCLE_ASSESSMENT__SCHEMA": "1",
    "LIFE_CYCLE_ASSESSMENT__PERSISTENCE": "1",
    "LIFE_CYCLE_ASSESSMENT__INVENTORY": "1",
    "LIFE_CYCLE_ASSESSMENT__IMPACT_ASSESSMENT": "1",
}

_QUERY = "validate my LCA model before calculating"


@pytest.fixture()
def lca_tmp_engine(monkeypatch: pytest.MonkeyPatch):
    """Tmp SQLite engine with LCA tables + seed data; DB ports pointed at it.

    Creating only the scoped LCA tables (``models.lca_table_objects()``) —
    ``SQLModel.metadata`` holds the whole platform's tables. The two port
    patches are what keep the session-less ``@node`` wrappers (and the health
    schema probe) off the dev DB: the repository resolves sessions through
    ``integration.adapters.database_adapter.get_db_port`` and
    ``schema._resolve_engine`` through
    ``integration.ports.data_storage.data_storage_port.get_data_storage_engine``.
    """
    for key, value in _LCA_ENV.items():
        monkeypatch.setenv(key, value)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(bind=engine, tables=list(M.lca_table_objects()))
    seed_counts = ensure_seed_data(engine)
    assert seed_counts["impact_categories"] > 0, seed_counts
    assert seed_counts["units"] > 0, seed_counts

    import common_lib.modules.integration.adapters.database_adapter as adapter
    import common_lib.modules.integration.ports.data_storage.data_storage_port as dsp

    class _FakePort:
        def get_engine(self) -> Any:
            return engine

    monkeypatch.setattr(adapter, "get_db_port", lambda: _FakePort())
    monkeypatch.setattr(dsp, "get_data_storage_engine", lambda: engine)
    return engine


def _create_minimal_broken_model(engine: Any) -> dict[str, str]:
    """A minimal model that validation must refuse: no exchanges, no reference."""
    service = LCAService()
    with Session(engine) as session:
        process = service.create_process(
            {"name": "pilot-empty-process"}, session=session
        )
        system = service.create_product_system(
            {"name": "pilot-system-no-reference"}, session=session
        )
    return {"process_id": process["id"], "product_system_id": system["id"]}


def _assert_report_shape(report: dict[str, Any]) -> None:
    """The stable ``validate_model`` report contract (output_schema)."""
    assert isinstance(report, dict)
    for key in (
        "ok",
        "error_count",
        "warning_count",
        "info_count",
        "codes",
        "findings",
        "findings_by_level",
        "checked_levels",
    ):
        assert key in report, f"report missing {key!r}: {sorted(report)}"
    assert isinstance(report["findings"], list)
    assert isinstance(report["findings_by_level"], dict)
    for finding in report["findings"]:
        assert set(finding) >= {"code", "level", "severity", "message"}
    assert report["error_count"] == sum(
        1 for f in report["findings"] if f["severity"] == C.SEVERITY_ERROR
    )


# ──────────────────────────────────────────────────────────────────
# 1. NODE mode — real @node wrappers on a seeded tmp engine
# ──────────────────────────────────────────────────────────────────


class TestNodeMode:
    def test_health_reports_enabled_with_schema_present(self, lca_tmp_engine):
        result = health()
        assert "error" not in result, result
        assert result["module"] == "life_cycle_assessment"
        assert result["enabled"] is True
        assert result["flags"]["life_cycle_assessment.enabled"] is True
        assert result["flags"]["life_cycle_assessment.persistence"] is True
        assert result["schema_present"] is True
        assert result["table_count"] == len(M.LCA_TABLE_NAMES)
        assert result["engine_version"]

    def test_validate_seeded_empty_model_is_structurally_ok(self, lca_tmp_engine):
        """Seeded reference data alone is not a broken model.

        The calculation level is honestly reported as not evaluated (info
        finding) rather than silently passed — that visibility is the point.
        """
        report = validate_model()
        _assert_report_shape(report)
        assert report["error_count"] == 0
        assert report["ok"] is True
        assert "calculation_not_evaluated" in report["codes"]
        assert set(report["checked_levels"]) >= {
            C.VALIDATION_LEVEL_ENTITY,
            C.VALIDATION_LEVEL_RELATIONSHIP,
            C.VALIDATION_LEVEL_DOMAIN,
        }

    def test_validate_minimal_broken_model_is_refused_by_design(self, lca_tmp_engine):
        _create_minimal_broken_model(lca_tmp_engine)

        report = validate_model()
        _assert_report_shape(report)
        assert report["ok"] is False
        assert report["error_count"] >= 2
        assert "process_without_exchanges" in report["codes"]
        assert "product_system_without_reference_process" in report["codes"]

        domain_codes = {
            f["code"] for f in report["findings_by_level"][C.VALIDATION_LEVEL_DOMAIN]
        }
        assert "process_without_exchanges" in domain_codes
        assert "product_system_without_reference_process" in domain_codes
        errors = [f for f in report["findings"] if f["severity"] == C.SEVERITY_ERROR]
        assert errors and all(f["level"] == C.VALIDATION_LEVEL_DOMAIN for f in errors)


# ──────────────────────────────────────────────────────────────────
# 2. FLOW mode — subflow YAML execution + pack stage-1 walk
# ──────────────────────────────────────────────────────────────────


class TestFlowMode:
    def test_quality_gate_subflow_executes_real_nodes(self, lca_tmp_engine):
        _create_minimal_broken_model(lca_tmp_engine)

        from common_lib.modules.workflows.service import WorkflowService
        from common_lib.modules.workflows.standard.registry.workflow_registry import (
            WorkflowRegistry,
        )

        workflow = WorkflowRegistry().get_workflow("lca_quality_gate")
        assert workflow is not None, (
            "lca_quality_gate not discovered by WorkflowRegistry"
        )
        assert workflow.get("category") == "subflow"
        node_types = [n.get("type") for n in workflow.get("nodes", [])]
        assert "lca.health" in node_types
        assert "lca.validate_model" in node_types

        # Sentinel stripping, exactly as StageRunService._run_subflow does it.
        exec_nodes = [
            n
            for n in workflow["nodes"]
            if n.get("type") not in ("workflow.input", "workflow.output")
        ]
        exec_edges = [
            e
            for e in workflow.get("edges", [])
            if not str(e.get("from", "")).startswith("wf_in_")
            and not str(e.get("to", "")).startswith("wf_out_")
        ]

        async def _collect() -> list[dict[str, Any]]:
            service = WorkflowService()
            stream = await service.run_workflow_stream(
                nodes=exec_nodes,
                edges=exec_edges,
                inputs={"db_id": None},
                workflow_id="pilot_lca_quality_gate",
                name="Pilot LCA Quality Gate",
            )
            return [event async for event in stream]

        events = asyncio.run(_collect())
        event_types = [e.get("event_type") for e in events]
        assert "workflow.started" in event_types
        assert "workflow.completed" in event_types
        assert "workflow.failed" not in event_types

        tool_outputs = [
            e.get("tool_outputs") or (e.get("metadata") or {}).get("tool_outputs")
            for e in events
            if e.get("event_type") == "tool.execution.completed"
        ]
        tool_outputs = [o for o in tool_outputs if isinstance(o, dict)]
        health_out = next(
            o for o in tool_outputs if o.get("module") == "life_cycle_assessment"
        )
        assert health_out["schema_present"] is True

        report = next(o for o in tool_outputs if "findings" in o)
        _assert_report_shape(report)
        assert report["ok"] is False
        assert "process_without_exchanges" in report["codes"]

    def test_pack_lca_stage1_model_check_outcome(
        self, lca_tmp_engine, monkeypatch: pytest.MonkeyPatch
    ):
        """Pack ``lca`` stage 1 (model_check → lca_quality_gate) runs for real.

        Storage and the ``_chat`` agent seam are faked (no live LLM, no entity
        registry writes); ``_run_subflow`` is left real, so the stage outcome
        is produced by the actual health + validate node chain. Note the real
        ``_run_subflow`` strips workflow.input/output sentinels, so the
        completed event carries no ``validation_report`` output payload — the
        stage *status* is the outcome asserted here, and the direct-subflow
        test above asserts the validation payload itself.
        """
        _create_minimal_broken_model(lca_tmp_engine)

        from common_lib.modules.workflows.stage_runtime.service import StageRunService

        service = StageRunService()
        runs: dict[str, dict[str, Any]] = {}
        reviews: list[dict[str, Any]] = []

        monkeypatch.setattr(
            StageRunService,
            "_save",
            lambda self, rec: runs.update({rec["run_id"]: copy.deepcopy(rec)}),
        )
        monkeypatch.setattr(
            StageRunService, "_load", lambda self, run_id: copy.deepcopy(runs[run_id])
        )
        monkeypatch.setattr(
            StageRunService,
            "_list_records",
            lambda self: copy.deepcopy(list(runs.values())),
        )
        monkeypatch.setattr(
            StageRunService,
            "_save_review",
            lambda self, run_id, stage_id, decision, actor, comment: reviews.append(
                {"stage_id": stage_id, "decision": decision}
            ),
        )
        monkeypatch.setattr(
            StageRunService, "_reviews", lambda self, run_id: list(reviews)
        )
        monkeypatch.setattr(
            StageRunService,
            "_actor_has_role",
            lambda self, actor, role, **kwargs: True,
        )
        monkeypatch.setattr(
            StageRunService,
            "_chat",
            staticmethod(
                lambda messages, model: {"text": "pilot stub brief", "error": None}
            ),
        )

        run = service.start("lca", {"db_id": None})

        assert run["run"]["pack"] == "lca"
        assert run["run"]["status"] == "awaiting_review"
        assert run["run"]["current_stage"] == "model_check"

        stage1 = run["stages"][0]
        assert stage1["id"] == "model_check"
        assert stage1["subflow"] == "lca_quality_gate"
        result = stage1["result"]
        assert result is not None
        assert result["subflow"] == "lca_quality_gate"
        assert result["status"] == "completed"
        assert result["error"] is None
        # The stage agent ran through the stubbed seam, never a live LLM.
        assert result["agent"]["brief"] == "pilot stub brief"


# ──────────────────────────────────────────────────────────────────
# 3. CHAT mode (no LLM) — flow20 preset + universal_search
# ──────────────────────────────────────────────────────────────────


def _ast_lca_node_names() -> list[str]:
    """On-disk ``@node(name="lca.*")`` declarations, read without importing them."""
    import common_lib.modules.life_cycle_assessment as _lca_pkg

    nodes_dir = Path(_lca_pkg.__file__).resolve().parent / "nodes"
    names: list[str] = []
    for path in sorted(nodes_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "node":
                for keyword in node.keywords:
                    if (
                        keyword.arg == "name"
                        and isinstance(keyword.value, ast.Constant)
                        and isinstance(keyword.value.value, str)
                        and keyword.value.value.startswith("lca.")
                    ):
                        names.append(keyword.value.value)
    return sorted(set(names))


class TestChatMode:
    def test_flow20_preset_promotes_lca_entry_nodes(self):
        """Deterministic preset resolution with an injected catalog universe.

        The catalog is built from the real on-disk ``@node`` declarations, so
        this proves the ``flow20`` YAML's explicit ``lca.*`` allow glob promotes
        the EXTERNAL-tier LCA entry nodes (including ``lca.validate_model``)
        without needing the DB catalog or rescanning anything.
        """
        from common_lib.modules.cli.orchestrator_yaml import (
            ResolutionContext,
            load_orchestrator,
            plan_orchestrator,
        )

        lca_names = _ast_lca_node_names()
        assert "lca.validate_model" in lca_names
        assert "lca.health" in lca_names
        assert len(lca_names) >= 20

        catalog = [
            {
                "name": name,
                "module": "common_lib.modules.life_cycle_assessment.nodes.analysis_nodes",
                "audience": ["planner", "executor"],
            }
            for name in lca_names
        ]
        # A CORE distractor: an explicit allow-list preset must not sweep it in.
        catalog.append(
            {
                "name": "workflows.run",
                "module": "common_lib.modules.workflows.service",
                "audience": ["planner", "executor"],
            }
        )

        spec, _path = load_orchestrator("flow20")
        assert spec.tools is not None and spec.tools.allow is not None
        assert "lca.*" in spec.tools.allow

        ctx = ResolutionContext(catalog_nodes=catalog, mirrored_counts={})
        plan = plan_orchestrator(spec, ctx=ctx)

        assert plan["ok"] is True, plan.get("unresolved")
        assert plan["unresolved"] == []
        resolved = plan["resolved"]
        resolved_tools = resolved["resolved_tools"]
        assert set(lca_names) <= set(resolved_tools)
        assert "lca.validate_model" in resolved["chat_settings"]["tool_ids"]
        assert "workflows.run" not in resolved_tools

        coverage = resolved["module_coverage"]["life_cycle_assessment"]
        assert coverage["tier"] == "external"
        assert coverage["resolved_tools"] == len(lca_names)
        assert coverage["total_nodes"] == len(lca_names)

    def test_universal_search_finds_lca_validate_model(self):
        """Top-10 over the pre-rescanned DB catalog (read-only, no rescan).

        Injected as an explicit ``node_provider`` so the service never falls
        back to its default AST discovery. When the DB catalog is unavailable
        or stale (``lca.validate_model`` absent), this xfails with the reason
        rather than rescanning or asserting a fabricated pass.
        """
        from common_lib.modules.nodes_registry import load_nodes_from_db
        from common_lib.modules.orchestration.toolchain.universal_search import (
            UniversalSearchService,
        )

        db_nodes = load_nodes_from_db()
        if not db_nodes:
            pytest.xfail(
                "DB node catalog unavailable (pre-rescan); AST rescan is out of "
                "scope for this pilot — universal_search not exercised"
            )
        db_names = {
            getattr(n, "name", "") or getattr(n, "qualname", "") for n in db_nodes
        }
        if "lca.validate_model" not in db_names:
            pytest.xfail(
                "DB node catalog stale: lca.validate_model absent (catalog "
                "predates a rescan); rescan not performed per pilot scope"
            )

        service = UniversalSearchService(node_provider=lambda: db_nodes)
        result = service.search(
            _QUERY, limit=10, source_kinds=["tool"], file_gap_ticket=False
        )

        assert result["sources_status"]["nodes"] == "ok"
        top_ids = [c.get("id") for c in result["candidates"][:10]]
        assert "lca.validate_model" in top_ids, top_ids
