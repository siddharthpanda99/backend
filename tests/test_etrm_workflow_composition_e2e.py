"""
End-to-End Tests for Composable ETRM Workflows & Subflows.

Validates that complex energy trading & risk management models can be decomposed into:
1. Reusable YAML-based capability subflows (with workflow.input and workflow.output contracts)
2. Granular domain-specific calculation and validation @node primitives
3. A Master Composed DAG that inlines subflows and executes end-to-end
   through WorkflowService and the ExecutionEngine.
"""

from __future__ import annotations

import asyncio
import os
from typing import Any

import pytest

# Ensure all ETRM features are live for this workflow run.  The module-scoped
# fixture re-applies and restores them so collection-time mutation cannot leak
# into unrelated test modules.
_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__REFERENCE_DATA": "1",
    "ETRM__TRADE_CAPTURE": "1",
    "ETRM__TRADE_LIFECYCLE": "1",
    "ETRM__CONFIRMATION_MATCHING": "1",
    "ETRM__ORDER_MANAGEMENT": "1",
    "ETRM__POSITION_ENGINE": "1",
    "ETRM__MARKET_DATA": "1",
    "ETRM__CURVE_CONSTRUCTION": "1",
    "ETRM__PRICING": "1",
    "ETRM__VALUATION": "1",
    "ETRM__PNL": "1",
    "ETRM__RISK": "1",
    "ETRM__LIMITS": "1",
    "ETRM__CREDIT": "1",
    "ETRM__COLLATERAL": "1",
    "ETRM__POWER": "1",
    "ETRM__GAS": "1",
    "ETRM__PHYSICAL": "1",
    "ETRM__INVENTORY": "1",
    "ETRM__SETTLEMENT": "1",
    "ETRM__INVOICE": "1",
    "ETRM__RECONCILIATION": "1",
    "ETRM__COMPLIANCE": "1",
    "ETRM__REPORTING": "1",
    "ETRM__EVENTS": "1",
}
_ETRM_PREVIOUS_ENV = {key: os.environ.get(key) for key in _ETRM_ENV}
os.environ.update(_ETRM_ENV)

from common_lib.modules.data_storage.database.connection import init_db
from common_lib.modules.workflows.service import WorkflowService
from common_lib.modules.workflows.standard.registry.workflow_registry import (
    WorkflowRegistry,
)
from common_lib.modules.workflows.subflows.executor import (
    SubflowExecutor,
    inline_workflow_refs,
)


@pytest.fixture(scope="module", autouse=True)
def setup_environment():
    """Apply the ETRM flags, ensure the schema, then restore the environment."""
    os.environ.update(_ETRM_ENV)
    try:
        init_db()
        yield
    finally:
        for key, value in _ETRM_PREVIOUS_ENV.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value


def test_etrm_workflow_registry_discovery():
    """Verify all ETRM capability subflows and master workflow load into WorkflowRegistry."""
    registry = WorkflowRegistry()

    subflows = [
        "etrm_reference_data",
        "etrm_trade_capture",
        "etrm_confirmation_matching",
        "etrm_trade_lifecycle",
        "etrm_order_management",
        "etrm_market_data",
        "etrm_curve_construction",
        "etrm_pricing",
        "etrm_position_engine",
        "etrm_valuation",
        "etrm_pnl",
        "etrm_risk",
        "etrm_limits",
        "etrm_credit",
        "etrm_collateral",
        "etrm_settlement",
        "etrm_invoice",
        "etrm_reconciliation",
        "etrm_compliance",
        "etrm_reporting",
    ]
    for subflow_id in subflows:
        wf = registry.get_workflow(subflow_id)
        assert wf is not None, (
            f"Subflow '{subflow_id}' was not discovered by WorkflowRegistry"
        )
        assert wf.get("category") == "subflow"
        # Verify sentinel interface nodes exist
        node_types = [n.get("type") for n in wf.get("nodes", [])]
        assert "workflow.input" in node_types, (
            f"Subflow '{subflow_id}' missing workflow.input"
        )
        assert "workflow.output" in node_types, (
            f"Subflow '{subflow_id}' missing workflow.output"
        )

    master = registry.get_workflow("etrm_e2e_pipeline")
    assert master is not None, "Master workflow 'etrm_e2e_pipeline' was not discovered"
    assert master.get("category") == "ETRM"


def test_etrm_subflow_inlining_and_composition():
    """Verify SubflowExecutor inlines subflows and namespaces internal nodes."""
    registry = WorkflowRegistry()
    master = registry.get_workflow("etrm_e2e_pipeline")
    assert master is not None

    inlined = inline_workflow_refs(master)
    inlined_nodes = inlined.get("nodes", [])
    inlined_node_ids = {n.get("id") for n in inlined_nodes}

    # Parent workflow_ref nodes should have been replaced
    for subflow_id in [
        "etrm_reference_data",
        "etrm_trade_capture",
        "etrm_confirmation_matching",
        "etrm_trade_lifecycle",
        "etrm_order_management",
        "etrm_market_data",
        "etrm_curve_construction",
        "etrm_pricing",
        "etrm_position_engine",
        "etrm_valuation",
        "etrm_pnl",
        "etrm_risk",
        "etrm_limits",
        "etrm_credit",
        "etrm_collateral",
        "etrm_settlement",
        "etrm_invoice",
        "etrm_reconciliation",
        "etrm_compliance",
        "etrm_reporting",
    ]:
        # The node id in master is the short name (e.g., "reference_data")
        short_id = subflow_id.replace("etrm_", "")
        assert short_id not in inlined_node_ids, (
            f"Parent node '{short_id}' should have been inlined"
        )

    # Subflow nodes should be present with proper prefix namespacing
    expected_inlined = [
        "sub_reference_data_upsert_ref",
        "sub_trade_capture_capture_trade",
        "sub_confirmation_matching_match_confirmation",
        "sub_trade_lifecycle_record_event",
        "sub_order_management_create_order",
        "sub_market_data_ingest_obs",
        "sub_curve_construction_build_curve",
        "sub_pricing_eval_formula",
        "sub_position_engine_gen_position",
        "sub_valuation_run_valuation",
        "sub_pnl_explain_pnl",
        "sub_risk_run_risk",
        "sub_limits_check_limits",
        "sub_credit_calc_exposure",
        "sub_collateral_calc_required",
        "sub_settlement_calc_settlement",
        "sub_invoice_draft_invoice",
        "sub_reconciliation_run_recon",
        "sub_compliance_determine_app",
        "sub_reporting_trade_blotter",
    ]
    for eid in expected_inlined:
        assert eid in inlined_node_ids, f"Expected inlined node '{eid}' not found"

    # Sentinel interface nodes must be eliminated
    for n in inlined_nodes:
        assert n.get("type") not in ("workflow.input", "workflow.output"), (
            f"Sentinel node {n.get('id')} was not dissolved during inlining"
        )


@pytest.mark.asyncio
async def test_etrm_reference_data_subflow_execution():
    """Execute the reference data subflow in isolation."""
    registry = WorkflowRegistry()
    wf = registry.get_workflow("etrm_reference_data")
    assert wf is not None

    # Filter out sentinel nodes when testing a subflow directly in isolation
    exec_nodes = [
        n
        for n in wf["nodes"]
        if n.get("type") not in ("workflow.input", "workflow.output")
    ]
    exec_edges = [
        e
        for e in wf.get("edges", [])
        if not e.get("from", "").startswith("wf_in_")
        and not e.get("to", "").startswith("wf_out_")
    ]

    svc = WorkflowService()
    stream = await svc.run_workflow_stream(
        nodes=exec_nodes,
        edges=exec_edges,
        inputs={"payload": {"test": "reference_data"}},
        workflow_id="test_etrm_reference_data_direct",
        name="Direct ETRM Reference Data Run",
    )

    events: list[dict[str, Any]] = []
    async for event in stream:
        events.append(event)

    event_types = [e.get("event_type") for e in events]
    assert "workflow.started" in event_types
    assert "workflow.completed" in event_types
    assert "workflow.failed" not in event_types


@pytest.mark.asyncio
async def test_etrm_e2e_pipeline_composed_execution():
    """
    Execute the master composed ETRM pipeline end-to-end.
    Inlines all capability subflows and streams lifecycle events
    across the unified execution graph.
    """
    registry = WorkflowRegistry()
    master = registry.get_workflow("etrm_e2e_pipeline")
    assert master is not None

    svc = WorkflowService()

    # Pass valid input parameters for a minimal synthetic scenario
    inputs = {
        "trade_payload": {"test": "trade"},
        "confirmation_payload": {"test": "confirmation"},
        "marketdata_payload": {"test": "marketdata"},
        "curve_spec": {"test": "curve"},
        "pricing_formula": "fixed",
        "pricing_variables": {"price": 50.0},
        "valuation_trade": {"test": "valuation"},
        "pnl_inputs": {"test": "pnl"},
        "risk_returns": [0.01, -0.02, 0.015],
        "credit_inputs": {"test": "credit"},
        "collateral_inputs": {"test": "collateral"},
        "settlement_trade": {"test": "settlement"},
        "invoice_inputs": {"test": "invoice"},
        "reconciliation_inputs": {"test": "recon"},
        "compliance_inputs": {"test": "compliance"},
        "reporting_inputs": {"test": "report"},
    }

    stream = await svc.run_workflow_stream(
        nodes=master["nodes"],
        edges=master.get("edges", []),
        inputs=inputs,
        workflow_id="test_etrm_e2e_composed_run",
        name="ETRM E2E Composed Pipeline Run",
    )

    events: list[dict[str, Any]] = []
    async for event in stream:
        events.append(event)

    event_types = [e.get("event_type") for e in events]
    assert "workflow.started" in event_types
    assert "workflow.completed" in event_types

    # Ensure inlined subflow nodes actually entered and ran
    states_entered = [
        e.get("state_id") for e in events if e.get("event_type") == "state.entered"
    ]

    # Check a representative sample of inlined nodes executed
    expected_states = [
        "sub_reference_data_upsert_ref",
        "sub_trade_capture_capture_trade",
        "sub_confirmation_matching_match_confirmation",
        "sub_trade_lifecycle_record_event",
        "sub_order_management_create_order",
        "sub_market_data_ingest_obs",
        "sub_curve_construction_build_curve",
        "sub_pricing_eval_formula",
        "sub_position_engine_gen_position",
        "sub_valuation_run_valuation",
        "sub_pnl_explain_pnl",
        "sub_risk_run_risk",
        "sub_limits_check_limits",
        "sub_credit_calc_exposure",
        "sub_collateral_calc_required",
        "sub_settlement_calc_settlement",
        "sub_invoice_draft_invoice",
        "sub_reconciliation_run_recon",
        "sub_compliance_determine_app",
        "sub_reporting_trade_blotter",
    ]
    for state_id in expected_states:
        assert state_id in states_entered, f"Expected state '{state_id}' not entered"


if __name__ == "__main__":
    pytest.main([__file__, "-v", "-s"])
