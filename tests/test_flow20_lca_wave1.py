"""FLOWVERIF Wave-1 — LCA flows L3 (``lca_parameter_scenario``) + L4
(``lca_uncertainty_montecarlo`` / ``lca_uncertainty_sensitivity``) verification.

Each flow is exercised NODE / FLOW / CHAT style, following the L1 pilot
(``Backend/tests/test_flow20_l1_pilot.py``): tmp StaticPool engine, DB ports
monkeypatched to it, LCA flags env-enabled per-test, no live LLM, no dev-DB
writes, no commits.

**Demo system construction:** built IN-TEST through the real ``lca.*`` nodes
(``create_flow`` / ``create_process`` / ``create_exchange`` /
``create_product_system`` / ``apply_links`` / ``set_parameter`` /
``create_scenario``) following the golden 2-process chain in
``life_cycle_assessment/tests/test_inventory.py`` (p_metal → p_elec,
functional unit 10 MJ of f_elec). There is no production ``ensure_seed`` demo
product system yet (that is Wave-2); this test-local construction is the
pilot evidence for Wave-1.

Honest gaps pinned by these tests (verified by probes, 2026-12-15):

1. **Loader truncation (FIXED in Wave-2).** ``repository.product_system``
   used to walk links ``from → to`` starting at the reference process, but
   links are documented (models/graph/auto_link) as supplier → consumer
   ("from supplies to"), so the upstream process was never loaded as a
   scaling node (scaling 0.0, orphan f_metal input, total 10.0 instead of
   the golden 13.0). Wave-2 walks edges backwards (to → from) from the
   reference; the expectations below were updated 10.0 → 13.0 (CO2 8→10,
   SO2 2→3, no orphan/disconnected warnings) — see the Wave-2 report's
   changed-expectations list.

2. **Monte Carlo does not sample (FIXED in Wave-2 for declared rows).**
   ``LCAService.run_monte_carlo`` now draws from applicable
   ``lca_uncertainty`` rows per iteration. This pilot's demo system declares
   none, so its samples remain the deterministic total — now 13.0, stdev
   0.0, for any seed (absence of metadata, not absence of sampling). Real
   sampling is pinned in ``test_flow20_lca_wave2.py``.

3. **Unknown scenario override is refused (FIXED in Wave-3).** Creating a
   scenario with a bogus ``parameter_id`` now raises ``LCAInvalidRequest``
   at create time (before anything is persisted), resolving a scenario
   carrying a bogus override row raises the same, and updating a parameter
   by an unknown ``id`` is refused too — the node envelope is
   ``lca_invalid_request`` throughout. The Wave-3 tests pin all three
   points; the pin below was flipped accordingly.

4. **Pack stage payload gaps (FIXED in Wave-3).** The ``lca`` stage pack
   now declares ``payload`` + ``scenario_id`` for the scenario stage and
   ``product_system_id`` for the uncertainty stage, so a pack run forwards
   the run inputs top-level into the subflows (the runtime's ``payload``
   fallback only fires when no explicit payload is declared). All three
   subflow stages complete with real outputs; the pack walk below asserts
   that, and Wave-3 re-verifies it on the production demo seed.

5. ``_flag_name`` bool bug (FIXED in this wave, minimal). ``nodes/_common.py``
   mapped capabilities to ``FLAGS[key]`` — a bool — instead of the dotted
   flag path, so every ``inventory`` / ``monte_carlo`` / ``sensitivity``
   gated wrapper crashed with ``AttributeError`` before its error envelope.
   Fixed to return the dotted path strings; L4 cannot run without it.
   L1/L3 ("enabled"-gated) nodes were unaffected (short-circuit).
"""

from __future__ import annotations

import ast
import asyncio
import copy
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core import models as M
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.errors import LCAInvalidRequest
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
    "LIFE_CYCLE_ASSESSMENT__MONTE_CARLO": "1",
    "LIFE_CYCLE_ASSESSMENT__SENSITIVITY": "1",
}


@pytest.fixture()
def lca_tmp_engine(monkeypatch: pytest.MonkeyPatch):
    """Tmp SQLite engine with LCA tables + seed data; DB ports pointed at it.

    Same pattern as the L1 pilot: only the scoped LCA tables are created
    (``SQLModel.metadata`` holds the whole platform's tables), and the two
    port patches keep the session-less ``@node`` wrappers off the dev DB.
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


def _unit_ids_by_symbol(engine: Any) -> dict[str, str]:
    with Session(engine) as session:
        return {
            u.symbol: u.id
            for u in session.exec(select(M.LCAUnit)).all()
            if u.symbol in {"kg", "MJ"}
        }


@pytest.fixture()
def demo_system(lca_tmp_engine):
    """Golden 2-process chain + parameters + scenario, built via ``lca.*`` nodes.

    Chain (mirrors ``test_inventory.py`` golden numbers, functional unit
    10 MJ of f_elec)::

        p_metal: 2 kg f_metal out -> 1 kg CO2 + 0.5 kg SO2
        p_elec:  2 kg f_metal in, 5 MJ f_elec out -> CO2 via the
                 ``elec_co2_per_unit`` parameter formula, 1 kg SO2

    Only p_elec's f_elec output carries ``is_reference`` (the graph anchor
    inference refuses to choose between multiple claimants). The
    p_elec CO2 exchange carries ``amount_formula`` + ``parameter_refs`` so
    sensitivity analysis actually moves a number. The provider link uses
    the documented supplier → consumer direction (Wave-2: the loader walks
    it upstream correctly, yielding the golden 13.0 total).
    """
    from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
        create_scenario,
        set_parameter,
    )
    from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.model_nodes import (
        apply_links,
        create_exchange,
        create_flow,
        create_process,
        create_product_system,
    )

    units = _unit_ids_by_symbol(lca_tmp_engine)
    kg, mj = units["kg"], units["MJ"]

    transport = set_parameter(
        {
            "name": "transport_distance",
            "value": 100.0,
            "scope": "global",
            "is_sensitive": True,
            "sensitivity_range_min": 50.0,
            "sensitivity_range_max": 200.0,
            "is_input_parameter": True,
        }
    )
    assert "error" not in transport, transport
    elec_co2 = set_parameter(
        {
            "name": "elec_co2_per_unit",
            "value": 4.0,
            "scope": "global",
            "is_sensitive": True,
            "sensitivity_range_min": 2.0,
            "sensitivity_range_max": 6.0,
            "is_input_parameter": True,
        }
    )
    assert "error" not in elec_co2, elec_co2

    scenario = create_scenario(
        {
            "name": "wave1 long haul",
            "overrides": [{"parameter_id": transport["id"], "value": 250.0}],
        }
    )
    assert "error" not in scenario, scenario

    f_metal = create_flow({"name": "wave1 f_metal", "flow_type": "product"})
    f_elec = create_flow({"name": "wave1 f_elec", "flow_type": "product"})
    co2 = create_flow({"name": "wave1 CO2", "flow_type": "elementary"})
    so2 = create_flow({"name": "wave1 SO2", "flow_type": "elementary"})
    for flow in (f_metal, f_elec, co2, so2):
        assert "error" not in flow and flow.get("id"), flow

    p_metal = create_process(
        {
            "name": "wave1 p_metal",
            "reference_amount": 2.0,
            "product_flow_id": f_metal["id"],
        }
    )
    p_elec = create_process(
        {
            "name": "wave1 p_elec",
            "reference_amount": 5.0,
            "product_flow_id": f_elec["id"],
        }
    )
    assert "error" not in p_metal and "error" not in p_elec, (p_metal, p_elec)

    exchanges = [
        {
            "process_id": p_metal["id"],
            "flow_id": f_metal["id"],
            "direction": "output",
            "amount": 2.0,
            "unit_id": kg,
        },
        {
            "process_id": p_metal["id"],
            "flow_id": co2["id"],
            "direction": "output",
            "amount": 1.0,
            "unit_id": kg,
        },
        {
            "process_id": p_metal["id"],
            "flow_id": so2["id"],
            "direction": "output",
            "amount": 0.5,
            "unit_id": kg,
        },
        {
            "process_id": p_elec["id"],
            "flow_id": f_metal["id"],
            "direction": "input",
            "amount": 2.0,
            "unit_id": kg,
        },
        {
            "process_id": p_elec["id"],
            "flow_id": f_elec["id"],
            "direction": "output",
            "amount": 5.0,
            "unit_id": mj,
            "is_reference": True,
        },
        {
            "process_id": p_elec["id"],
            "flow_id": co2["id"],
            "direction": "output",
            "amount": 4.0,
            "unit_id": kg,
            "amount_formula": "elec_co2_per_unit",
            "parameter_refs": ["elec_co2_per_unit"],
        },
        {
            "process_id": p_elec["id"],
            "flow_id": so2["id"],
            "direction": "output",
            "amount": 1.0,
            "unit_id": kg,
        },
    ]
    for payload in exchanges:
        created = create_exchange(payload)
        assert "error" not in created and created.get("id"), created

    system = create_product_system(
        {
            "name": "wave1 demo system",
            "reference_process_id": p_elec["id"],
            "reference_flow_id": f_elec["id"],
            "target_flow_id": f_elec["id"],
            "target_amount": 10.0,
            "functional_unit_amount": 10.0,
            "functional_unit_id": mj,
        }
    )
    assert "error" not in system and system.get("id"), system

    linked = apply_links(
        system["id"],
        [
            {
                "from_process_id": p_metal["id"],
                "to_process_id": p_elec["id"],
                "flow_id": f_metal["id"],
                "link_type": "provider",
            }
        ],
    )
    assert linked.get("applied") == 1, linked

    return {
        "product_system_id": system["id"],
        "p_metal_id": p_metal["id"],
        "p_elec_id": p_elec["id"],
        "f_metal_id": f_metal["id"],
        "f_elec_id": f_elec["id"],
        "co2_id": co2["id"],
        "so2_id": so2["id"],
        "transport_parameter_id": transport["id"],
        "elec_co2_parameter_id": elec_co2["id"],
        "scenario_id": scenario["id"],
    }


# ──────────────────────────────────────────────────────────────────
# 1. NODE mode — L3 parameter scenario
# ──────────────────────────────────────────────────────────────────


class TestNodeModeL3:
    def test_set_parameter_create_scenario_resolve(self, demo_system):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            resolve_parameters,
        )

        base = resolve_parameters()
        assert base.get("values") == {
            "transport_distance": 100.0,
            "elec_co2_per_unit": 4.0,
        }, base

        resolved = resolve_parameters(scenario_id=demo_system["scenario_id"])
        assert resolved.get("values") == {
            "transport_distance": 250.0,  # scenario override wins
            "elec_co2_per_unit": 4.0,  # untouched input keeps its value
        }, resolved

    def test_unknown_parameter_override_refused(self, demo_system):
        """GAP-3 flipped (Wave-3): a bogus ``parameter_id`` is refused.

        At the node surface the refusal is the ``lca_invalid_request``
        envelope naming the unknown id; at the service surface it raises
        ``LCAInvalidRequest``. Nothing is persisted, so there is no
        scenario id to resolve afterwards.
        """
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            create_scenario,
        )

        payload = {
            "name": "wave1 bogus override",
            "overrides": [{"parameter_id": "no-such-parameter-id", "value": 999.0}],
        }
        bogus = create_scenario(payload)
        assert bogus.get("error") == "lca_invalid_request", bogus
        assert bogus.get("status_hint") == 400, bogus
        assert bogus["details"]["parameter_id"] == "no-such-parameter-id", bogus
        assert bogus["details"]["unknown_parameter_ids"] == ["no-such-parameter-id"], (
            bogus
        )
        assert "id" not in bogus, bogus

        with pytest.raises(LCAInvalidRequest):
            LCAService().create_scenario(payload)


# ──────────────────────────────────────────────────────────────────
# 2. NODE mode — L4 uncertainty / Monte Carlo
# ──────────────────────────────────────────────────────────────────


class TestNodeModeL4:
    def test_run_monte_carlo_fixed_seed_reproducible(self, demo_system):
        """Same seed → identical samples/statistics. This system declares no
        ``lca_uncertainty`` rows, so every sample is the deterministic total
        (13.0 after the Wave-2 walk fix), stdev 0.0, for any seed."""
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            run_monte_carlo,
        )

        ps = demo_system["product_system_id"]
        first = run_monte_carlo(ps, n_iterations=10, seed=42)
        second = run_monte_carlo(ps, n_iterations=10, seed=42)

        assert "error" not in first, first
        assert first == second
        assert first["seed"] == 42
        assert first["n_iterations"] == 10
        assert len(first["samples"]) == 10
        total = first["statistics"]["total"]
        # Golden deterministic total (Wave-2 walk fix: both processes scale).
        # Stdev 0.0 because this system declares no uncertainty rows.
        assert total["mean"] == pytest.approx(13.0)
        assert total["stdev"] == 0.0

    def test_run_monte_carlo_refuses_nonpositive_iterations(self, demo_system):
        """``n_iterations <= 0`` → typed refusal, never an empty sample set.

        At the node surface the typed ``LCAInvalidRequest`` becomes the
        structured envelope ``{"error": "lca_invalid_request", ...}``; at
        the service surface it raises. Both are asserted as implemented.
        """
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            run_monte_carlo,
        )

        ps = demo_system["product_system_id"]
        for n in (0, -3):
            result = run_monte_carlo(ps, n_iterations=n, seed=42)
            assert result.get("error") == "lca_invalid_request", result
            assert result.get("status_hint") == 400, result
            assert result.get("details", {}).get("n_iterations") == n, result
            assert "samples" not in result, result

        with pytest.raises(LCAInvalidRequest):
            LCAService().run_monte_carlo(ps, n_iterations=0, seed=42)

    def test_run_sensitivity_analysis_tornado(self, demo_system):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            run_sensitivity_analysis,
        )

        result = run_sensitivity_analysis(
            demo_system["product_system_id"], n_points=5, seed=42
        )
        assert "error" not in result, result
        assert result["baseline"] == pytest.approx(13.0)  # Wave-2 walk fix (was 10.0)
        assert set(result["variables"]) == {
            "transport_distance",
            "elec_co2_per_unit",
        }
        tornado = result["tornado"]
        # The parameter wired into the p_elec CO2 exchange formula moves the
        # result; the unwired transport parameter correctly moves nothing.
        assert tornado[0]["variable"] == "elec_co2_per_unit"
        assert tornado[0]["delta"] == pytest.approx(8.0)
        by_variable = {row["variable"]: row for row in tornado}
        assert by_variable["transport_distance"]["delta"] == pytest.approx(0.0)

    def test_reproduce_calculation_same_seed_identical(self, demo_system):
        """Calculate with a recorded seed, then reproduce twice: identical
        verdicts, ``reproducible is True``, hashes match (parameters and
        scenario were created before the calculation, so nothing changed
        underneath it)."""
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.analysis_nodes import (
            reproduce_calculation,
        )
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            calculate,
        )

        calculated = calculate(
            {
                "product_system_id": demo_system["product_system_id"],
                "seed": 42,
            }
        )
        assert "error" not in calculated, calculated
        calculation = calculated["calculation"]
        assert calculation["random_seed"] == 42
        inventory = calculated["inventory"]
        # Wave-2 walk fix: golden totals, upstream scaled, no orphan warnings.
        assert inventory["elementary_flows"] == {
            demo_system["co2_id"]: 10.0,
            demo_system["so2_id"]: 3.0,
        }
        assert inventory["total"] == pytest.approx(13.0)
        assert inventory["process_scaling"][demo_system["p_metal_id"]] == pytest.approx(
            2.0
        )
        codes = {w["code"] for w in inventory["warnings"]}
        assert not ({"orphan_reference", "graph_disconnected"} & codes)

        first = reproduce_calculation(calculation["id"])
        second = reproduce_calculation(calculation["id"])
        assert "error" not in first, first
        assert first == second
        assert first["reproducible"] is True
        assert first["stored_inputs_hash"] == first["current_inputs_hash"]
        assert first["engine_version_matches"] is True


# ──────────────────────────────────────────────────────────────────
# 3. FLOW mode — direct subflows + pack stage-gap walk
# ──────────────────────────────────────────────────────────────────


def _run_subflow_direct(wf_id: str, inputs: dict[str, Any]) -> list[dict[str, Any]]:
    """Strip sentinels and stream via ``WorkflowService`` (L1 pilot pattern)."""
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
            workflow_id=f"wave1_{wf_id}",
            name=f"Wave1 {wf_id}",
        )
        return [event async for event in stream]

    return asyncio.run(_collect())


def _tool_outputs(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    outputs = [
        e.get("tool_outputs") or (e.get("metadata") or {}).get("tool_outputs")
        for e in events
        if e.get("event_type") == "tool.execution.completed"
    ]
    return [o for o in outputs if isinstance(o, dict)]


class TestFlowMode:
    def test_parameter_scenario_subflow_direct(self, demo_system):
        """Direct ``lca_parameter_scenario``: ``{{payload}}`` / ``{{scenario_id}}``
        templating resolves from workflow inputs; the new parameter is set
        and resolved under the scenario override."""
        events = _run_subflow_direct(
            "lca_parameter_scenario",
            {
                "payload": {
                    "name": "flow_payload_param",
                    "value": 7.0,
                    "scope": "global",
                },
                "scenario_id": demo_system["scenario_id"],
            },
        )

        event_types = [e.get("event_type") for e in events]
        assert "workflow.completed" in event_types
        assert "workflow.failed" not in event_types

        outputs = _tool_outputs(events)
        set_out = next(o for o in outputs if o.get("name") == "flow_payload_param")
        assert set_out["value"] == 7.0

        resolve_out = next(o for o in outputs if "values" in o)
        assert resolve_out["values"]["transport_distance"] == 250.0
        assert resolve_out["values"]["flow_payload_param"] == 7.0
        assert resolve_out["values"]["elec_co2_per_unit"] == 4.0

    def test_uncertainty_sensitivity_subflow_direct(self, demo_system):
        """Direct ``lca_uncertainty_sensitivity``: Monte Carlo (YAML-fixed
        100 iterations) + sensitivity over the demo system."""
        events = _run_subflow_direct(
            "lca_uncertainty_sensitivity",
            {
                "product_system_id": demo_system["product_system_id"],
            },
        )

        event_types = [e.get("event_type") for e in events]
        assert "workflow.completed" in event_types
        assert "workflow.failed" not in event_types

        outputs = _tool_outputs(events)
        mc_out = next(o for o in outputs if "statistics" in o)
        assert "error" not in mc_out, mc_out
        assert mc_out["n_iterations"] == 100
        assert mc_out["statistics"]["total"]["mean"] == pytest.approx(
            13.0
        )  # Wave-2 walk fix

        sens_out = next(o for o in outputs if "tornado" in o)
        assert "error" not in sens_out, sens_out
        assert sens_out["tornado"][0]["variable"] == "elec_co2_per_unit"

    def test_pack_lca_stages_complete(
        self, demo_system, monkeypatch: pytest.MonkeyPatch
    ):
        """Pack walk (GAP-4 flipped in Wave-3): the pack now declares
        ``payload``/``scenario_id`` for the scenario stage and
        ``product_system_id`` for the uncertainty stage, so all three
        subflow stages complete with real outputs — the pack parameter is
        created, the scenario override applies, and Monte Carlo runs over
        the forwarded product system. ``_chat``/storage are stubbed;
        ``_run_subflow`` is real.
        """
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            resolve_parameters,
        )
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
                lambda messages, model: {"text": "wave1 stub brief", "error": None}
            ),
        )

        run = service.start(
            "lca",
            {
                "db_id": None,
                "payload": {
                    "name": "pack_payload_param",
                    "value": 3.0,
                    "scope": "global",
                },
                "scenario_id": demo_system["scenario_id"],
                "product_system_id": demo_system["product_system_id"],
            },
        )
        run_id = run["run"]["id"]
        assert run["run"]["status"] == "awaiting_review"
        assert run["run"]["current_stage"] == "model_check"
        stage1 = run["stages"][0]
        assert stage1["result"]["status"] == "completed"
        assert stage1["result"]["error"] is None

        # Approve model_check → scenario stage runs for real (Wave-3 pack
        # fix): the declared payload reaches ``lca.set_parameter`` top-level
        # and the forwarded ``scenario_id`` applies its override.
        run = service.decide(run_id, "model_check", "approved", "Reviewer", "")
        assert run["run"]["current_stage"] == "scenario"
        scenario_stage = next(s for s in run["stages"] if s["id"] == "scenario")
        assert scenario_stage["result"]["status"] == "completed", scenario_stage[
            "result"
        ]
        assert scenario_stage["result"]["error"] is None
        values = resolve_parameters()["values"]
        assert values["pack_payload_param"] == 3.0
        resolved_under_scenario = scenario_stage["result"]["outputs"].get(
            "values"
        ) or scenario_stage["result"]["outputs"].get("resolved_parameters")
        assert resolved_under_scenario["pack_payload_param"] == 3.0
        assert resolved_under_scenario["transport_distance"] == 250.0

        # Approve scenario → uncertainty stage runs for real: the pack now
        # forwards ``product_system_id`` top-level, so Monte Carlo +
        # sensitivity execute over the demo system (deterministic total
        # 13.0 here — this in-test system declares no uncertainty rows).
        run = service.decide(run_id, "scenario", "approved", "Reviewer", "")
        assert run["run"]["current_stage"] == "uncertainty"
        uncertainty_stage = next(s for s in run["stages"] if s["id"] == "uncertainty")
        assert uncertainty_stage["result"]["status"] == "completed", uncertainty_stage[
            "result"
        ]
        assert uncertainty_stage["result"]["error"] is None
        mc_statistics = uncertainty_stage["result"]["outputs"]["statistics"]
        assert mc_statistics["total"]["mean"] == pytest.approx(13.0)

        # Approve uncertainty → the (subflow-less) review stage completes
        # the run.
        run = service.decide(run_id, "uncertainty", "approved", "Reviewer", "")
        assert run["run"]["status"] == "completed", run["run"]


# ──────────────────────────────────────────────────────────────────
# 4. CHAT mode (no LLM) — flow20 preset + universal_search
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
    def test_flow20_preset_promotes_l3_l4_entry_nodes(self):
        """Deterministic preset resolution with an AST-built catalog universe
        (L1 pilot pattern): ``lca.resolve_parameters`` and
        ``lca.run_monte_carlo`` are promoted by the flow20 allow glob."""
        from common_lib.modules.cli.orchestrator_yaml import (
            ResolutionContext,
            load_orchestrator,
            plan_orchestrator,
        )

        lca_names = _ast_lca_node_names()
        for entry in (
            "lca.set_parameter",
            "lca.create_scenario",
            "lca.resolve_parameters",
            "lca.run_monte_carlo",
            "lca.run_sensitivity_analysis",
        ):
            assert entry in lca_names, entry

        catalog = [
            {
                "name": name,
                "module": "common_lib.modules.life_cycle_assessment.nodes.calculation_nodes",
                "audience": ["planner", "executor"],
            }
            for name in lca_names
        ]

        spec, _path = load_orchestrator("flow20")
        plan = plan_orchestrator(
            spec, ctx=ResolutionContext(catalog_nodes=catalog, mirrored_counts={})
        )

        assert plan["ok"] is True, plan.get("unresolved")
        assert plan["unresolved"] == []
        resolved_tools = plan["resolved"]["resolved_tools"]
        assert "lca.resolve_parameters" in resolved_tools
        assert "lca.run_monte_carlo" in resolved_tools
        tool_ids = plan["resolved"]["chat_settings"]["tool_ids"]
        assert "lca.resolve_parameters" in tool_ids
        assert "lca.run_monte_carlo" in tool_ids

    def _universal_top10(self, query: str) -> list[str]:
        """Top-10 ids over the pre-rescanned DB catalog (read-only, no rescan).
        Xfails with a reason when the catalog is unavailable/stale (L1 pattern).
        """
        from common_lib.modules.nodes_registry import load_nodes_from_db
        from common_lib.modules.orchestration.toolchain.universal_search import (
            UniversalSearchService,
        )

        db_nodes = load_nodes_from_db()
        if not db_nodes:
            pytest.xfail(
                "DB node catalog unavailable (pre-rescan); AST rescan is out "
                "of scope for this wave — universal_search not exercised"
            )
        service = UniversalSearchService(node_provider=lambda: db_nodes)
        result = service.search(
            query, limit=10, source_kinds=["tool"], file_gap_ticket=False
        )
        assert result["sources_status"]["nodes"] == "ok"
        return [c.get("id") for c in result["candidates"][:10]]

    def test_universal_search_parameter_scenario_query(self):
        # Loose rank assert: entry node anywhere in the top-10.
        top10 = self._universal_top10("run a parameter scenario")
        assert "lca.resolve_parameters" in top10, top10

    def test_universal_search_monte_carlo_query(self):
        top10 = self._universal_top10("monte carlo uncertainty seed 42")
        assert "lca.run_monte_carlo" in top10, top10
