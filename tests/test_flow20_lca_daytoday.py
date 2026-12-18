"""FLOW20 day-to-day LCA batch — catalogue L-12 / L-14 / L-16 executable
workflows, verified end to end on a tmp engine seeded with the production
demo system (``sys_demo``).

Authored workflows (``templates/workflows/executable/lca/``):

1. ``lca_auto_link`` (L-12): ``lca.suggest_links`` -> ``lca.apply_links``
   -> ``lca.validate_model``. The suggest -> apply edge is ordering-only:
   ``links`` is the caller's *accepted* set, per the SSOT propose/apply
   separation (``lca.suggest_links`` applies NOTHING; routing raw
   suggestions straight into ``apply_links`` would auto-commit unreviewed
   proposals and, on the already-linked demo seed, fail on the
   ``uq_lca_link_from_to_flow_type`` unique constraint — probe-verified).
2. ``lca_create_scenario`` (L-14): ``lca.create_scenario`` ->
   ``lca.resolve_parameters``, the standalone-executable counterpart of
   the ``lca_parameter_scenario`` subflow's scenario half. The created
   scenario's ``id`` output is routed into resolve's ``scenario_id``
   input. The test seeds a real parameter via the ``lca.set_parameter``
   node first, because scenario overrides referencing unknown
   ``parameter_id`` values are refused (Wave-3 unknown-override refusal).
3. ``lca_reproduce`` (L-16): ``lca.reproduce_calculation`` ->
   ``lca.explain_result``. The nodes take different ids
   (``calculation_id`` = LCACalculation id, ``result_id`` = LCAResult id),
   both supplied from a prior ``lca.calculate`` run.

Fixed pre-existing defect: ``lca.explain_result`` used to always return
an ``lca_internal_error`` envelope (``KeyError: 'calculation_id'`` at
``life_cycle_assessment/service.py`` ``explain_result`` — it indexed the
calculation spec by ``calculation_id``, but ``LCACalculation`` specs are
column-keyed and carry ``id``). The lookup now uses ``calculation["id"]``,
and the L-16 test asserts the real explanation (model/method/stages/
sources/provenance), not the former error envelope.

Safety: tmp engines only, DB ports monkeypatched to the tmp engine, LCA
flags env-enabled per-test, no live LLM, no dev-DB writes, no commits.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core import models as M
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.service import (
    DEMO_METHOD_ID,
    DEMO_SYSTEM_ID,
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


def _make_engine() -> Any:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(bind=engine, tables=list(M.lca_table_objects()))
    return engine


@pytest.fixture()
def lca_tmp_engine(monkeypatch: pytest.MonkeyPatch):
    """Tmp engine + production seed (incl. demo system); ports pointed at it."""
    for key, value in _LCA_ENV.items():
        monkeypatch.setenv(key, value)

    engine = _make_engine()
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


def _get_workflow(wf_id: str) -> dict[str, Any]:
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )

    workflow = WorkflowRegistry().get_workflow(wf_id)
    assert workflow is not None, f"{wf_id} not discovered by WorkflowRegistry"
    return workflow


def _run_workflow(wf_id: str, inputs: dict[str, Any]) -> list[dict[str, Any]]:
    """Strip sentinels (none in these YAMLs) and stream via WorkflowService."""
    from common_lib.modules.workflows.service import WorkflowService

    workflow = _get_workflow(wf_id)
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
            workflow_id=f"daytoday_{wf_id}",
            name=f"Daytoday {wf_id}",
        )
        return [event async for event in stream]

    events = asyncio.run(_collect())
    event_types = [e.get("event_type") for e in events]
    assert "workflow.completed" in event_types, event_types
    assert "workflow.failed" not in event_types, event_types
    return events


def _tool_outputs(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    outputs = [
        e.get("tool_outputs") or (e.get("metadata") or {}).get("tool_outputs")
        for e in events
        if e.get("event_type") == "tool.execution.completed"
    ]
    return [o for o in outputs if isinstance(o, dict)]


# ──────────────────────────────────────────────────────────────────
# Registry discovery: all three YAMLs load with the promised shape
# ──────────────────────────────────────────────────────────────────


class TestDaytodayRegistryDiscovery:
    def test_auto_link_discovered_with_chain(self):
        workflow = _get_workflow("lca_auto_link")
        assert workflow.get("category") == "LCA"
        assert [n.get("type") for n in workflow["nodes"]] == [
            "lca.suggest_links",
            "lca.apply_links",
            "lca.validate_model",
        ]
        edge_pairs = {(e.get("from"), e.get("to")) for e in workflow.get("edges", [])}
        assert ("suggest_links", "apply_links") in edge_pairs
        assert ("apply_links", "validate_model") in edge_pairs

    def test_create_scenario_discovered_with_chain(self):
        workflow = _get_workflow("lca_create_scenario")
        assert workflow.get("category") == "LCA"
        assert [n.get("type") for n in workflow["nodes"]] == [
            "lca.create_scenario",
            "lca.resolve_parameters",
        ]
        edges = workflow.get("edges", [])
        assert edges and edges[0].get("from") == "create_scenario"
        assert edges[0].get("to") == "resolve_parameters"
        # The created scenario id feeds the resolver.
        assert edges[0].get("fromPort") == "id"
        assert edges[0].get("toPort") == "scenario_id"

    def test_reproduce_discovered_with_chain(self):
        workflow = _get_workflow("lca_reproduce")
        assert workflow.get("category") == "LCA"
        assert [n.get("type") for n in workflow["nodes"]] == [
            "lca.reproduce_calculation",
            "lca.explain_result",
        ]
        edge_pairs = {(e.get("from"), e.get("to")) for e in workflow.get("edges", [])}
        assert ("reproduce_calculation", "explain_result") in edge_pairs


# ──────────────────────────────────────────────────────────────────
# L-12: lca_auto_link — suggest -> apply accepted set -> validate
# ──────────────────────────────────────────────────────────────────


class TestAutoLinkWorkflow:
    def test_default_accepted_set_empty_completes_with_validation(self, lca_tmp_engine):
        """Demo seed as-is: suggestions are reported, nothing is applied
        (accepted set defaults to empty), and the validation report is
        present. Suggestions may legitimately be empty on a fully linked
        system — the workflow must still complete."""
        events = _run_workflow(
            "lca_auto_link",
            {
                "product_system_id": DEMO_SYSTEM_ID,
                "links": [],
                "db_id": None,
            },
        )
        outputs = _tool_outputs(events)

        suggest = next(o for o in outputs if "suggestions" in o)
        assert "error" not in suggest, suggest
        assert isinstance(suggest["suggestions"], list)
        # The demo chain (metal supplies elec) is proposed even though the
        # link already exists in the seed — propose/apply stay separate.
        assert any(
            s.get("from_process_id") == "proc_demo_metal"
            and s.get("to_process_id") == "proc_demo_elec"
            and s.get("flow_id") == "flow_demo_metal"
            for s in suggest["suggestions"]
        ), suggest["suggestions"]

        applied = next(o for o in outputs if "applied" in o)
        assert "error" not in applied, applied
        assert applied == {"applied": 0, "product_system_id": DEMO_SYSTEM_ID}

        validation = next(o for o in outputs if "error_count" in o)
        assert "error" not in validation, validation
        assert validation["ok"] is True
        assert validation["error_count"] == 0

    def test_accepted_links_applied_and_validated(self, lca_tmp_engine):
        """With the seeded demo link removed, the accepted set (the shape
        lca.apply_links documents) is persisted exactly once and the
        validation report reflects the re-linked model."""
        with Session(lca_tmp_engine) as session:
            row = session.get(M.LCASystemLink, "link_demo_metal_elec")
            assert row is not None
            session.delete(row)
            session.commit()

        events = _run_workflow(
            "lca_auto_link",
            {
                "product_system_id": DEMO_SYSTEM_ID,
                "links": [
                    {
                        "from_process_id": "proc_demo_metal",
                        "to_process_id": "proc_demo_elec",
                        "flow_id": "flow_demo_metal",
                        "link_type": "provider",
                        "auto_linked": True,
                    }
                ],
                "db_id": None,
            },
        )
        outputs = _tool_outputs(events)

        applied = next(o for o in outputs if "applied" in o)
        assert "error" not in applied, applied
        assert applied["applied"] == 1
        assert applied["product_system_id"] == DEMO_SYSTEM_ID

        validation = next(o for o in outputs if "error_count" in o)
        assert "error" not in validation, validation
        assert validation["ok"] is True

        with Session(lca_tmp_engine) as session:
            links = session.exec(
                select(M.LCASystemLink).where(
                    M.LCASystemLink.product_system_id == DEMO_SYSTEM_ID
                )
            ).all()
            assert len(links) == 1
            assert links[0].from_process_id == "proc_demo_metal"
            assert links[0].to_process_id == "proc_demo_elec"
            assert links[0].flow_id == "flow_demo_metal"
            assert links[0].auto_linked is True


# ──────────────────────────────────────────────────────────────────
# L-14: lca_create_scenario — create -> resolve under the new scenario
# ──────────────────────────────────────────────────────────────────


class TestCreateScenarioWorkflow:
    def test_create_and_resolve_applies_override(self, lca_tmp_engine):
        """Seed a real parameter via the lca.set_parameter node first
        (overrides referencing unknown parameter ids are refused), then
        run the workflow: the created scenario's id is routed into
        resolve_parameters and the override value wins."""
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            set_parameter,
        )

        seeded = set_parameter(
            {
                "name": "daytoday_transport_km",
                "value": 100.0,
                "scope": "global",
                "is_input_parameter": True,
            }
        )
        assert "error" not in seeded, seeded
        assert seeded.get("id"), seeded

        events = _run_workflow(
            "lca_create_scenario",
            {
                "db_id": "default_db",
                "payload": {
                    "name": "daytoday long-haul scenario",
                    "description": "L-14 day-to-day scenario test",
                    "overrides": [{"parameter_id": seeded["id"], "value": 250.0}],
                },
                "scenario_id": None,
                "process_id": None,
            },
        )
        outputs = _tool_outputs(events)

        scenario = next(o for o in outputs if "overrides" in o)
        assert "error" not in scenario, scenario
        assert scenario.get("id"), scenario
        assert scenario["name"] == "daytoday long-haul scenario"
        assert scenario["overrides"] == [{"parameter_id": seeded["id"], "value": 250.0}]

        resolved = next(o for o in outputs if "values" in o)
        assert "error" not in resolved, resolved
        assert resolved["values"]["daytoday_transport_km"] == pytest.approx(250.0)


# ──────────────────────────────────────────────────────────────────
# L-16: lca_reproduce — reproduce verdict + explain provenance
# ──────────────────────────────────────────────────────────────────


class TestReproduceWorkflow:
    def test_reproduce_demo_calculation_is_reproducible(self, lca_tmp_engine):
        """Calculate the demo system first (real calculation + result
        rows), then run the workflow on its ids: the verdict must be
        reproducible=True with matching hashes, and the explain step
        must return the real stored-provenance explanation (model,
        method, per-stage drivers, sources, provenance) — not the
        former ``lca_internal_error``/``KeyError: 'calculation_id'``
        envelope (fixed service defect, see module docstring)."""
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            calculate,
        )

        # Give the demo system a source so explain's ``which_sources``
        # citation is exercised end to end (neither demo row carries one).
        with Session(lca_tmp_engine) as session:
            system_row = session.get(M.LCAProductSystem, DEMO_SYSTEM_ID)
            assert system_row is not None
            system_row.source_id = "src_daytoday_demo"
            session.add(system_row)
            session.commit()

        calculated = calculate(
            {
                "product_system_id": DEMO_SYSTEM_ID,
                "impact_method_id": DEMO_METHOD_ID,
                "seed": 42,
            }
        )
        assert "error" not in calculated, calculated
        calculation_id = calculated["calculation"]["id"]
        result_id = calculated["results"]["lci"]["id"]

        events = _run_workflow(
            "lca_reproduce",
            {
                "calculation_id": calculation_id,
                "result_id": result_id,
            },
        )
        outputs = _tool_outputs(events)

        verdict = next(o for o in outputs if "reproducible" in o)
        assert "error" not in verdict, verdict
        assert verdict["calculation_id"] == calculation_id
        assert verdict["reproducible"] is True
        assert verdict["stored_inputs_hash"]
        assert verdict["stored_inputs_hash"] == verdict["current_inputs_hash"]
        assert verdict["engine_version_matches"] is True

        explained = next(
            o for o in outputs if "reproducible" not in o and o is not verdict
        )
        assert "error" not in explained, explained
        assert explained["result_id"] == result_id
        assert explained["what_was_calculated"]
        assert explained["from_which_model"]["product_system_id"] == DEMO_SYSTEM_ID
        # Drivers: the stored entity versions + per-stage metadata cite
        # what produced the number.
        assert explained["from_which_model"]["entity_versions"]
        stages = explained["stages"]
        assert stages, explained
        assert any(s.get("warnings") or s.get("details") for s in stages), stages
        assert explained["which_method"]["impact_method_id"] == DEMO_METHOD_ID
        # Sources: the demo system's source_id, cited via explain.
        assert explained["which_sources"] == ["src_daytoday_demo"]
        assert explained["inputs_hash"] == verdict["stored_inputs_hash"]
        assert explained["provenance"]["inputs_hash"] == verdict["stored_inputs_hash"]
        assert explained["engine_version"]
