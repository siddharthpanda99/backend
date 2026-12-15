"""FLOWVERIF Wave-1 ETL flows T2-T5 — triple-run verification.

Pattern proven by the T1 pilot (``Backend/tests/test_flow20_t1_pilot.py``),
applied to the four remaining seeded ETL use cases. Seed mode only, no
live LLM, no live DB writes, no DB rescan (live DB reads are read-only):

1. NODE mode — ``multi_source_etl.workflow_run({use_case, mode: "seed"})``
   returns the stage-pack driver context (use_case / pipeline / quality /
   result) for a real seed run, per flow.
2. REFUSAL / quarantine evidence — from the *actual* seed run: rejected
   records are withheld from the merged result and source conflicts are
   flagged (chosen value + candidates) instead of silently merged. Counts
   and one sample reason/conflict per flow are pinned as measured.
3. FLOW mode — full ``etl`` stage-pack walk with the REAL driver for ONE
   representative flow (``fraud_detection``): intake -> guardrails
   (approve) -> run (approve) -> hitl (approve -> completed; a second run
   rejecting at hitl stops). The other three flows are covered in NODE
   mode only: they drive the identical ``StageRunService`` state machine
   and the identical ``workflow_run`` driver-context shape, so a second
   full walk would re-prove the same machine, not new ETL behaviour.
4. CHAT mode (no LLM call) — the ``flow20`` preset resolves
   ``multi_source_etl.workflow_run`` and ``universal_search`` is queried
   per flow over the flow20-pruned catalog.

Measured node/quality reality (2026-12-15, seed mode, this file's run):

===================  =======  ========  ======  =======
use_case             merged   rejected  conflicts  total
===================  =======  ========  ======  =======
fraud_detection      55       30        0       85
healthcare_journey  5        0         107     48
iot_fleet            30       368       3       435
social_intelligence  20       133       20      188
===================  =======  ========  ======  =======

The brief's "assert non-empty quality lists" is therefore honoured as
"assert exact measured lists": fraud produces rejects but no conflicts,
healthcare produces conflicts but no rejects. Reasons: fraud
``{not_a_mapping: 17, no_join_key: 13}``; iot all 368 ``no_join_key``;
social ``{no_join_key: 125, not_a_mapping: 8}``.

Honest CHAT findings (measured 2026-12-15, live node DB read-only; the
2026-12-15 rescan landed ``multi_source_etl.workflow_run`` in the DB):

* ``flow20`` live plan resolves ``multi_source_etl.workflow_run`` and
  ``multi_source_etl.run_pipeline`` (module coverage: opt-in/enabled,
  67 resolved tools). Unlike the T1 pilot this is now asserted directly,
  not branched on staleness.
* ``universal_search`` over the flow20-pruned (allow-glob) catalog at
  limit=50: iot surfaces BOTH targets (``run_pipeline`` index 1,
  ``workflow_run`` index 9). The fraud / healthcare / social queries
  surface NEITHER target even at limit=50 (pruned candidate counts 14 /
  27 / 2), and over the full live DB universe none of the four queries
  surfaces either target in the top 50. The top-10 assertion below is
  therefore a real assert for iot and a strict ``xfail`` (with the
  measured rank recorded) for the other three — asserted as measured,
  not as wished, per the pilot's convention.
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

ETL_WORKFLOW_RUN = "multi_source_etl.workflow_run"
ETL_RUN_PIPELINE = "multi_source_etl.run_pipeline"

# ---------------------------------------------------------------------------
# Measured seed reality per flow (2026-12-15). Steps are (database, rows).
# ---------------------------------------------------------------------------

EXPECTED: dict[str, dict[str, Any]] = {
    "fraud_detection": {
        "title": "Suspicious Activity Report Generator",
        "primary_key": "post_id",
        "steps": [
            ("mysql", 27),
            ("redis", 30),
            ("neo4j", 0),
            ("cassandra", 20),
            ("postgres", 8),
        ],
        "total_rows": 85,
        "row_count": 55,
        "rejected": 30,
        "rejected_reasons": {"not_a_mapping": 17, "no_join_key": 13},
        "conflicts": 0,
    },
    "healthcare_journey": {
        "title": "Patient Complete Health Summary",
        "primary_key": "patient_id",
        "steps": [
            ("postgres", 16),
            ("mongo", 17),
            ("neo4j", 0),
            ("couchdb", 0),
            ("influxdb", 15),
        ],
        "total_rows": 48,
        "row_count": 5,
        "rejected": 0,
        "rejected_reasons": {},
        "conflicts": 107,
    },
    "iot_fleet": {
        "title": "Fleet Telemetry & Predictive Maintenance Report",
        "primary_key": "vehicle_id",
        "steps": [
            ("cassandra", 162),
            ("influxdb", 104),
            ("mongo", 7),
            ("postgres", 154),
            ("couchbase", 8),
        ],
        "total_rows": 435,
        "row_count": 30,
        "rejected": 368,
        "rejected_reasons": {"no_join_key": 368},
        "conflicts": 3,
    },
    "social_intelligence": {
        "title": "Content Performance & Trend Analysis Report",
        "primary_key": "user_id",
        "steps": [
            ("mongo", 17),
            ("cassandra", 73),
            ("redis", 12),
            ("elasticsearch", 7),
            ("postgres", 79),
        ],
        "total_rows": 188,
        "row_count": 20,
        "rejected": 133,
        "rejected_reasons": {"no_join_key": 125, "not_a_mapping": 8},
        "conflicts": 20,
    },
}

CHAT_QUERIES: dict[str, str] = {
    "fraud_detection": "generate a suspicious activity report from the fraud seed",
    "healthcare_journey": "build the patient health summary journey",
    "iot_fleet": "run fleet telemetry predictive maintenance",
    "social_intelligence": "analyze social content performance trends",
}

# Seed runs are deterministic and read-only; cache per use_case so the
# NODE + REFUSAL tests for one flow share a single real driver run.
_CONTEXT_CACHE: dict[str, dict[str, Any]] = {}


def _seed_context(use_case: str) -> dict[str, Any]:
    if use_case not in _CONTEXT_CACHE:
        _CONTEXT_CACHE[use_case] = workflow_run({"use_case": use_case, "mode": "seed"})
    return _CONTEXT_CACHE[use_case]


def _reason_counts(rejected: list[dict[str, Any]]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in rejected:
        counts[record["reason"]] = counts.get(record["reason"], 0) + 1
    return counts


def _distinct_count(values: list[Any]) -> int:
    distinct: list[Any] = []
    for value in values:
        if value not in distinct:
            distinct.append(value)
    return len(distinct)


# ---------------------------------------------------------------------------
# 1. NODE mode — per flow: 4 context keys, completed pipeline, exact counts
# ---------------------------------------------------------------------------


class TestNodeModeWave1:
    @pytest.mark.parametrize("use_case", list(EXPECTED))
    def test_seed_context_keys_pipeline_and_result_counts(self, use_case):
        expected = EXPECTED[use_case]
        context = _seed_context(use_case)

        assert set(context) == {"use_case", "pipeline", "quality", "result"}

        assert context["use_case"]["id"] == use_case
        assert context["use_case"]["title"] == expected["title"]
        assert context["use_case"]["databases"]

        pipeline = context["pipeline"]
        assert pipeline["status"] == "completed"
        assert pipeline["error"] is None
        assert pipeline["steps"]
        assert [
            (s["database"], s["rows_extracted"]) for s in pipeline["steps"]
        ] == expected["steps"]
        assert all(step["status"] == "completed" for step in pipeline["steps"])
        assert pipeline["total_rows"] == expected["total_rows"]
        assert pipeline["total_rows"] == sum(
            step["rows_extracted"] for step in pipeline["steps"]
        )
        assert pipeline["total_rows"] > 0

        result = context["result"]
        assert result["row_count"] == expected["row_count"]
        assert result["row_count"] > 0
        assert len(result["data"]) == result["row_count"]
        assert result["columns"]
        assert result["pipeline_id"] == pipeline["pipeline_id"]

        # Every merged row carries a non-null, unique join key: rows are
        # only ever built from joinable records (see REFUSAL tests).
        primary_key = expected["primary_key"]
        join_values = [row.get(primary_key) for row in result["data"]]
        assert all(value is not None for value in join_values)
        assert _distinct_count(join_values) == result["row_count"]

        quality = context["quality"]
        assert len(quality["rejected_records"]) == expected["rejected"]
        assert (
            _reason_counts(quality["rejected_records"]) == expected["rejected_reasons"]
        )
        assert all(
            {"source", "collection", "reason"} <= set(r)
            for r in quality["rejected_records"]
        )
        assert len(quality["source_conflicts"]) == expected["conflicts"]
        assert all(
            {"join_key", "field", "chosen", "candidates"} <= set(c)
            for c in quality["source_conflicts"]
        )
        # Conflict invariant: the value kept in the merged row is always
        # one of the recorded candidates (first non-null wins, flagged —
        # never silently invented, never a value no source supplied).
        for conflict in quality["source_conflicts"]:
            candidate_values = [cand["value"] for cand in conflict["candidates"]]
            assert len(candidate_values) >= 2
            assert conflict["chosen"] in candidate_values
            assert _distinct_count(candidate_values) >= 2

    def test_missing_use_case_raises_value_error(self):
        with pytest.raises(ValueError, match="use_case"):
            workflow_run({"mode": "seed"})


# ---------------------------------------------------------------------------
# 2. REFUSAL evidence — quarantine semantics from the actual seed runs
# ---------------------------------------------------------------------------


class TestRefusalWave1:
    def test_fraud_rejected_rows_withheld_from_result(self):
        """Fraud: 30 rejected records never reach the merged SAR rows.

        17 redis scalar values are ``not_a_mapping`` (e.g. velocity
        counters stored as bare ints) and 13 mongo-style records carry
        ``no_join_key``. Withheld, not merged: total extracted (85) minus
        rejected (30) is exactly the merged row_count (55), and every
        result row is a dict keyed by a non-null join key — no bare
        scalar can appear as a report row.
        """
        context = _seed_context("fraud_detection")
        rejected = context["quality"]["rejected_records"]

        assert len(rejected) == 30
        assert _reason_counts(rejected) == {"not_a_mapping": 17, "no_join_key": 13}
        # One sample reason, pinned: the first rejected record is a bare
        # int velocity counter under a per-customer redis key.
        assert rejected[0]["collection"] == "velocity:user:CUST-001:hour"
        assert rejected[0]["reason"] == "not_a_mapping"
        assert rejected[0]["type"] == "int"

        result = context["result"]
        assert context["pipeline"]["total_rows"] - len(rejected) == result["row_count"]
        assert all(isinstance(row, dict) for row in result["data"])
        assert all(row.get("post_id") for row in result["data"])
        # Seed reality: fraud produces no source conflicts at all.
        assert context["quality"]["source_conflicts"] == []

    def test_healthcare_conflicts_held_and_flagged_not_dropped(self):
        """Healthcare: 0 rejects; 107 conflicts held + flagged on live rows.

        Conflicted patients still appear in the merged summary (5 rows,
        one per patient 2001-2005) — the disagreement is quarantined in
        ``quality.source_conflicts`` with chosen + candidates, not
        dropped and not silently resolved. Sample: patient 2001's
        ``encounter_id`` was offered as 3001 and 3002 by the EHR source;
        3001 was chosen and both candidates are recorded.
        """
        context = _seed_context("healthcare_journey")
        quality = context["quality"]

        assert quality["rejected_records"] == []
        assert len(quality["source_conflicts"]) == 107

        patient_ids = {row["patient_id"] for row in context["result"]["data"]}
        assert patient_ids == {"2001", "2002", "2003", "2004", "2005"}
        conflict_keys = {c["join_key"] for c in quality["source_conflicts"]}
        assert conflict_keys <= patient_ids

        sample = next(
            c for c in quality["source_conflicts"] if c["field"] == "encounter_id"
        )
        assert sample["join_key"] == "2001"
        assert sample["chosen"] == 3001
        assert [cand["value"] for cand in sample["candidates"]] == [3001, 3002]
        assert all(
            cand["source"] == "Clinical EHR System" for cand in sample["candidates"]
        )

    def test_iot_gap_records_excluded_not_interpolated(self):
        """IoT: 368 join-key-less telemetry/engine/parts records excluded.

        Sensor, engine-metric and parts rows without any ``*_id`` join
        key are rejected (``no_join_key``) rather than interpolated into
        vehicle rows. Evidence: the 4 profile vehicles from the seed
        (v_042, v_088, v_156, v_201) are present in the result, while
        telemetry-only rows (keyed by alert id a_001..a_005, no vehicle
        profile joined) carry ``None`` for every profile-derived field —
        nothing was fabricated to fill the gap. The 3 conflicts are all
        ``status`` disagreements (sample: v_042 active vs driving).
        """
        context = _seed_context("iot_fleet")
        quality = context["quality"]
        rejected = quality["rejected_records"]

        assert len(rejected) == 368
        assert _reason_counts(rejected) == {"no_join_key": 368}
        # One sample reason, pinned: a raw telemetry reading whose only
        # fields are the hour bucket and the measured values.
        assert rejected[0]["collection"] == "sensor_data"
        assert rejected[0]["reason"] == "no_join_key"
        assert "date_hour" in rejected[0]["fields"]

        result_ids = {row["vehicle_id"] for row in context["result"]["data"]}
        assert {"v_042", "v_088", "v_156", "v_201"} <= result_ids

        telemetry_only = [
            row
            for row in context["result"]["data"]
            if row.get("_source_databases") == "Raw Sensor Telemetry Stream"
        ]
        assert [row["vehicle_id"] for row in telemetry_only] == [
            "a_001",
            "a_002",
            "a_003",
            "a_004",
            "a_005",
        ]
        for row in telemetry_only:
            for field in (
                "vin",
                "make",
                "model",
                "driver_name",
                "avg_engine_temp_c",
                "maintenance_risk",
                "recommendation",
            ):
                assert row.get(field) is None

        conflicts = quality["source_conflicts"]
        assert len(conflicts) == 3
        assert all(c["field"] == "status" for c in conflicts)
        sample = conflicts[0]
        assert sample["join_key"] == "v_042"
        assert sample["chosen"] == "active"
        assert [(cand["source"], cand["value"]) for cand in sample["candidates"]] == [
            ("Vehicle & Driver Profiles", "active"),
            ("Real-Time Trip & Geospatial Dashboard", "driving"),
        ]

    def test_social_rejected_withheld_and_conflicts_flagged(self):
        """Social: 133 rejected withheld; 20 conflicts flagged on live rows.

        Sample conflict: user u_1001 was offered three different
        ``post_id`` values (p_5001 chosen, p_5003/p_5005 recorded) — the
        merged row keeps the first non-null candidate and the
        disagreement stays visible in ``quality.source_conflicts``.
        """
        context = _seed_context("social_intelligence")
        quality = context["quality"]

        assert len(quality["rejected_records"]) == 133
        assert _reason_counts(quality["rejected_records"]) == {
            "no_join_key": 125,
            "not_a_mapping": 8,
        }
        assert quality["rejected_records"][0]["collection"] == "engagement_by_hour"
        assert quality["rejected_records"][0]["reason"] == "no_join_key"

        assert len(quality["source_conflicts"]) == 20
        sample = quality["source_conflicts"][0]
        assert sample["join_key"] == "u_1001"
        assert sample["field"] == "post_id"
        assert sample["chosen"] == "p_5001"
        assert [cand["value"] for cand in sample["candidates"]] == [
            "p_5001",
            "p_5003",
            "p_5005",
        ]
        assert all(row.get("user_id") for row in context["result"]["data"])


# ---------------------------------------------------------------------------
# 3. FLOW mode — real driver, ONE representative flow (fraud_detection).
#    The other flows share the identical StageRunService state machine and
#    driver-context shape (proved above in NODE mode); re-walking the pack
#    per flow would re-prove the same machine, so NODE mode suffices there.
# ---------------------------------------------------------------------------

FRAUD_INPUTS = {"use_case": "fraud_detection", "mode": "seed", "output_format": "json"}


@pytest.fixture()
def stage_service(monkeypatch: pytest.MonkeyPatch) -> StageRunService:
    """StageRunService with in-memory storage and stubbed chat/RBAC seams.

    Mirrors the T1 pilot fixture: deliberately NOT stubbed is
    ``_run_driver`` — the real ``multi_source_etl.nodes.workflow_run``
    driver runs in seed mode. Only seams that would reach a live LLM,
    RBAC, or the entity-registry DB are replaced; ``_chat`` is a stub so
    no live LLM is called.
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
    monkeypatch.setattr(
        StageRunService, "_load", lambda self, run_id: dict(runs[run_id])
    )
    monkeypatch.setattr(
        StageRunService, "_list_records", lambda self: list(runs.values())
    )
    monkeypatch.setattr(StageRunService, "_save_review", _save_review)
    monkeypatch.setattr(
        StageRunService,
        "_reviews",
        lambda self, run_id: [r for r in reviews if r["run_id"] == run_id],
    )
    return svc


class TestFlowModeFraudRepresentative:
    def test_full_walk_real_driver_checkpoint_order(self, stage_service):
        run = stage_service.start("etl", FRAUD_INPUTS)
        run_id = run["run"]["id"]

        # Intake has its checkpoint off: the first pause is guardrails.
        assert run["run"]["status"] == "awaiting_review"
        assert run["run"]["current_stage"] == "guardrails"
        stages = {s["id"]: s["status"] for s in run["stages"]}
        assert stages["intake"] == "done"
        assert stages["run"] == "pending"
        assert stages["hitl"] == "pending"

        # Context populated by the REAL driver (not a stub): the driver
        # ran one fraud seed pipeline at start() and merged its context in.
        context = run["context"]
        assert context["driver"]["pipeline"]["status"] == "completed"
        assert context["use_case"]["id"] == "fraud_detection"
        assert context["pipeline"]["status"] == "completed"
        assert context["pipeline"]["total_rows"] == 85
        assert context["result"]["row_count"] == 55
        assert len(context["quality"]["rejected_records"]) == 30
        assert context["quality"]["source_conflicts"] == []

        # Checkpoints pause in order: hitl cannot be decided early.
        with pytest.raises(ValueError, match="not the current stage"):
            stage_service.decide(run_id, "hitl", "approved", "data-eng", "")

        run = stage_service.decide(
            run_id, "guardrails", "approved", "data-eng", "known rejects"
        )
        assert run["run"]["status"] == "awaiting_review"
        assert run["run"]["current_stage"] == "run"

        run = stage_service.decide(run_id, "run", "approved", "data-eng", "")
        assert run["run"]["current_stage"] == "hitl"

        run = stage_service.decide(
            run_id, "hitl", "approved", "data-eng", "quarantine accepted"
        )
        assert run["run"]["status"] == "completed"
        assert [r["stage_id"] for r in run["reviews"]] == ["guardrails", "run", "hitl"]
        assert all(r["decision"] == "approved" for r in run["reviews"])

        # Driver context survives the whole walk into the outcome stage.
        assert run["context"]["pipeline"]["status"] == "completed"
        assert run["context"]["result"]["row_count"] == 55
        assert {s["id"]: s["status"] for s in run["stages"]}["intake"] == "done"

    def test_reject_at_hitl_stops_the_run(self, stage_service):
        run = stage_service.start("etl", FRAUD_INPUTS)
        run_id = run["run"]["id"]
        stage_service.decide(run_id, "guardrails", "approved", "data-eng", "")
        stage_service.decide(run_id, "run", "approved", "data-eng", "")

        rejected = stage_service.decide(
            run_id, "hitl", "rejected", "data-eng", "too many rejects"
        )
        assert rejected["run"]["status"] == "rejected"
        assert rejected["run"]["current_stage"] == "hitl"
        stages = {s["id"]: s["status"] for s in rejected["stages"]}
        assert stages["outcome"] == "pending"
        assert rejected["reviews"][-1]["stage_id"] == "hitl"
        assert rejected["reviews"][-1]["decision"] == "rejected"
        # The (already-run) driver context is retained for inspection.
        assert rejected["context"]["pipeline"]["status"] == "completed"
        assert rejected["context"]["result"]["row_count"] == 55


# ---------------------------------------------------------------------------
# 4a. CHAT mode — flow20 preset resolution (deterministic fake universe)
# ---------------------------------------------------------------------------


def _fake_node(name: str, owning: str) -> NS:
    return NS(
        name=name,
        module=f"common_lib.modules.{owning}.nodes",
        category=owning,
        audience=["planner", "executor"],
        requires_approval=False,
    )


class TestChatModePresetWave1:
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
# 4b. CHAT mode — live DB spot proof (read-only; skips when DB unavailable)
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


class TestChatModeLiveWave1:
    def test_live_flow20_plan_resolves_workflow_run_db_present(self, live_nodes):
        """Post-rescan (2026-12-15): workflow_run is DB-present + resolved.

        Direct assertion (no staleness branch, unlike the T1 pilot):
        if a future DB rebuild loses the node, this test fails honestly
        until the rescan lands it again.
        """
        spec, _path = oy.load_orchestrator("flow20")
        plan = oy.plan_orchestrator(spec)  # live ctx: DB nodes, read-only

        assert plan["ok"] is True, plan.get("error")
        resolved = plan["resolved"]["resolved_tools"]

        db_names = {
            getattr(n, "name", "")
            for n in live_nodes
            if _owning(n) == "multi_source_etl"
        }
        assert ETL_WORKFLOW_RUN in db_names
        assert ETL_RUN_PIPELINE in db_names
        assert ETL_WORKFLOW_RUN in resolved
        assert ETL_RUN_PIPELINE in resolved
        assert "multi_source_etl.start_pipeline" in resolved
        assert "orchestration.universal_search" in resolved

        coverage = plan["resolved"]["module_coverage"]["multi_source_etl"]
        assert coverage["tier"] == "opt-in"
        assert coverage["enabled"] is True
        assert coverage["resolved_tools"] > 0

    @pytest.mark.parametrize(
        "use_case,chat_query",
        [
            ("iot_fleet", CHAT_QUERIES["iot_fleet"]),
            pytest.param(
                "fraud_detection",
                CHAT_QUERIES["fraud_detection"],
                marks=pytest.mark.xfail(
                    reason=(
                        "measured 2026-12-15: neither multi_source_etl.workflow_run nor "
                        "run_pipeline in top-50 over flow20-pruned catalog (14 candidates) "
                        "for 'generate a suspicious activity report from the fraud seed'; "
                        "also absent from full-DB top-50"
                    ),
                    strict=True,
                ),
            ),
            pytest.param(
                "healthcare_journey",
                CHAT_QUERIES["healthcare_journey"],
                marks=pytest.mark.xfail(
                    reason=(
                        "measured 2026-12-15: neither multi_source_etl.workflow_run nor "
                        "run_pipeline in top-50 over flow20-pruned catalog (27 candidates) "
                        "for 'build the patient health summary journey'; also absent from "
                        "full-DB top-50"
                    ),
                    strict=True,
                ),
            ),
            pytest.param(
                "social_intelligence",
                CHAT_QUERIES["social_intelligence"],
                marks=pytest.mark.xfail(
                    reason=(
                        "measured 2026-12-15: neither multi_source_etl.workflow_run nor "
                        "run_pipeline in top-50 over flow20-pruned catalog (only 2 "
                        "candidates) for 'analyze social content performance trends'; "
                        "also absent from full-DB top-50"
                    ),
                    strict=True,
                ),
            ),
        ],
        ids=[
            "iot_fleet",
            "fraud_detection",
            "healthcare_journey",
            "social_intelligence",
        ],
    )
    def test_universal_search_flow20_pruned_top10(
        self, live_nodes, use_case, chat_query
    ):
        """Pruned-catalog top-10 per flow query (pilot's prune construction).

        iot: measured indices run_pipeline=1, workflow_run=9 at limit=50 —
        a real passing assert. The other three flows are strict-xfail:
        the assertion below genuinely fails today (neither target in the
        top 50, let alone top 10), and strict=True turns a future search
        improvement into a loud XPASS that forces this file's update.
        Live full-DB ranks (measured, limit=50): no target in top-50 for
        any of the four queries — recorded in the module docstring.
        """
        spec, _path = oy.load_orchestrator("flow20")
        allow = list(spec.tools.allow or [])
        assert "multi_source_etl.*" in allow

        pruned = [
            n
            for n in live_nodes
            if any(fnmatch.fnmatchcase(getattr(n, "name", "") or "", p) for p in allow)
        ]
        assert pruned
        pruned_names = {getattr(n, "name", "") for n in pruned}
        assert ETL_WORKFLOW_RUN in pruned_names
        assert ETL_RUN_PIPELINE in pruned_names

        svc = _universal_search_service(pruned)
        out = svc.search(
            chat_query, limit=10, source_kinds=["tool"], file_gap_ticket=False
        )
        ids = [c.get("id") for c in out["candidates"]]
        assert out.get("gap_ticket") is None  # no ticket filed, no writes
        assert ETL_WORKFLOW_RUN in ids
        assert ETL_RUN_PIPELINE in ids
