"""FLOWVERIF Wave-3 — LCA limitations fix #2, verified end to end on a
tmp engine seeded with the production demo system (``sys_demo``).

Four fixes, one test class each:

1. **Pack payload gaps** — ``templates/workflows/stage_packs/lca.yaml``
   declared only ``db_id`` for the scenario and uncertainty stages, so the
   pack run never forwarded ``payload`` / ``scenario_id`` /
   ``product_system_id`` top-level into the subflows (Wave-1 GAP-4). The
   pack now declares them; :class:`TestPackWalkOnDemoSeed` walks the real
   pack (model_check → scenario → uncertainty → review) on the demo seed
   and asserts real stage outputs, not just direct-subflow results.

2. **Monte Carlo dependent parameters** — Wave-2 sampling replaced a
   sampled parameter's value per iteration but left formula-backed
   dependents (``B = f(A)``) frozen at their deterministic values.
   ``run_monte_carlo`` now re-resolves the full parameter set per
   iteration (scenario overrides + sampled values, topological order).
   :class:`TestMonteCarloDependentParameters` pins the algebra exactly:
   with ``B = 3*A`` and ``C = B + 1`` wired into the exchange formula, the
   per-iteration totals must equal ``6*A_draw + 4`` for the seeded draws.

3. **Unknown scenario override** — a bogus ``parameter_id`` was silently
   accepted at create time and silently dropped at resolve time (Wave-1
   GAP-3). All three entry points now refuse with ``LCAInvalidRequest``
   (node envelope ``lca_invalid_request``):
   :class:`TestUnknownOverrideValidation`.

4. **Sensitivity with no sensitive parameters** — ``lca.run_sensitivity_analysis``
   raised ``lca_invalid_request`` ("variables must be a non-empty mapping")
   whenever a product system flagged no parameter ``is_sensitive``, so the
   ``lca_uncertainty_sensitivity`` subflow failed its sensitivity step even
   though Monte Carlo had completed. The default selection now returns a
   structured completed empty result (``tornado: []``,
   ``parameters_evaluated: 0``, ``note``/warning ``no_sensitive_parameters``),
   mirroring ``run_monte_carlo`` with no applicable uncertainty rows.
   Unknown product systems and explicit ``parameter_names`` matching nothing
   still raise typed errors: :class:`TestSensitivityNoSensitiveParameters`.

Safety: tmp engines only, DB ports monkeypatched to the tmp engine, LCA
flags env-enabled per-test, no live LLM, no dev-DB writes, no commits.
"""

from __future__ import annotations

import asyncio
import copy
import statistics
from typing import Any

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core import models as M
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.errors import LCAInvalidRequest
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.service import (
    DEMO_SYSTEM_ID,
    LCAService,
    ensure_seed_data,
)

_LCA_ENV = {
    "LIFE_CYCLE_ASSESSMENT__ENABLED": "1",
    "LIFE_CYCLE_ASSESSMENT__SCHEMA": "1",
    "LIFE_CYCLE_ASSESSMENT__PERSISTENCE": "1",
    "LIFE_CYCLE_ASSESSMENT__INVENTORY": "1",
    "LIFE_CYCLE_ASSESSMENT__IMPACT_ASSESSMENT": "1",
    "LIFE_CYCLE_ASSESSMENT__MONTE_CARLO": "1",
    "LIFE_CYCLE_ASSESSMENT__SENSITIVITY": "1",
}


@pytest.fixture()
def lca_tmp_engine(monkeypatch: pytest.MonkeyPatch):
    """Tmp engine + production seed (incl. ``sys_demo``); ports pointed at it."""
    for key, value in _LCA_ENV.items():
        monkeypatch.setenv(key, value)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(bind=engine, tables=list(M.lca_table_objects()))
    seed_counts = ensure_seed_data(engine)
    assert seed_counts["demo_product_systems"] == 1, seed_counts

    import common_lib.modules.integration.adapters.database_adapter as adapter
    import common_lib.modules.integration.ports.data_storage.data_storage_port as dsp

    class _FakePort:
        def get_engine(self) -> Any:
            return engine

    monkeypatch.setattr(adapter, "get_db_port", lambda: _FakePort())
    monkeypatch.setattr(dsp, "get_data_storage_engine", lambda: engine)
    return engine


def _unit_ids(engine: Any) -> dict[str, str]:
    with Session(engine) as session:
        return {
            u.symbol: u.id
            for u in session.exec(select(M.LCAUnit)).all()
            if u.symbol in {"kg", "MJ"}
        }


# ──────────────────────────────────────────────────────────────────
# (1) Pack walk on the production demo seed (sys_demo)
# ──────────────────────────────────────────────────────────────────


class TestPackWalkOnDemoSeed:
    def test_pack_stages_complete_on_demo_seed(
        self, lca_tmp_engine, monkeypatch: pytest.MonkeyPatch
    ):
        """model_check → scenario → uncertainty → review, all real.

        The demo seed carries no parameters/scenario, so the test first
        creates one sensitive input parameter + a scenario overriding it
        (mirroring the Wave-1 pack setup), then starts the ``lca`` pack
        with ``{db_id, payload, scenario_id, product_system_id}``. The
        pack must forward ``payload``/``scenario_id`` into the scenario
        subflow and ``product_system_id`` into the uncertainty subflow.
        """
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            set_parameter,
        )
        from common_lib.modules.workflows.stage_runtime.service import StageRunService

        transport = set_parameter(
            {
                "name": "wave3_transport",
                "value": 100.0,
                "scope": "global",
                "is_sensitive": True,
                "sensitivity_range_min": 50.0,
                "sensitivity_range_max": 200.0,
                "is_input_parameter": True,
            }
        )
        assert "error" not in transport, transport
        scenario = LCAService().create_scenario(
            {
                "name": "wave3 demo scenario",
                "overrides": [{"parameter_id": transport["id"], "value": 250.0}],
            }
        )
        assert scenario.get("id"), scenario

        service = StageRunService()
        runs: dict[str, dict[str, Any]] = {}
        reviews: list[dict[str, Any]] = []
        monkeypatch.setattr(
            StageRunService,
            "_save",
            lambda self, rec: runs.update({rec["run_id"]: copy.deepcopy(rec)}),
        )
        monkeypatch.setattr(
            StageRunService,
            "_load",
            lambda self, run_id: copy.deepcopy(runs[run_id]),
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
                lambda messages, model: {"text": "wave3 stub brief", "error": None}
            ),
        )

        run = service.start(
            "lca",
            {
                "db_id": None,
                "payload": {
                    "name": "wave3_pack_param",
                    "value": 3.0,
                    "scope": "global",
                },
                "scenario_id": scenario["id"],
                "product_system_id": DEMO_SYSTEM_ID,
            },
        )
        run_id = run["run"]["id"]

        # Stage 1 preserved: quality gate completes with a real report.
        assert run["run"]["status"] == "awaiting_review"
        assert run["run"]["current_stage"] == "model_check"
        model_check = run["stages"][0]
        assert model_check["result"]["status"] == "completed"
        assert model_check["result"]["error"] is None
        assert model_check["result"]["outputs"].get("validation_report") is not None

        # Scenario stage: payload parameter created, override applied.
        run = service.decide(run_id, "model_check", "approved", "Reviewer", "")
        assert run["run"]["current_stage"] == "scenario"
        scenario_stage = next(s for s in run["stages"] if s["id"] == "scenario")
        assert scenario_stage["result"]["status"] == "completed", scenario_stage[
            "result"
        ]
        assert scenario_stage["result"]["error"] is None
        outputs = scenario_stage["result"]["outputs"]
        assert outputs["values"] == {
            "wave3_transport": 250.0,  # scenario override forwarded + applied
            "wave3_pack_param": 3.0,  # payload forwarded + set_parameter ran
        }
        assert outputs["resolved_parameters"] == outputs["values"]

        # Uncertainty stage: MC + sensitivity ran over sys_demo. The demo
        # exchange uncertainty normal(4, 1) at scale 2.0 gives mean ≈ 13
        # with real spread; sensitivity sees the one sensitive parameter.
        run = service.decide(run_id, "scenario", "approved", "Reviewer", "")
        assert run["run"]["current_stage"] == "uncertainty"
        uncertainty_stage = next(s for s in run["stages"] if s["id"] == "uncertainty")
        assert uncertainty_stage["result"]["status"] == "completed", uncertainty_stage[
            "result"
        ]
        assert uncertainty_stage["result"]["error"] is None
        unc_outputs = uncertainty_stage["result"]["outputs"]
        assert unc_outputs["n_iterations"] == 100
        total = unc_outputs["statistics"]["total"]
        assert total["mean"] == pytest.approx(13.0, abs=1.0)
        assert total["stdev"] > 0.5  # real sampling on the demo exchange
        assert unc_outputs["tornado"][0]["variable"] == "wave3_transport"

        # Review stage has no subflow/checkpoint: approving uncertainty
        # completes the run.
        run = service.decide(run_id, "uncertainty", "approved", "Reviewer", "")
        assert run["run"]["status"] == "completed", run["run"]


# ──────────────────────────────────────────────────────────────────
# (2) Monte Carlo dependent parameters re-resolve per iteration
# ──────────────────────────────────────────────────────────────────


def _dependent_chain_system(engine: Any) -> dict[str, str]:
    """One process; CO2 exchange amount = ``wave3_c`` where

    ``wave3_a`` (input, value 2.0) → ``wave3_b = 3 * wave3_a`` →
    ``wave3_c = wave3_b + 1``.  Scale = 10/5 = 2.0, SO2 = 1.0, so
    total = 2*C + 2 = 6*A + 4. Deterministic (A=2): B=6, C=7, total=16.
    Only ``wave3_a`` carries an uncertainty row (normal(2.0, 0.5)).
    """
    units = _unit_ids(engine)
    kg, mj = units["kg"], units["MJ"]
    svc = LCAService()

    param_a = svc.set_parameter(
        {
            "name": "wave3_a",
            "value": 2.0,
            "scope": "global",
            "is_input_parameter": True,
        }
    )
    assert param_a.get("id"), param_a
    param_b = svc.set_parameter(
        {
            "name": "wave3_b",
            "value": 6.0,  # cached last result; the formula is authoritative
            "scope": "dependent",
            "formula": "3 * wave3_a",
            "is_input_parameter": False,
        }
    )
    assert param_b.get("id"), param_b
    param_c = svc.set_parameter(
        {
            "name": "wave3_c",
            "value": 7.0,
            "scope": "dependent",
            "formula": "wave3_b + 1",
            "is_input_parameter": False,
        }
    )
    assert param_c.get("id"), param_c

    f_out = svc.create_flow({"name": "wave3 f_out", "flow_type": "product"})
    co2 = svc.create_flow({"name": "wave3 CO2", "flow_type": "elementary"})
    so2 = svc.create_flow({"name": "wave3 SO2", "flow_type": "elementary"})
    proc = svc.create_process(
        {
            "name": "wave3 p_only",
            "reference_amount": 5.0,
            "product_flow_id": f_out["id"],
        }
    )
    for payload in (
        {
            "process_id": proc["id"],
            "flow_id": f_out["id"],
            "direction": "output",
            "amount": 5.0,
            "unit_id": mj,
            "is_reference": True,
        },
        {
            "process_id": proc["id"],
            "flow_id": co2["id"],
            "direction": "output",
            "amount": 7.0,
            "unit_id": kg,
            "amount_formula": "wave3_c",
            "parameter_refs": ["wave3_c"],
        },
        {
            "process_id": proc["id"],
            "flow_id": so2["id"],
            "direction": "output",
            "amount": 1.0,
            "unit_id": kg,
        },
    ):
        created = svc.create_exchange(payload)
        assert created.get("id"), created
    system = svc.create_product_system(
        {
            "name": "wave3 dependent system",
            "reference_process_id": proc["id"],
            "reference_flow_id": f_out["id"],
            "target_flow_id": f_out["id"],
            "target_amount": 10.0,
            "functional_unit_amount": 10.0,
            "functional_unit_id": mj,
        }
    )
    assert system.get("id"), system

    with Session(engine) as session:
        session.add(
            M.LCAUncertainty(
                id="unc_wave3_a",
                distribution="normal",
                parameters=[2.0, 0.5],
                owner_type="parameter",
                owner_id=param_a["id"],
            )
        )
        session.commit()
    return {"product_system_id": system["id"], "parameter_a_id": param_a["id"]}


class TestMonteCarloDependentParameters:
    def test_dependents_vary_with_sampled_input_and_match_formula(self, lca_tmp_engine):
        """A sampled → B=3A and C=B+1 re-resolve every iteration.

        The exchange reads only ``wave3_c``; if dependents stayed frozen
        (the Wave-2 limitation), every total would be the deterministic
        16.0 with stdev 0.0 despite A sampling. Instead the totals must
        reproduce the seeded draws exactly: total_i = 6*A_i + 4. The draw
        stream is replicated with the same ``make_rng(42)`` the service
        seeds, one draw per iteration (single sampled owner).
        """
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core import (
            uncertainty as uncertainty_mod,
        )

        ids = _dependent_chain_system(lca_tmp_engine)
        svc = LCAService()

        # Deterministic resolution of the chain before any sampling.
        assert svc.resolve_parameters() == pytest.approx(
            {"wave3_a": 2.0, "wave3_b": 6.0, "wave3_c": 7.0}
        )

        result = svc.run_monte_carlo(
            ids["product_system_id"], n_iterations=200, seed=42
        )
        totals = [row["total"] for row in result["samples"]]
        total_stats = result["statistics"]["total"]

        # B (and C) vary across iterations: total = 2*C + 2, C = 3A + 1,
        # sd(A)=0.5 → stdev(total) ≈ 3.0, stdev(B) ≈ 1.5.
        assert total_stats["stdev"] > 1.5
        implied_b = [
            (t - 2.0) / 2.0 - 1.0 for t in totals
        ]  # undo C=B+1, scale 2, SO2 2
        assert statistics.pstdev(implied_b) > 0.5
        assert total_stats["mean"] == pytest.approx(16.0, abs=1.0)

        # Formula consistency, exactly: replicate the seeded draw stream.
        rng = uncertainty_mod.make_rng(42)
        expected_totals = [
            6.0 * uncertainty_mod.sample("normal", [2.0, 0.5], rng) + 4.0
            for _ in range(200)
        ]
        assert totals == pytest.approx(expected_totals)

    def test_same_seed_reproducible_with_dependents(self, lca_tmp_engine):
        ids = _dependent_chain_system(lca_tmp_engine)
        svc = LCAService()
        first = svc.run_monte_carlo(ids["product_system_id"], n_iterations=50, seed=7)
        second = svc.run_monte_carlo(ids["product_system_id"], n_iterations=50, seed=7)
        other = svc.run_monte_carlo(ids["product_system_id"], n_iterations=50, seed=8)
        assert first == second  # same seed → identical samples (SSOT §51)
        assert first["samples"] != other["samples"]


# ──────────────────────────────────────────────────────────────────
# (3) Unknown override validation
# ──────────────────────────────────────────────────────────────────


class TestUnknownOverrideValidation:
    def test_create_scenario_unknown_parameter_refused(self, lca_tmp_engine):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            create_scenario,
        )

        with Session(lca_tmp_engine) as session:
            before = len(session.exec(select(M.LCAScenario)).all())

        payload = {
            "name": "wave3 bogus override",
            "overrides": [{"parameter_id": "no-such-parameter-id", "value": 999.0}],
        }
        refused = create_scenario(payload)
        assert refused.get("error") == "lca_invalid_request", refused
        assert refused.get("status_hint") == 400, refused
        assert refused["details"]["parameter_id"] == "no-such-parameter-id", refused
        assert refused["details"]["unknown_parameter_ids"] == [
            "no-such-parameter-id"
        ], refused
        assert "id" not in refused, refused

        with pytest.raises(LCAInvalidRequest) as excinfo:
            LCAService().create_scenario(payload)
        assert excinfo.value.details["parameter_id"] == "no-such-parameter-id"

        # Refusal happens before persistence: no orphan scenario row.
        with Session(lca_tmp_engine) as session:
            after = len(session.exec(select(M.LCAScenario)).all())
        assert after == before

    def test_resolve_with_legacy_bogus_override_row_refused(self, lca_tmp_engine):
        """A bogus override row written directly (pre-validation legacy
        data) must refuse at resolve time, not be silently dropped."""
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            resolve_parameters,
            set_parameter,
        )

        known = set_parameter(
            {
                "name": "wave3_known",
                "value": 1.0,
                "scope": "global",
                "is_input_parameter": True,
            }
        )
        assert "error" not in known, known

        with Session(lca_tmp_engine) as session:
            session.add(M.LCAScenario(id="scen_wave3_bogus", name="wave3 legacy bogus"))
            session.add(
                M.LCAScenarioOverride(
                    scenario_id="scen_wave3_bogus",
                    parameter_id="no-such-parameter-id",
                    value=999.0,
                    resolved_by="scenario",
                )
            )
            session.commit()

        with pytest.raises(LCAInvalidRequest) as excinfo:
            LCAService().resolve_parameters(scenario_id="scen_wave3_bogus")
        assert excinfo.value.details["parameter_id"] == "no-such-parameter-id"

        refused = resolve_parameters(scenario_id="scen_wave3_bogus")
        assert refused.get("error") == "lca_invalid_request", refused
        assert refused["details"]["parameter_id"] == "no-such-parameter-id", refused
        assert "values" not in refused, refused

    def test_set_parameter_unknown_id_refused(self, lca_tmp_engine):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            set_parameter,
        )

        payload = {"id": "no-such-parameter-id", "name": "wave3_x", "value": 1.0}
        refused = set_parameter(payload)
        assert refused.get("error") == "lca_invalid_request", refused
        assert refused["details"]["parameter_id"] == "no-such-parameter-id", refused

        with pytest.raises(LCAInvalidRequest):
            LCAService().set_parameter(payload)

    def test_legit_parameter_scenario_flows_still_work(self, lca_tmp_engine):
        """Guard the refusal from breaking real flows: create → update by
        id → scenario override → resolve."""
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            create_scenario,
            resolve_parameters,
            set_parameter,
        )

        created = set_parameter(
            {
                "name": "wave3_legit",
                "value": 5.0,
                "scope": "global",
                "is_input_parameter": True,
            }
        )
        assert "error" not in created, created

        updated = set_parameter(
            {
                "id": created["id"],
                "name": "wave3_legit",
                "value": 6.0,
                "scope": "global",
                "is_input_parameter": True,
            }
        )
        assert "error" not in updated, updated
        assert updated["value"] == 6.0

        scenario = create_scenario(
            {
                "name": "wave3 legit scenario",
                "overrides": [{"parameter_id": created["id"], "value": 9.0}],
            }
        )
        assert "error" not in scenario and scenario.get("id"), scenario
        assert resolve_parameters()["values"]["wave3_legit"] == 6.0
        assert (
            resolve_parameters(scenario_id=scenario["id"])["values"]["wave3_legit"]
            == 9.0
        )


# ──────────────────────────────────────────────────────────────────
# (4) Sensitivity with no sensitive parameters — completed, not an error
# ──────────────────────────────────────────────────────────────────


def _run_uncertainty_sensitivity_subflow_direct(
    wf_id: str, inputs: dict[str, Any]
) -> list[dict[str, Any]]:
    """Strip sentinels and stream via ``WorkflowService`` (Wave-1 pattern)."""
    from common_lib.modules.workflows.service import WorkflowService
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )

    workflow = WorkflowRegistry().get_workflow(wf_id)
    assert workflow is not None, f"{wf_id} not discovered by WorkflowRegistry"
    assert workflow.get("category") == "subflow"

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
            inputs=inputs,
            workflow_id=f"wave3_{wf_id}",
            name=f"Wave3 {wf_id}",
        )
        return [event async for event in stream]

    return asyncio.run(_collect())


def _sens_tool_outputs(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    outputs = [
        e.get("tool_outputs") or (e.get("metadata") or {}).get("tool_outputs")
        for e in events
        if e.get("event_type") == "tool.execution.completed"
    ]
    return [o for o in outputs if isinstance(o, dict)]


class TestSensitivityNoSensitiveParameters:
    """Zero ``is_sensitive`` parameters ⇒ completed empty tornado.

    Semantics (service docstring): honest absence, mirroring
    ``run_monte_carlo`` with no applicable uncertainty rows and
    ``tornado_data({}) == []``. The pure ``sensitivity`` functions keep
    refusing an empty ``variables`` mapping; the service simply never hands
    one to them on the default path. Unknown systems / explicit unknown
    parameter names remain typed errors.
    """

    def _create_plain_parameter(self, name: str = "wave3_plain") -> dict[str, Any]:
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            set_parameter,
        )

        created = set_parameter(
            {
                "name": name,
                "value": 3.0,
                "scope": "global",
                "is_input_parameter": True,
                # is_sensitive deliberately absent (defaults False)
            }
        )
        assert "error" not in created, created
        return created

    def test_no_sensitive_parameters_service_and_node_completed_empty(
        self, lca_tmp_engine
    ):
        self._create_plain_parameter()  # parameters exist; none flagged sensitive
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            run_sensitivity_analysis,
        )

        result = LCAService().run_sensitivity(DEMO_SYSTEM_ID)
        assert "error" not in result, result
        assert result["status"] == "completed"
        assert result["tornado"] == []
        assert result["variables"] == {}
        assert result["parameters_evaluated"] == 0
        assert result["note"] == "no_sensitive_parameters"
        assert result["warnings"][0]["code"] == "no_sensitive_parameters"
        assert result["baseline"] == pytest.approx(13.0)  # demo deterministic total

        node_result = run_sensitivity_analysis(DEMO_SYSTEM_ID)
        assert "error" not in node_result, node_result
        assert node_result["tornado"] == []
        assert node_result["parameters_evaluated"] == 0
        assert node_result["note"] == "no_sensitive_parameters"
        assert node_result["baseline"] == pytest.approx(13.0)

        # monte_carlo method: same honest absence, correlations-shaped.
        mc_result = LCAService().run_sensitivity(DEMO_SYSTEM_ID, method="monte_carlo")
        assert "error" not in mc_result, mc_result
        assert mc_result["tornado"] == []
        assert mc_result["correlations"] == {}
        assert mc_result["parameters_evaluated"] == 0
        assert mc_result["note"] == "no_sensitive_parameters"

    def test_no_sensitive_parameters_subflow_direct_completes(self, lca_tmp_engine):
        """``lca_uncertainty_sensitivity`` chained after Monte Carlo must not
        fail its sensitivity step when nothing is flagged sensitive."""
        self._create_plain_parameter()
        events = _run_uncertainty_sensitivity_subflow_direct(
            "lca_uncertainty_sensitivity",
            {"product_system_id": DEMO_SYSTEM_ID},
        )

        event_types = [e.get("event_type") for e in events]
        assert "workflow.completed" in event_types
        assert "workflow.failed" not in event_types

        outputs = _sens_tool_outputs(events)
        mc_out = next(o for o in outputs if "statistics" in o)
        assert "error" not in mc_out, mc_out
        assert mc_out["n_iterations"] == 100
        assert mc_out["statistics"]["total"]["mean"] == pytest.approx(13.0, abs=1.0)

        sens_out = next(o for o in outputs if "tornado" in o)
        assert "error" not in sens_out, sens_out
        assert sens_out["tornado"] == []
        assert sens_out["parameters_evaluated"] == 0
        assert sens_out["note"] == "no_sensitive_parameters"

    def test_with_sensitive_parameter_tornado_unchanged(self, lca_tmp_engine):
        """Flagging one parameter restores the pre-fix tornado path exactly:
        default selection = sensitive parameters only."""
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            run_sensitivity_analysis,
            set_parameter,
        )

        self._create_plain_parameter()
        sensitive = set_parameter(
            {
                "name": "wave3_sens_transport",
                "value": 100.0,
                "scope": "global",
                "is_sensitive": True,
                "sensitivity_range_min": 50.0,
                "sensitivity_range_max": 200.0,
                "is_input_parameter": True,
            }
        )
        assert "error" not in sensitive, sensitive

        result = run_sensitivity_analysis(DEMO_SYSTEM_ID, n_points=5)
        assert "error" not in result, result
        assert result["baseline"] == pytest.approx(13.0)
        assert set(result["variables"]) == {"wave3_sens_transport"}
        assert result["tornado"][0]["variable"] == "wave3_sens_transport"
        # Unwired to any exchange formula, so it moves nothing — the row is
        # still reported (pre-fix behaviour), not dropped.
        assert result["tornado"][0]["delta"] == pytest.approx(0.0)

        # Explicitly naming the non-sensitive parameter still analyses it.
        explicit = run_sensitivity_analysis(
            DEMO_SYSTEM_ID,
            parameter_names=["wave3_plain"],
            n_points=5,
        )
        assert "error" not in explicit, explicit
        assert explicit["tornado"][0]["variable"] == "wave3_plain"

    def test_unknown_product_system_still_errors(self, lca_tmp_engine):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.errors import (
            LCAUnknownEntity,
        )
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            run_sensitivity_analysis,
        )

        with pytest.raises(LCAUnknownEntity) as excinfo:
            LCAService().run_sensitivity("no-such-product-system")
        assert excinfo.value.code == "lca_unknown_entity"

        node_result = run_sensitivity_analysis("no-such-product-system")
        assert node_result.get("error") == "lca_unknown_entity", node_result
        assert "tornado" not in node_result, node_result

    def test_explicit_unknown_parameter_names_still_invalid(self, lca_tmp_engine):
        """Naming parameters that do not exist is a typo'd request, not an
        honest absence — the typed refusal is kept (cf. Wave-3 overrides)."""
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            run_sensitivity_analysis,
        )

        with pytest.raises(LCAInvalidRequest) as excinfo:
            LCAService().run_sensitivity(
                DEMO_SYSTEM_ID, parameter_names=["nope_not_a_parameter"]
            )
        assert excinfo.value.code == "lca_invalid_request"
        assert excinfo.value.details["unknown_parameter_names"] == [
            "nope_not_a_parameter"
        ]

        node_result = run_sensitivity_analysis(
            DEMO_SYSTEM_ID, parameter_names=["nope_not_a_parameter"]
        )
        assert node_result.get("error") == "lca_invalid_request", node_result
        assert node_result["details"]["unknown_parameter_names"] == [
            "nope_not_a_parameter"
        ]
        assert "tornado" not in node_result, node_result
