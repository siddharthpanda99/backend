"""FLOW20 day-to-day LCA second batch — catalogue L-11 / L-15 / L-17
executable workflows, verified end to end on a tmp engine seeded with the
production demo system (``sys_demo``).

Authored workflows (``templates/workflows/executable/lca/``):

1. ``lca_model_builder`` (L-11): ``create_flow`` -> ``create_process`` ->
   ``create_exchange`` -> ``create_product_system`` -> ``suggest_links`` ->
   ``apply_links`` -> ``validate_model``. Ids are caller-supplied inside
   the payloads (the demo-seed deterministic-id pattern; the repository
   honours a payload ``id``) and cross-referenced downstream. Probe-
   verified engine limitation: dotted edge ports (``id`` ->
   ``payload.<field>``) are applied before ``{{template}}`` interpolation
   and clobber a templated payload property with ``{}``, so created UUIDs
   cannot be routed into caller payloads — edges are ordering-only.
   ``links`` mirrors the L-12 accepted-set pattern (default empty —
   suggest applies nothing).
2. ``lca_scenario_compare`` (L-15): two sequential chains with distinct
   step ids (``create_scenario_a`` -> ``resolve_a`` -> ``calculate_a`` ->
   ``analyze_a``, then the ``_b`` chain), each chain's created scenario id
   routed into its resolver, calculator and contribution analysis. The
   trailing ``explain_result`` takes a caller-supplied stored
   ``result_id`` (from a prior calculate): calculate nests result ids
   under ``results.lci.id``, and edge routing only resolves top-level
   output keys, so the in-run calculates cannot feed explain directly —
   the edge is ordering-only and the YAML says so.
3. ``lca_dataset_import`` (L-17): ``import_dataset`` -> ``suggest_mappings``
   -> ``validate_model``. Payload shape probe-verified: the node schema
   declares a raw-content string, but ``CsvAdapter.parse`` (invoked via
   ``parse_safe`` with no section argument) only parses a mapping of
   section -> CSV text; a bare CSV string yields an empty document. The
   test therefore reads a tiny CSV from a tmp file and passes
   ``{"flows": <text>}``.

Fixed defect (pinned here earlier, now flipped): ``lca.suggest_mappings``
used to always return an ``lca_internal_error`` envelope because its wrapper
constructed ``MappingEngine([])`` positionally while
``MappingEngine.__init__`` is keyword-only (``TypeError`` at
``interop/mapping.py``), and never passed the candidate catalogue
``resolve()`` requires. The wrapper now constructs ``MappingEngine()`` and
passes the stored flows as candidates. For the L-17 inputs below
(``CO2`` / CAS 124-38-9 against the demo seed, whose flows carry no CAS
numbers) the honest result is an empty candidates list with
``resolved=False`` — a completed no-match report, not an error envelope.

Safety: tmp engines only, DB ports monkeypatched to the tmp engine, LCA
flags env-enabled per-test (incl. ``IMPORT`` for the interchange gate),
no live LLM, no dev-DB writes, no commits.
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
    "LIFE_CYCLE_ASSESSMENT__IMPORT": "1",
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
    """Stream via WorkflowService, same harness shape as the batch-1 tests."""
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
            workflow_id=f"daytoday2_{wf_id}",
            name=f"Daytoday2 {wf_id}",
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


class TestDaytoday2RegistryDiscovery:
    def test_model_builder_discovered_with_chain(self):
        workflow = _get_workflow("lca_model_builder")
        assert workflow.get("category") == "LCA"
        assert [n.get("type") for n in workflow["nodes"]] == [
            "lca.create_flow",
            "lca.create_process",
            "lca.create_exchange",
            "lca.create_product_system",
            "lca.suggest_links",
            "lca.apply_links",
            "lca.validate_model",
        ]
        edges = workflow.get("edges", [])
        edge_pairs = {(e.get("from"), e.get("to")) for e in edges}
        # Sequential ordering-only chain (see module docstring for why
        # ids travel inside payloads rather than over dotted edges).
        assert edge_pairs == {
            ("create_flow", "create_process"),
            ("create_process", "create_exchange"),
            ("create_exchange", "create_product_system"),
            ("create_product_system", "suggest_links"),
            ("suggest_links", "apply_links"),
            ("apply_links", "validate_model"),
        }
        assert all(e.get("toPort") == "_dep" for e in edges)

    def test_scenario_compare_discovered_with_two_chains(self):
        workflow = _get_workflow("lca_scenario_compare")
        assert workflow.get("category") == "LCA"
        assert [n.get("id") for n in workflow["nodes"]] == [
            "create_scenario_a",
            "resolve_a",
            "calculate_a",
            "analyze_a",
            "create_scenario_b",
            "resolve_b",
            "calculate_b",
            "analyze_b",
            "explain_result",
        ]
        assert [n.get("type") for n in workflow["nodes"]] == [
            "lca.create_scenario",
            "lca.resolve_parameters",
            "lca.calculate",
            "lca.analyze_contributions",
            "lca.create_scenario",
            "lca.resolve_parameters",
            "lca.calculate",
            "lca.analyze_contributions",
            "lca.explain_result",
        ]
        edges = workflow.get("edges", [])
        routed = {
            (e.get("from"), e.get("fromPort"), e.get("to"), e.get("toPort"))
            for e in edges
        }
        # Each created scenario id feeds its own resolve/calculate/analyze.
        for suffix in ("a", "b"):
            assert (
                f"create_scenario_{suffix}",
                "id",
                f"resolve_{suffix}",
                "scenario_id",
            ) in routed
            assert (
                f"create_scenario_{suffix}",
                "id",
                f"calculate_{suffix}",
                "scenario_id",
            ) in routed
            assert (
                f"create_scenario_{suffix}",
                "id",
                f"analyze_{suffix}",
                "scenario_id",
            ) in routed
        # Sequential: chain A completes before chain B is created.
        assert ("analyze_a", "total", "create_scenario_b", "_dep") in routed

    def test_dataset_import_discovered_with_chain(self):
        workflow = _get_workflow("lca_dataset_import")
        assert workflow.get("category") == "LCA"
        assert [n.get("type") for n in workflow["nodes"]] == [
            "lca.import_dataset",
            "lca.suggest_mappings",
            "lca.validate_model",
        ]
        edge_pairs = {(e.get("from"), e.get("to")) for e in workflow.get("edges", [])}
        assert ("import_dataset", "suggest_mappings") in edge_pairs
        assert ("suggest_mappings", "validate_model") in edge_pairs


# ──────────────────────────────────────────────────────────────────
# L-11: lca_model_builder — build a draft system graph from scratch
# ──────────────────────────────────────────────────────────────────


class TestModelBuilderWorkflow:
    def test_builds_graph_rows_and_validates(self, lca_tmp_engine):
        """Payloads carry stable ids (flow -> process -> exchange ->
        product system cross-references); suggest proposes
        (single-process system: no candidates), apply persists the empty
        accepted set, and the validation report is present with no
        errors. Graph rows land in the tmp DB under the supplied ids."""
        events = _run_workflow(
            "lca_model_builder",
            {
                "flow_payload": {
                    "id": "flow_daytoday2_widget",
                    "name": "Daytoday2 widget",
                    "flow_type": "product",
                    "description": "L-11 model-builder test flow",
                },
                "process_payload": {
                    "id": "proc_daytoday2_assembly",
                    "name": "Daytoday2 widget assembly",
                    "reference_amount": 1.0,
                    "product_flow_id": "flow_daytoday2_widget",
                },
                "exchange_payload": {
                    "process_id": "proc_daytoday2_assembly",
                    "flow_id": "flow_daytoday2_widget",
                    "direction": "output",
                    "amount": 1.0,
                    "is_reference": True,
                },
                "system_payload": {
                    "id": "sys_daytoday2_widget",
                    "name": "Daytoday2 widget system",
                    "reference_process_id": "proc_daytoday2_assembly",
                    "reference_flow_id": "flow_daytoday2_widget",
                    "target_flow_id": "flow_daytoday2_widget",
                    "functional_unit_amount": 1.0,
                    "target_amount": 1.0,
                },
                "links": [],
                "product_system_id": "sys_daytoday2_widget",
                "db_id": None,
            },
        )
        outputs = _tool_outputs(events)

        flow = next(o for o in outputs if "flow_type" in o and "direction" not in o)
        assert "error" not in flow, flow
        flow_id = flow["id"]
        assert flow["name"] == "Daytoday2 widget"

        process = next(o for o in outputs if "product_flow_id" in o)
        assert "error" not in process, process
        process_id = process["id"]
        assert flow_id == "flow_daytoday2_widget"
        assert process["product_flow_id"] == flow_id, process

        exchange = next(o for o in outputs if "direction" in o and "process_id" in o)
        assert "error" not in exchange, exchange
        assert exchange["process_id"] == process_id, exchange
        assert exchange["flow_id"] == flow_id, exchange

        system = next(o for o in outputs if "reference_process_id" in o)
        assert "error" not in system, system
        system_id = system["id"]
        assert system["reference_process_id"] == process_id, system
        assert system["reference_flow_id"] == flow_id, system
        assert system["target_flow_id"] == flow_id, system

        suggest = next(o for o in outputs if "suggestions" in o)
        assert "error" not in suggest, suggest
        assert isinstance(suggest["suggestions"], list)
        # Single-process draft: nothing to link yet — still completes.
        assert suggest["suggestions"] == []

        applied = next(o for o in outputs if "applied" in o)
        assert "error" not in applied, applied
        assert applied == {"applied": 0, "product_system_id": system_id}

        validation = next(o for o in outputs if "error_count" in o)
        assert "error" not in validation, validation
        assert validation["ok"] is True
        assert validation["error_count"] == 0

        with Session(lca_tmp_engine) as session:
            assert session.get(M.LCAFlow, flow_id) is not None
            assert session.get(M.LCAProcess, process_id) is not None
            assert session.get(M.LCAExchange, exchange["id"]) is not None
            assert session.get(M.LCAProductSystem, system_id) is not None
            links = session.exec(
                select(M.LCASystemLink).where(
                    M.LCASystemLink.product_system_id == system_id
                )
            ).all()
            assert links == []


# ──────────────────────────────────────────────────────────────────
# L-15: lca_scenario_compare — two scenarios, calculated and ranked
# ──────────────────────────────────────────────────────────────────


class TestScenarioCompareWorkflow:
    def test_two_scenarios_calculated_and_ranked(self, lca_tmp_engine):
        """Seed a real parameter, pre-calculate the demo system to obtain
        a stored result_id for the explain step, then run the workflow:
        both scenarios are created under routed ids, resolved (overrides
        250 vs 50 win), calculated on sys_demo with differing
        resolved_parameters, and contribution-ranked; explain explains
        the pre-calculated stored result."""
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.calculation_nodes import (
            calculate,
            set_parameter,
        )

        seeded = set_parameter(
            {
                "name": "daytoday2_compare_km",
                "value": 100.0,
                "scope": "global",
                "is_input_parameter": True,
            }
        )
        assert "error" not in seeded, seeded
        assert seeded.get("id"), seeded

        pre = calculate(
            {
                "product_system_id": DEMO_SYSTEM_ID,
                "impact_method_id": DEMO_METHOD_ID,
                "seed": 42,
            }
        )
        assert "error" not in pre, pre
        result_id = pre["results"]["lci"]["id"]

        events = _run_workflow(
            "lca_scenario_compare",
            {
                "payload_a": {
                    "name": "daytoday2 scenario A",
                    "overrides": [{"parameter_id": seeded["id"], "value": 250.0}],
                },
                "payload_b": {
                    "name": "daytoday2 scenario B",
                    "overrides": [{"parameter_id": seeded["id"], "value": 50.0}],
                },
                "calculate_request_a": {
                    "product_system_id": DEMO_SYSTEM_ID,
                    "impact_method_id": DEMO_METHOD_ID,
                    "seed": 42,
                },
                "calculate_request_b": {
                    "product_system_id": DEMO_SYSTEM_ID,
                    "impact_method_id": DEMO_METHOD_ID,
                    "seed": 42,
                },
                "product_system_id": DEMO_SYSTEM_ID,
                "dimension": "process",
                "process_id": None,
                "scenario_a_id": None,
                "scenario_b_id": None,
                "result_id": result_id,
            },
        )
        outputs = _tool_outputs(events)

        scenarios = [o for o in outputs if "overrides" in o]
        assert len(scenarios) == 2, scenarios
        for scenario in scenarios:
            assert "error" not in scenario, scenario
            assert scenario.get("id"), scenario
        assert {s["name"] for s in scenarios} == {
            "daytoday2 scenario A",
            "daytoday2 scenario B",
        }

        resolved = [o for o in outputs if "values" in o]
        assert len(resolved) == 2, resolved
        resolved_values = sorted(o["values"]["daytoday2_compare_km"] for o in resolved)
        assert resolved_values == [pytest.approx(50.0), pytest.approx(250.0)]

        calculates = [o for o in outputs if "resolved_parameters" in o]
        assert len(calculates) == 2, calculates
        for calculated in calculates:
            assert "error" not in calculated, calculated
            assert calculated["calculation"]["id"]
            assert calculated["results"]["lci"]["id"]
        calc_params = sorted(
            o["resolved_parameters"]["daytoday2_compare_km"] for o in calculates
        )
        assert calc_params == [pytest.approx(50.0), pytest.approx(250.0)]

        # build_contribution_tree returns {unit,total,abs_total,children,
        # pruned,dimension} (the wrapper's output_schema says "nodes" —
        # implementation is the truth here).
        contributions = [o for o in outputs if "children" in o and "dimension" in o]
        assert len(contributions) == 2, contributions
        for ranking in contributions:
            assert "error" not in ranking, ranking
            assert ranking["dimension"] == "process"
            assert isinstance(ranking["children"], list)
            assert ranking["children"], ranking
            assert "total" in ranking, ranking

        explained = next(o for o in outputs if o.get("result_id") == result_id)
        assert "error" not in explained, explained
        assert explained["what_was_calculated"]
        assert explained["from_which_model"]["product_system_id"] == DEMO_SYSTEM_ID


# ──────────────────────────────────────────────────────────────────
# L-17: lca_dataset_import — tiny CSV in, counts + mapping report out
# ──────────────────────────────────────────────────────────────────


class TestDatasetImportWorkflow:
    def test_tiny_csv_import_counts_and_mapping_report(self, lca_tmp_engine, tmp_path):
        """Write a tiny flows CSV to a tmp file, read its text, and pass
        it as the adapter's section mapping ({flows: text} — probe-verified
        contract; a bare string parses to an empty document). The import
        step reports flows=2; the mapping step completes without an error
        envelope (empty candidates for these inputs — see module
        docstring); validation report is present over the seeded model."""
        csv_file = tmp_path / "flows.csv"
        csv_file.write_text(
            "name,flow_type,cas_number\n"
            "CO2,elementary,124-38-9\n"
            "Methane,elementary,74-82-8\n",
            encoding="utf-8",
        )

        events = _run_workflow(
            "lca_dataset_import",
            {
                "format": "csv",
                "payload": {"flows": csv_file.read_text(encoding="utf-8")},
                "dry_run": True,
                "source_name": "CO2",
                "source_unit": None,
                "cas_number": "124-38-9",
                "chemical_formula": None,
                "synonyms": [],
                "target_type": "flow",
                "product_system_id": None,
                "db_id": None,
            },
        )
        outputs = _tool_outputs(events)

        imported = next(o for o in outputs if "counts" in o)
        assert "error" not in imported, imported
        assert imported["format"] == "csv"
        assert imported["ok"] is True
        assert imported["dry_run"] is True
        assert isinstance(imported["counts"], dict), imported
        assert imported["counts"]["flows"] == 2, imported

        # Mapping report step: completes without an error envelope. The
        # demo seed's flows carry no CAS numbers, so CO2/124-38-9 honestly
        # resolves to no candidates (not an error — see module docstring).
        mapping_outputs = [
            o for o in outputs if "candidates" in o or "resolution" in o or "error" in o
        ]
        assert mapping_outputs, outputs
        mapping = mapping_outputs[0]
        assert "error" not in mapping, mapping
        assert mapping["candidates"] == [], mapping
        assert mapping["resolved"] is False, mapping
        assert mapping["target_id"] is None, mapping
        assert mapping["source_id"] == "CO2", mapping

        validation = next(o for o in outputs if "error_count" in o)
        assert "error" not in validation, validation
        assert validation["ok"] is True
        assert validation["error_count"] == 0
