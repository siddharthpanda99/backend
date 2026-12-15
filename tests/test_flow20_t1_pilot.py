"""FLOWVERIF Wave-0 PILOT T1 (`etl_ecommerce_360`) — triple-run verification.

One use case driven through the three invocation modes the platform
promises for every capability, seed mode only, no live LLM, no live DBs
(writes), no DB rescan:

1. NODE mode — ``multi_source_etl.workflow_run({use_case, mode: "seed"})``
   returns the stage-pack driver context (use_case / pipeline / quality /
   result) for a real seed run: 35 merged rows, 5 completed sources,
   non-empty rejected-record and source-conflict accounting.
2. FLOW mode — the ``etl`` stage pack walked end-to-end through
   ``StageRunService`` with the REAL pack driver (``workflow_run``; storage
   and the chat/RBAC seams monkeypatched, mirroring
   ``workflows/tests/test_stage_runtime.py``): intake -> guardrails
   checkpoint (approve) -> run checkpoint (approve) -> hitl checkpoint
   (approve; and, in a second run, reject stops the run) -> outcome.
   The context must be populated by the driver (pipeline.status etc.).
3. CHAT mode (no LLM call) — the ``flow20`` orchestrator preset resolves
   ``multi_source_etl.*`` (OPT-IN promotion via the preset's modules block)
   through the plan APIs, and ``universal_search`` is queried with
   "run the ecommerce 360 pipeline in seed mode".

Honest CHAT findings encoded below (measured 2026-12-15, live node DB
read-only; this file never rescans or writes the DB):

* ``multi_source_etl.workflow_run`` exists in code but is ABSENT from the
  DB node universe until a rescan lands it. Live assertions therefore
  branch on DB presence instead of pinning today's staleness forever:
  absent-from-DB => absent from live plan/search; present-in-DB => the
  preset glob must resolve it.
* Over the full DB universe, universal_search ranks
  ``multi_source_etl.run_pipeline`` outside the top 10 (rank 18 at
  limit=50; ``agentic_pipelines.run*`` dominates the phrase). Over the
  flow20-pruned catalog (preset allow globs) it ranks #0. Both are
  asserted as measured, not as wished.
"""

from __future__ import annotations

import fnmatch
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from typing import Any

import pytest

from common_lib.modules.cli import orchestrator_yaml as oy
from common_lib.modules.multi_source_etl.nodes import workflow_run
from common_lib.modules.workflows.stage_runtime.service import StageRunService

INPUTS = {"use_case": "ecommerce_360", "mode": "seed", "output_format": "json"}
CHAT_QUERY = "run the ecommerce 360 pipeline in seed mode"
ETL_WORKFLOW_RUN = "multi_source_etl.workflow_run"
ETL_RUN_PIPELINE = "multi_source_etl.run_pipeline"


# ---------------------------------------------------------------------------
# 1. NODE mode
# ---------------------------------------------------------------------------


class TestNodeModePilot:
    def test_seed_ecommerce_360_context_keys_and_counts(self):
        context = workflow_run({"use_case": "ecommerce_360", "mode": "seed"})

        assert set(context) == {"use_case", "pipeline", "quality", "result"}

        assert context["use_case"]["id"] == "ecommerce_360"
        assert context["use_case"]["databases"]

        pipeline = context["pipeline"]
        assert pipeline["status"] == "completed"
        assert pipeline["error"] is None
        assert pipeline["steps"]
        assert all(step["status"] == "completed" for step in pipeline["steps"])
        assert pipeline["total_rows"] == sum(step["rows_extracted"] for step in pipeline["steps"])
        assert pipeline["total_rows"] > 0

        # Landed smoke values: 35 merged rows; quality accounting non-empty
        # (a completed run with rejects is not clean — see etl.yaml).
        result = context["result"]
        assert result["row_count"] == 35
        assert len(result["data"]) == result["row_count"]
        assert result["columns"]
        assert result["pipeline_id"] == pipeline["pipeline_id"]

        quality = context["quality"]
        assert quality["rejected_records"]
        assert all(
            {"source", "collection", "reason"} <= set(r) for r in quality["rejected_records"]
        )
        assert quality["source_conflicts"]
        assert all(
            {"join_key", "field", "chosen", "candidates"} <= set(c)
            for c in quality["source_conflicts"]
        )

    def test_missing_use_case_raises_value_error(self):
        with pytest.raises(ValueError, match="use_case"):
            workflow_run({"mode": "seed"})


# ---------------------------------------------------------------------------
# 2. FLOW mode — real driver, monkeypatched storage (test_stage_runtime seam)
# ---------------------------------------------------------------------------


@pytest.fixture()
def stage_service(monkeypatch: pytest.MonkeyPatch) -> StageRunService:
    """StageRunService with in-memory storage and stubbed chat/RBAC seams.

    Deliberately NOT stubbed: ``_run_driver`` — the real
    ``multi_source_etl.nodes.workflow_run`` driver runs (seed mode), unlike
    the workflows fixture which replaces the driver with a fake. Only the
    seams that would reach a live LLM, RBAC, or the entity-registry DB are
    replaced; ``_chat`` is a stub so no live LLM is called.
    """
    svc = StageRunService()
    runs: dict[str, dict[str, Any]] = {}
    reviews: list[dict[str, Any]] = []

    def _save_review(self, run_id, stage_id, decision, actor, comment):
        reviews.append(
            {
                "run_id": run_id,
                "stage_id": stage_id,
                "decision": decision,
                "actor": actor,
                "comment": comment,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    monkeypatch.setattr(
        StageRunService,
        "_chat",
        staticmethod(lambda messages, model: {"text": "stub reply", "error": None}),
    )
    monkeypatch.setattr(
        StageRunService,
        "_actor_has_role",
        lambda self, actor, role, **kwargs: True,
    )
    monkeypatch.setattr(
        StageRunService,
        "_save",
        lambda self, record: runs.update({record["run_id"]: dict(record)}),
    )
    monkeypatch.setattr(StageRunService, "_load", lambda self, run_id: dict(runs[run_id]))
    monkeypatch.setattr(StageRunService, "_list_records", lambda self: list(runs.values()))
    monkeypatch.setattr(StageRunService, "_save_review", _save_review)
    monkeypatch.setattr(
        StageRunService,
        "_reviews",
        lambda self, run_id: [r for r in reviews if r["run_id"] == run_id],
    )
    return svc


class TestFlowModePilot:
    def test_full_walk_real_driver_checkpoint_order(self, stage_service):
        run = stage_service.start("etl", INPUTS)
        run_id = run["run"]["id"]

        # Intake has its checkpoint off: the first pause is guardrails.
        assert run["run"]["status"] == "awaiting_review"
        assert run["run"]["current_stage"] == "guardrails"
        stages = {s["id"]: s["status"] for s in run["stages"]}
        assert stages["intake"] == "done"
        assert stages["run"] == "pending"
        assert stages["hitl"] == "pending"

        # Context populated by the REAL driver (not a stub): the driver
        # ran one seed pipeline at start() and merged its context in.
        context = run["context"]
        assert context["driver"]["pipeline"]["status"] == "completed"
        assert context["use_case"]["id"] == "ecommerce_360"
        assert context["pipeline"]["status"] == "completed"
        assert context["pipeline"]["total_rows"] > 0
        assert context["result"]["row_count"] == 35
        assert context["quality"]["rejected_records"]
        assert context["quality"]["source_conflicts"]

        # Checkpoints pause in order: hitl cannot be decided early.
        with pytest.raises(ValueError, match="not the current stage"):
            stage_service.decide(run_id, "hitl", "approved", "data-eng", "")

        run = stage_service.decide(run_id, "guardrails", "approved", "data-eng", "known rejects")
        assert run["run"]["status"] == "awaiting_review"
        assert run["run"]["current_stage"] == "run"

        run = stage_service.decide(run_id, "run", "approved", "data-eng", "")
        assert run["run"]["current_stage"] == "hitl"

        run = stage_service.decide(run_id, "hitl", "approved", "data-eng", "quarantine accepted")
        assert run["run"]["status"] == "completed"
        assert [r["stage_id"] for r in run["reviews"]] == ["guardrails", "run", "hitl"]
        assert all(r["decision"] == "approved" for r in run["reviews"])

        # Driver context survives the whole walk into the outcome stage.
        assert run["context"]["pipeline"]["status"] == "completed"
        assert run["context"]["result"]["row_count"] == 35
        assert {s["id"]: s["status"] for s in run["stages"]}["intake"] == "done"

    def test_reject_at_hitl_stops_the_run(self, stage_service):
        run = stage_service.start("etl", INPUTS)
        run_id = run["run"]["id"]
        stage_service.decide(run_id, "guardrails", "approved", "data-eng", "")
        stage_service.decide(run_id, "run", "approved", "data-eng", "")

        rejected = stage_service.decide(run_id, "hitl", "rejected", "data-eng", "too many rejects")
        assert rejected["run"]["status"] == "rejected"
        assert rejected["run"]["current_stage"] == "hitl"
        stages = {s["id"]: s["status"] for s in rejected["stages"]}
        assert stages["outcome"] == "pending"
        assert rejected["reviews"][-1]["stage_id"] == "hitl"
        assert rejected["reviews"][-1]["decision"] == "rejected"
        # The (already-run) driver context is retained for inspection.
        assert rejected["context"]["pipeline"]["status"] == "completed"

    def test_reject_at_guardrails_stops_before_run_stage(self, stage_service):
        run = stage_service.start("etl", INPUTS)
        rejected = stage_service.decide(
            run["run"]["id"], "guardrails", "rejected", "data-eng", "bad sources"
        )
        assert rejected["run"]["status"] == "rejected"
        stages = {s["id"]: s["status"] for s in rejected["stages"]}
        assert stages["run"] == "pending"
        assert stages["hitl"] == "pending"
        assert stages["outcome"] == "pending"
        assert len(rejected["reviews"]) == 1


# ---------------------------------------------------------------------------
# 3a. CHAT mode — flow20 preset resolution (deterministic fake universe)
# ---------------------------------------------------------------------------


def _fake_node(name: str, owning: str) -> NS:
    return NS(
        name=name,
        module=f"common_lib.modules.{owning}.nodes",
        category=owning,
        audience=["planner", "executor"],
        requires_approval=False,
    )


class TestChatModePresetPilot:
    def test_flow20_preset_enables_multi_source_etl_optin(self):
        spec, _path = oy.load_orchestrator("flow20")

        # OPT-IN enable declared in the preset itself: modules block + glob.
        assert oy.classify_module_tier("multi_source_etl") == oy.TIER_OPT_IN
        assert spec.modules["multi_source_etl"].enabled is True
        assert "multi_source_etl.*" in list(spec.tools.allow or [])

        fake_nodes = [
            _fake_node(ETL_WORKFLOW_RUN, "multi_source_etl"),
            _fake_node(ETL_RUN_PIPELINE, "multi_source_etl"),
            _fake_node("multi_source_etl.start_pipeline", "multi_source_etl"),
            _fake_node("orchestration.universal_search", "orchestration"),
            _fake_node("memory.recall", "memory"),
        ]
        ctx = oy.ResolutionContext(catalog_nodes=fake_nodes, mirrored_counts={})
        plan = oy.plan_orchestrator(spec, ctx=ctx)

        assert plan["ok"] is True, plan.get("error")
        resolved = plan["resolved"]["resolved_tools"]
        # Modules-block OPT-IN promotion + allow glob resolve all three,
        # including the code-only workflow_run once it reaches a universe.
        assert ETL_WORKFLOW_RUN in resolved
        assert ETL_RUN_PIPELINE in resolved
        assert "multi_source_etl.start_pipeline" in resolved
        assert "orchestration.universal_search" in resolved
        # The preset's allow-list is restrictive for non-named modules.
        assert "memory.recall" not in resolved

        coverage = plan["resolved"]["module_coverage"]["multi_source_etl"]
        assert coverage["tier"] == "opt-in"
        assert coverage["enabled"] is True
        assert coverage["resolved_tools"] == 3


# ---------------------------------------------------------------------------
# 3b. CHAT mode — live DB spot proof (read-only; skips when DB unavailable)
# ---------------------------------------------------------------------------


@pytest.fixture(scope="module")
def live_nodes():
    from common_lib.modules.nodes_registry import load_nodes_from_db

    nodes = load_nodes_from_db()
    if not nodes:
        pytest.skip("live node DB unavailable in this environment")
    return nodes


def _owning(node: Any) -> str:
    return oy.owning_module_from_path(getattr(node, "module", "") or "")


def _universal_search_service(node_provider):
    from common_lib.modules.integration.ports.orchestration.submodule import (
        get_orchestration_submodule,
    )

    module = get_orchestration_submodule("toolchain.universal_search")
    if module is None:
        pytest.skip("orchestration universal_search submodule unavailable via port")
    return module.UniversalSearchService(
        node_provider=node_provider,
        workflow_provider=lambda: [],
        kb_provider=lambda q, t: [],
        kg_provider=lambda q, t: [],
        skill_provider=lambda: [],
        prompt_provider=lambda: [],
        pipeline_provider=lambda: [],
        pm_ticket_filer=lambda **kw: {"id": "x"},
    )


class TestChatModeLivePilot:
    def test_live_flow20_plan_resolves_db_etl_nodes_workflow_run_stale(self, live_nodes):
        spec, _path = oy.load_orchestrator("flow20")
        plan = oy.plan_orchestrator(spec)  # live ctx: DB nodes, read-only

        assert plan["ok"] is True, plan.get("error")
        resolved = plan["resolved"]["resolved_tools"]

        db_names = {getattr(n, "name", "") for n in live_nodes if _owning(n) == "multi_source_etl"}
        # Sanity: the pre-existing ETL nodes are in the DB universe...
        assert ETL_RUN_PIPELINE in db_names
        # ...and the preset (modules block + glob) resolves them.
        assert ETL_RUN_PIPELINE in resolved
        assert "multi_source_etl.start_pipeline" in resolved
        assert "orchestration.universal_search" in resolved

        coverage = plan["resolved"]["module_coverage"]["multi_source_etl"]
        assert coverage["tier"] == "opt-in"
        assert coverage["enabled"] is True
        assert coverage["resolved_tools"] > 0

        # DB staleness, honestly branched: workflow_run is code-only until
        # a rescan (not performed here) lands it in the DB. If a future
        # rescan has landed it, the same glob must resolve it.
        if ETL_WORKFLOW_RUN not in db_names:
            assert ETL_WORKFLOW_RUN not in resolved
        else:
            assert ETL_WORKFLOW_RUN in resolved

    def test_universal_search_full_db_ranking_is_honest(self, live_nodes):
        svc = _universal_search_service(live_nodes)
        db_names = {getattr(n, "name", "") for n in live_nodes}

        top10 = svc.search(CHAT_QUERY, limit=10, source_kinds=["tool"], file_gap_ticket=False)
        ids10 = [c.get("id") for c in top10["candidates"]]
        assert len(ids10) == 10
        assert top10.get("gap_ticket") is None  # no ticket filed, no writes

        top50 = svc.search(CHAT_QUERY, limit=50, source_kinds=["tool"], file_gap_ticket=False)
        ids50 = [c.get("id") for c in top50["candidates"]]
        # Measured: run_pipeline ranks inside top-50 (rank 18) but NOT
        # top-10 over the full DB. Assert the top-50 surfacing only.
        assert ETL_RUN_PIPELINE in ids50

        if ETL_WORKFLOW_RUN not in db_names:
            # Code-only node: cannot surface from a DB-backed search.
            assert ETL_WORKFLOW_RUN not in ids10
            assert ETL_WORKFLOW_RUN not in ids50

    def test_universal_search_flow20_pruned_surfaces_run_pipeline(self, live_nodes):
        spec, _path = oy.load_orchestrator("flow20")
        allow = list(spec.tools.allow or [])
        assert "multi_source_etl.*" in allow

        pruned = [
            n
            for n in live_nodes
            if any(fnmatch.fnmatchcase(getattr(n, "name", "") or "", p) for p in allow)
        ]
        assert pruned
        assert ETL_RUN_PIPELINE in {getattr(n, "name", "") for n in pruned}

        svc = _universal_search_service(pruned)
        out = svc.search(CHAT_QUERY, limit=10, source_kinds=["tool"], file_gap_ticket=False)
        ids = [c.get("id") for c in out["candidates"]]
        # Measured rank #0 over the pruned catalog; assert surfacing in
        # top-10 rather than pinning the exact rank.
        assert ETL_RUN_PIPELINE in ids
        assert out.get("gap_ticket") is None
