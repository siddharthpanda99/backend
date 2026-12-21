"""
Agentic Chat Flow Integration Tests — LIVE SERVER ONLY, OPT-IN (``live`` marker).

Demoted per R3.1: this module is excluded by default
(``pytest.ini`` addopts carries ``-m "not live"``). Run it explicitly with
``-m live`` only against a dedicated, non-hot-reloading server — never
against the shared dev server (watchfiles restarts make results
unreliable). The default, in-process suite is
``test_chat_routes_inprocess.py`` in this directory (FastAPI ``TestClient``
against the agentic-chat router, no socket, no live server), backed by the
dispatch-level tests in
``common_lib/modules/agentic_chat/tests/test_dispatch.py``.

Verified real routes (session router mounted at prefix ``/runtime`` under the
agents router ``/api/v1/agents`` in ``app/modules/agents/routes/index.py``;
session create is ``POST ""`` and smart chat is ``POST /chat`` there):

- create session: ``POST /api/v1/agents/runtime`` (SessionCreate body)
- smart chat:     ``POST /api/v1/agents/runtime/chat`` (SmartChatRequest
  ``{session_id, message, conversation_id?, attachments?, options?}`` —
  always an SSE stream of ``{"event_type", ...}`` data frames)

In-process equivalents (no server) live in
``common_lib/modules/agentic_chat/tests/test_dispatch.py`` and exercise the
deterministic dispatch wired into ``EmbeddableChatInterface.send_message``.

Tests the complete agentic flow: intent detection → planning → search → research →
LLM reasoning (tool-calling) → review → format → synthesize

Uses real LLM calls, real tool execution against ETRM/LCA services,
real memory/knowledge base, and verifies rich output rendering.
"""

import asyncio
import json
import logging
import os
import pytest
from datetime import datetime
from typing import Any, Dict, List, Optional
from uuid import uuid4

# Test configuration — opt-in live suite (see module docstring / R3.1).
pytestmark = [pytest.mark.integration, pytest.mark.live]

# ─── Test Configuration ──────────────────────────────────────────────────────

# LLM Configuration for integration tests
LLM_CONFIG = {
    "model": os.getenv("TEST_LLM_MODEL", "anthropic:claude-sonnet-4-6"),
    "temperature": 0.2,
    "max_tokens": 8000,
    "timeout": 120,
}

# Test data fixtures
ETRM_TEST_TRADES = [
    {
        "counterparty": "BP Energy",
        "commodity": "NG",
        "location": "HENRY_HUB",
        "quantity": 10000,
        "unit": "MMBtu",
        "price": 4.50,
        "currency": "USD",
        "trade_date": "2024-01-15",
        "delivery_start": "2024-02-01",
        "delivery_end": "2024-02-28",
        "trade_type": "physical",
        "portfolio": "Gas Trading",
    },
    {
        "counterparty": "Shell Trading",
        "commodity": "POWER",
        "location": "ERCOT_HOUSTON",
        "quantity": 50,
        "unit": "MW",
        "price": 65.00,
        "currency": "USD",
        "trade_date": "2024-01-16",
        "delivery_start": "2024-02-01",
        "delivery_end": "2024-02-28",
        "trade_type": "financial",
        "portfolio": "Power Trading",
    },
]

# ETRM Tool names (matching @node wrappers in common_lib.modules.app_builder.usecases.apps.etrm.core)
ETRM_TOOLS = {
    "trade_capture": "etrm.trade.capture",
    "trade_record_event": "etrm.trade.record_event",
    "trade_lifecycle": "etrm.trade.record_event",  # for lifecycle events
    "curve_build": "etrm.curve.build",
    "curve_refresh": "etrm.curve.refresh",
    "valuation": "etrm.valuation.run",
    "risk_run": "etrm.risk.run",
    "risk_var": "etrm.risk.run",
    "risk_stress": "etrm.risk.run",
    "position_engine": "etrm.position.generate",
    "position_report": "etrm.position.generate",
    "market_data": "etrm.marketdata.ingest_observation",
    "market_data_query": "etrm.marketdata.ingest_observation",
    "pricing_evaluate": "etrm.pricing.evaluate_formula",
    "valuation_freeze": "etrm.valuation.freeze_inputs",
    "limit_calculate": "etrm.limit.calculate_utilisation",
    "credit_check_pre_trade": "etrm.credit.check_pre_trade",
    "credit_calculate_exposure": "etrm.credit.calculate_exposure",
    "settlement_calculate": "etrm.settlement.calculate",
    "reconciliation_match": "etrm.reconciliation.match_trade_vs_confirmation",
    "reconciliation_level": "etrm.reconciliation.level_trade_vs_confirmation",
    "compliance_check": "etrm.compliance.check",
    "contract_generate_confirmation": "etrm.contract.generate_confirmation",
    "contract_upsert": "etrm.contract.upsert_contract",
    "master_agreement_upsert": "etrm.contract.upsert_master_agreement",
    "participant_list": "etrm.participant.list",
    "reference_upsert_product": "etrm.reference.upsert_product",
    "reference_upsert_commodity": "etrm.reference.upsert_commodity",
    "reference_upsert_location": "etrm.reference.upsert_location",
    "reference_upsert_market_calendar": "etrm.reference.upsert_market_calendar",
    "reference_upsert_market_rule": "etrm.reference.upsert_market_rule",
    "reference_upsert_pricing_definition": "etrm.reference.upsert_pricing_definition",
    "reference_upsert_index": "etrm.reference.upsert_index",
    "report_run": "etrm.report.run",
    "pnl_run": "etrm.pnl.run",
    "invoice_generate": "etrm.invoice.generate",
    "payment_process": "etrm.payment.process",
    "payment_reconcile": "etrm.payment.reconcile",
    "collateral_manage": "etrm.collateral.manage",
    "storage_manage": "etrm.storage.manage",
    "dispute_manage": "etrm.dispute.manage",
    "ensure_schema": "etrm.ensure_schema",
    "events_publish": "etrm.events.publish",
    "explain_result": "etrm.explain",
    "flags_manage": "etrm.flags.manage",
    "health_check": "etrm.health",
    "vocabulary_list": "etrm.list_vocabulary",
    "vocabulary_extend": "etrm.extend_vocabulary",
    "reproduce_calculation": "etrm.reproduce",
    "structured_products": "etrm.structured.decompose",
    "validation_check": "etrm.validate",
}

# LCA Tool names (matching @node wrappers in common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core)
LCA_TOOLS = {
    "calculate": "lca.calculate",
    "create_scenario": "lca.create_scenario",
    "resolve_parameters": "lca.resolve_parameters",
    "monte_carlo": "lca.run_monte_carlo",
    "sensitivity_analysis": "lca.run_sensitivity_analysis",
    "set_parameter": "lca.set_parameter",
    "analyze_contributions": "lca.analyze_contributions",
    "explain_result": "lca.explain_result",
    "extend_vocabulary": "lca.extend_vocabulary",
    "generate_sankey": "lca.generate_sankey",
    "health": "lca.health",
    "list_vocabulary": "lca.list_vocabulary",
    "reproduce_calculation": "lca.reproduce_calculation",
    "validate_model": "lca.validate_model",
    "aggregate_costs": "lca.aggregate_costs",
    "aggregate_social": "lca.aggregate_social",
    "build_epd_report": "lca.build_epd_report",
    "export_dataset": "lca.export_dataset",
    "import_dataset": "lca.import_dataset",
    "suggest_mappings": "lca.suggest_mappings",
    "apply_links": "lca.apply_links",
    "create_exchange": "lca.create_exchange",
    "create_flow": "lca.create_flow",
    "create_process": "lca.create_process",
    "create_product_system": "lca.create_product_system",
    "search_flows": "lca.search_flows",
    "suggest_links": "lca.suggest_links",
    "suggest_mappings": "lca.suggest_mappings",
    "apply_links": "lca.apply_links",
    "aggregate_costs": "lca.aggregate_costs",
    "aggregate_social": "lca.aggregate_social",
    "build_epd_report": "lca.build_epd_report",
    "validate_model": "lca.validate_model",
    "run_sensitivity_analysis": "lca.run_sensitivity_analysis",
    "run_monte_carlo": "lca.run_monte_carlo",
    "explain_result": "lca.explain_result",
    "create_scenario": "lca.create_scenario",
    "resolve_parameters": "lca.resolve_parameters",
    "suggest_mappings": "lca.suggest_mappings",
    "apply_links": "lca.apply_links",
    "create_exchange": "lca.create_exchange",
    "create_flow": "lca.create_flow",
    "create_process": "lca.create_process",
    "create_product_system": "lca.create_product_system",
    "search_flows": "lca.search_flows",
    "suggest_links": "lca.suggest_links",
}

LCA_TEST_PRODUCT_SYSTEMS = [
    {
        "name": "Aluminum Can Production",
        "processes": [
            "bauxite_mining",
            "alumina_refining",
            "aluminum_smelting",
            "can_forming",
        ],
        "functional_unit": "1 kg aluminum cans",
        "expected_impacts": ["climate_change", "acidification", "eutrophication"],
    },
    {
        "name": "EV Battery Pack",
        "processes": [
            "lithium_extraction",
            "cathode_production",
            "cell_assembly",
            "pack_integration",
        ],
        "functional_unit": "1 kWh battery capacity",
        "expected_impacts": ["climate_change", "resource_depletion", "toxicity"],
    },
]

# ─── Helper Classes ──────────────────────────────────────────────────────────


class AgenticChatTestClient:
    """Test client for the agentic chat interface."""

    def __init__(self, base_url: str = "http://localhost:8000"):
        self.base_url = base_url
        self.session_id = None
        self.conversation_id = None
        self.trace_ids: List[str] = []

    async def _ensure_session(self):
        """Create a session if one doesn't exist."""
        if self.session_id is not None:
            return

        import httpx

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True) as client:
            # Verified: session router is mounted under /runtime (prefix in
            # app/modules/agents/routes/index.py) and create is POST "" there.
            response = await client.post(
                f"{self.base_url}/api/v1/agents/runtime",
                json={
                    "name": "Integration Test Session",
                    "user_id": "test_user",
                    "agent_id": "agentic_loop",
                    "model_id": "nvidia/nemotron-3-ultra-550b-a55b",
                    "engine": "vllm",
                },
            )
            response.raise_for_status()
            data = response.json()
            self.session_id = data["id"]

    async def chat(
        self, message: str, config: Optional[Dict] = None, stream: bool = True
    ) -> Dict[str, Any]:
        """Send a chat message and get response using the agentic loop endpoint."""
        import httpx

        # Ensure we have a session
        await self._ensure_session()

        # Use the agentic loop session chat endpoint
        payload = {
            "session_id": self.session_id,
            "message": message,
            "conversation_id": self.conversation_id,
            "attachments": [],
            "options": config or {},
        }

        async with httpx.AsyncClient(timeout=180.0) as client:
            if stream:
                return await self._chat_stream(client, payload)
            else:
                return await self._chat_sync(client, payload)

    async def _chat_sync(self, client: httpx.AsyncClient, payload: Dict) -> Dict:
        # Verified: POST /chat under the /runtime session router ALWAYS
        # streams SSE (StreamingResponse in session_routes.smart_chat), so
        # the "sync" path parses the same stream instead of expecting JSON.
        data = await self._chat_stream(client, payload)
        self._update_conversation(data)
        return data

    async def _chat_stream(self, client: httpx.AsyncClient, payload: Dict) -> Dict:
        """Handle streaming response from agentic loop."""
        full_response = ""
        blocks = []
        tool_calls = []
        tool_results = []
        trace_id = None
        model = None

        async with client.stream(
            "POST",
            f"{self.base_url}/api/v1/agents/runtime/chat",
            json=payload,
        ) as response:
            response.raise_for_status()
            async for line in response.aiter_lines():
                if line.startswith("data: "):
                    import json

                    event = json.loads(line[6:])
                    if event.get("event_type") == "token":
                        full_response += event.get("data", "")
                    elif event.get("event_type") in ("direct_response", "plan_ready"):
                        # Real smart_chat emits these instead of raw tokens.
                        full_response += event.get("message", "")
                    elif event.get("event_type") == "tool_call":
                        tool_calls.append(event.get("data", {}))
                    elif event.get("event_type") == "tool_result":
                        tool_results.append(event.get("data", {}))
                    elif event.get("event_type") == "block":
                        blocks.append(event.get("data", {}))
                    elif event.get("event_type") == "trace_id":
                        trace_id = event.get("data", "")
                    elif event.get("event_type") == "model":
                        model = event.get("data", "")
                    elif event.get("event_type") == "complete":
                        trace_id = event.get("trace_id", trace_id)
                        break

        return {
            "response": full_response,
            "blocks": blocks,
            "tool_calls": tool_calls,
            "tool_results": tool_results,
            "trace_id": trace_id or str(uuid4()),
            "conversation_id": self.conversation_id,
            "model": model,
            "tokens": None,
        }

    def _update_conversation(self, data: Dict) -> None:
        if data.get("conversation_id"):
            self.conversation_id = data["conversation_id"]
        if data.get("trace_id"):
            self.trace_ids.append(data["trace_id"])

    def get_conversation_history(self) -> Dict:
        return {
            "session_id": self.session_id,
            "conversation_id": self.conversation_id,
            "trace_ids": self.trace_ids,
        }


# ─── Test Fixtures ────────────────────────────────────────────────────────────


@pytest.fixture(scope="session")
def event_loop():
    """Create event loop for async tests."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest.fixture(scope="session")
async def chat_client():
    """Create chat client for integration tests."""
    base_url = os.getenv("TEST_API_BASE_URL", "http://localhost:8000")
    test_client = AgenticChatTestClient(base_url)

    # Verify service is available
    import httpx

    async with httpx.AsyncClient() as http_client:
        try:
            resp = await http_client.get(
                f"{base_url}/api/v1/agentic-chat/health", timeout=5.0
            )
            assert resp.status_code == 200
        except Exception as e:
            pytest.skip(f"Agentic chat service not available at {base_url}: {e}")

    return test_client


@pytest.fixture
async def etrm_context(chat_client):
    """Set up ETRM-specific context for tests."""
    # Enable ETRM tools using actual @node wrapper names
    yield {
        "tools": [
            ETRM_TOOLS["trade_capture"],
            ETRM_TOOLS["curve_build"],
            ETRM_TOOLS["valuation"],
            ETRM_TOOLS["risk_run"],
            ETRM_TOOLS["position_engine"],
            ETRM_TOOLS["market_data"],
            ETRM_TOOLS["credit_check_pre_trade"],
            ETRM_TOOLS["settlement_calculate"],
            ETRM_TOOLS["reconciliation_match"],
            ETRM_TOOLS["pricing_evaluate"],
        ],
        "knowledge_base": {"enabled": True, "domains": ["etrm", "energy", "trading"]},
    }


@pytest.fixture
async def lca_context(chat_client):
    """Set up LCA-specific context for tests."""
    yield {
        "tools": [
            LCA_TOOLS["calculate"],
            LCA_TOOLS["run_monte_carlo"],
            LCA_TOOLS["run_sensitivity_analysis"],
            LCA_TOOLS["validate_model"],
            LCA_TOOLS["build_epd_report"],
            LCA_TOOLS["create_scenario"],
            LCA_TOOLS["resolve_parameters"],
            LCA_TOOLS["generate_sankey"],
            LCA_TOOLS["analyze_contributions"],
            LCA_TOOLS["explain_result"],
            LCA_TOOLS["health"],
        ],
        "knowledge_base": {
            "enabled": True,
            "domains": ["lca", "sustainability", "environment"],
        },
    }


# ─── ETRM Integration Tests ──────────────────────────────────────────────────


class TestETRMTradeCapture:
    """Test ETRM trade capture through agentic flow."""

    @pytest.mark.asyncio
    async def test_capture_simple_gas_trade(self, chat_client, etrm_context):
        """Test capturing a simple natural gas trade."""
        message = (
            "Capture a trade for BP Energy: 10000 MMBtu of natural gas "
            "at Henry Hub for $4.50/MMBtu, delivery February 2024, "
            "physical trade, portfolio Gas Trading"
        )

        result = await chat_client.chat(
            message,
            config={
                "tools": etrm_context["tools"],
                "knowledge_base": etrm_context["knowledge_base"],
                "system_prompt": "You are an ETRM expert. Capture trades accurately with all required fields.",
            },
        )

        # Verify response structure
        assert result.get("response"), "Should have text response"
        assert result.get("trace_id"), "Should have trace ID for debugging"

        # Verify tool was called
        tool_calls = result.get("tool_calls", [])
        assert len(tool_calls) > 0, "Should have called etrm.trade.capture tool"

        # Check for trade_capture tool
        trade_capture_calls = [
            tc for tc in tool_calls if tc.get("name") == ETRM_TOOLS["trade_capture"]
        ]
        assert len(trade_capture_calls) > 0, "Should call etrm.trade.capture"

        # Verify tool result
        tool_results = result.get("tool_results", [])
        capture_results = [
            tr
            for tr in tool_results
            if tr.get("tool_call_id") in [tc.get("id") for tc in trade_capture_calls]
        ]
        assert len(capture_results) > 0, "Should have tool result for trade capture"

        for cr in capture_results:
            assert cr.get("success") == True, (
                f"Trade capture should succeed: {cr.get('error')}"
            )
            result_data = cr.get("result", {})
            assert "trade_id" in result_data, "Should return trade_id"
            assert "status" in result_data, "Should return status"

        # Verify rich output
        blocks = result.get("blocks", [])
        assert len(blocks) > 0, "Should have rich UI blocks"

        # Check for confirmation card/table
        card_blocks = [
            b
            for b in blocks
            if b.get("component_id") in ["card", "stat_card", "simple_table"]
        ]
        assert len(card_blocks) > 0, "Should render confirmation as rich UI"

        logging.info(f"Trade capture test passed. Trace: {result.get('trace_id')}")

    @pytest.mark.asyncio
    async def test_capture_power_trade_with_validation(self, chat_client, etrm_context):
        """Test capturing a power trade with implicit validation."""
        message = (
            "I need to book a financial power trade: Shell Trading, 50 MW "
            "at ERCOT Houston hub, $65/MWh, delivery February 2024, "
            "financial swap, portfolio Power Trading"
        )

        result = await chat_client.chat(
            message, config={"tools": etrm_context["tools"]}
        )

        # Verify tool was called correctly
        tool_calls = result.get("tool_calls", [])
        trade_capture_calls = [
            tc for tc in tool_calls if tc.get("name") == ETRM_TOOLS["trade_capture"]
        ]
        assert len(trade_capture_calls) > 0

        # Verify trade type was understood as financial
        for tc in trade_capture_calls:
            args = tc.get("arguments", {})
            trade_data = args.get("trade_data", {})
            assert trade_data.get("trade_type") in ["financial", "swap"], (
                f"Expected financial trade type, got: {trade_data.get('trade_type')}"
            )

        logging.info(f"Power trade capture test passed")


class TestETRMCurveConstruction:
    """Test ETRM forward curve construction."""

    @pytest.mark.asyncio
    async def test_build_natural_gas_curve(self, chat_client, etrm_context):
        """Test building a natural gas forward curve."""
        message = (
            "Build a forward curve for natural gas at Henry Hub "
            "for 12 months starting February 2024. Use current market data."
        )

        result = await chat_client.chat(
            message, config={"tools": etrm_context["tools"]}
        )

        # Verify curve build tool was called
        tool_calls = result.get("tool_calls", [])
        curve_calls = [
            tc for tc in tool_calls if tc.get("name") == ETRM_TOOLS["curve_build"]
        ]
        assert len(curve_calls) > 0, "Should call etrm.curve.build"

        # Verify rich output with curve data
        blocks = result.get("blocks", [])
        table_blocks = [
            b
            for b in blocks
            if b.get("component_id") in ["rich_table", "simple_table", "ultragrid"]
        ]
        assert len(table_blocks) > 0, "Should render curve as table"

        # Check curve data in response
        response = result.get("response", "").lower()
        assert any(
            term in response for term in ["curve", "forward", "henry hub", "month"]
        ), "Response should mention curve details"

        logging.info(f"Curve build test passed")


class TestETRMValuationAndRisk:
    """Test ETRM valuation and risk calculations."""

    @pytest.mark.asyncio
    async def test_portfolio_valuation(self, chat_client, etrm_context):
        """Test portfolio MTM valuation."""
        message = (
            "Run valuation for the Gas Trading portfolio as of today. "
            "Show MTM, P&L by trade, and total portfolio value."
        )

        result = await chat_client.chat(
            message, config={"tools": etrm_context["tools"]}
        )

        # Verify valuation tool called
        tool_calls = result.get("tool_calls", [])
        val_calls = [
            tc for tc in tool_calls if tc.get("name") == ETRM_TOOLS["valuation"]
        ]
        assert len(val_calls) > 0

        # Check for stat cards with values
        blocks = result.get("blocks", [])
        stat_blocks = [
            b
            for b in blocks
            if b.get("component_id")
            in ["stat_card", "stat_card_row", "key_value_cards"]
        ]
        assert len(stat_blocks) > 0, "Should show valuation as stat cards"

    @pytest.mark.asyncio
    async def test_var_risk_calculation(self, chat_client, etrm_context):
        """Test VaR risk calculation."""
        message = (
            "Calculate VaR for the Gas Trading portfolio at 95% confidence "
            "level. Also run stress test for extreme price scenarios."
        )

        result = await chat_client.chat(
            message, config={"tools": etrm_context["tools"]}
        )

        # Verify risk tools called
        tool_calls = result.get("tool_calls", [])
        risk_calls = [
            tc
            for tc in tool_calls
            if tc.get("name") in [ETRM_TOOLS["risk_run"], ETRM_TOOLS["position_engine"]]
        ]
        assert len(risk_calls) > 0

        # Should show risk metrics
        blocks = result.get("blocks", [])
        assert len(blocks) > 0


class TestETRMPositionAndMarketData:
    """Test position reporting and market data queries."""

    @pytest.mark.asyncio
    async def test_position_report(self, chat_client, etrm_context):
        """Test position engine query."""
        message = (
            "Show current positions for Gas Trading portfolio by commodity, "
            "location, and tenor. Include net quantities."
        )

        result = await chat_client.chat(
            message, config={"tools": etrm_context["tools"]}
        )

        tool_calls = result.get("tool_calls", [])
        pos_calls = [
            tc for tc in tool_calls if tc.get("name") == ETRM_TOOLS["position_engine"]
        ]
        assert len(pos_calls) > 0

        # Should show positions as table
        blocks = result.get("blocks", [])
        table_blocks = [
            b
            for b in blocks
            if b.get("component_id") in ["rich_table", "simple_table", "ultragrid"]
        ]
        assert len(table_blocks) > 0

    @pytest.mark.asyncio
    async def test_market_data_query(self, chat_client, etrm_context):
        """Test market data query."""
        message = (
            "Get current market data for natural gas at Henry Hub, "
            "TTF, and NBP. Show spot, forwards, and volatility."
        )

        result = await chat_client.chat(
            message, config={"tools": etrm_context["tools"]}
        )

        tool_calls = result.get("tool_calls", [])
        mkt_calls = [
            tc for tc in tool_calls if tc.get("name") == ETRM_TOOLS["market_data"]
        ]
        assert len(mkt_calls) > 0

        # Should show market data
        blocks = result.get("blocks", [])
        assert len(blocks) > 0


# ─── LCA Integration Tests ──────────────────────────────────────────────────


class TestLCACalculation:
    """Test LCA calculations through agentic flow."""

    @pytest.mark.asyncio
    async def test_full_lca_calculation(self, chat_client, lca_context):
        """Test full LCA calculation for aluminum cans."""
        message = (
            "Calculate full LCA for aluminum can production: "
            "1 kg aluminum cans, using EF 3.0 method. "
            "Include inventory, impact assessment, and interpretation."
        )

        result = await chat_client.chat(
            message,
            config={
                "tools": lca_context["tools"],
                "knowledge_base": lca_context["knowledge_base"],
                "system_prompt": "You are an LCA expert. Perform calculations accurately per ISO 14040/44.",
            },
        )

        # Verify LCA calculate tool called
        tool_calls = result.get("tool_calls", [])
        lca_calls = [
            tc for tc in tool_calls if tc.get("name") == LCA_TOOLS["calculate"]
        ]
        assert len(lca_calls) > 0

        # Should show LCI and LCIA results
        blocks = result.get("blocks", [])
        assert len(blocks) > 0

        # Check for impact category breakdown
        response = result.get("response", "").lower()
        assert any(
            term in response
            for term in ["climate change", "co2", "impact", "category", "kg co2"]
        ), "Should mention impact categories"

        logging.info(f"LCA calculation test passed. Trace: {result.get('trace_id')}")

    @pytest.mark.asyncio
    async def test_lci_calculation_only(self, chat_client, lca_context):
        """Test Life Cycle Inventory calculation only."""
        message = (
            "Calculate just the Life Cycle Inventory (LCI) for EV battery pack: "
            "1 kWh battery capacity. Show all elementary flows with quantities."
        )

        result = await chat_client.chat(message, config={"tools": lca_context["tools"]})

        tool_calls = result.get("tool_calls", [])
        lci_calls = [
            tc for tc in tool_calls if tc.get("name") == LCA_TOOLS["calculate"]
        ]
        assert len(lci_calls) > 0

        # Should show flow table
        blocks = result.get("blocks", [])
        table_blocks = [
            b
            for b in blocks
            if b.get("component_id") in ["rich_table", "simple_table", "ultragrid"]
        ]
        assert len(table_blocks) > 0


class TestLCAUncertaintyAndSensitivity:
    """Test Monte Carlo and sensitivity analysis."""

    @pytest.mark.asyncio
    async def test_monte_carlo_analysis(self, chat_client, lca_context):
        """Test Monte Carlo uncertainty analysis."""
        message = (
            "Run Monte Carlo uncertainty analysis for aluminum can LCA "
            "with 5000 iterations. Show convergence and statistical summary "
            "for climate change impact category."
        )

        result = await chat_client.chat(message, config={"tools": lca_context["tools"]})

        tool_calls = result.get("tool_calls", [])
        mc_calls = [
            tc for tc in tool_calls if tc.get("name") == LCA_TOOLS["monte_carlo"]
        ]
        assert len(mc_calls) > 0

        # Should show statistical summary
        blocks = result.get("blocks", [])
        stat_blocks = [
            b
            for b in blocks
            if b.get("component_id") in ["stat_card", "stat_card_row", "chart"]
        ]
        assert len(stat_blocks) > 0

        # Check for convergence info
        response = result.get("response", "").lower()
        assert any(
            term in response
            for term in ["convergence", "mean", "std", "percentile", "95%", "5000"]
        ), "Should show convergence statistics"

    @pytest.mark.asyncio
    async def test_sensitivity_analysis(self, chat_client, lca_context):
        """Test sensitivity analysis."""
        message = (
            "Run sensitivity analysis for EV battery LCA using Tornado method. "
            "Show top 10 most influential parameters for climate change impact."
        )

        result = await chat_client.chat(message, config={"tools": lca_context["tools"]})

        tool_calls = result.get("tool_calls", [])
        sens_calls = [
            tc
            for tc in tool_calls
            if tc.get("name") == LCA_TOOLS["sensitivity_analysis"]
        ]
        assert len(sens_calls) > 0

        # Should show tornado chart
        blocks = result.get("blocks", [])
        chart_blocks = [b for b in blocks if b.get("component_id") == "chart"]
        assert len(chart_blocks) > 0


class TestLCAValidationAndReporting:
    """Test LCA validation and EPD generation."""

    @pytest.mark.asyncio
    async def test_model_validation(self, chat_client, lca_context):
        """Test 4-level LCA model validation."""
        message = (
            "Validate the aluminum can LCA model at level 4 (full ISO compliance). "
            "Check mass/energy balance, data quality, and PCR conformance."
        )

        result = await chat_client.chat(message, config={"tools": lca_context["tools"]})

        tool_calls = result.get("tool_calls", [])
        val_calls = [
            tc for tc in tool_calls if tc.get("name") == LCA_TOOLS["validate_model"]
        ]
        assert len(val_calls) > 0

        # Should show validation report
        blocks = result.get("blocks", [])
        assert len(blocks) > 0

    @pytest.mark.asyncio
    async def test_epd_generation(self, chat_client, lca_context):
        """Test EPD generation."""
        message = (
            "Generate EPD for aluminum cans based on LCA results. "
            "Use EN 15804 format with modules A1-A3, A4, A5, B, C, D. "
            "Declared unit: 1 kg aluminum cans."
        )

        result = await chat_client.chat(message, config={"tools": lca_context["tools"]})

        tool_calls = result.get("tool_calls", [])
        epd_calls = [
            tc for tc in tool_calls if tc.get("name") == LCA_TOOLS["build_epd_report"]
        ]
        assert len(epd_calls) > 0

        # Should show EPD modules
        blocks = result.get("blocks", [])
        assert len(blocks) > 0


# ─── Cross-Domain Tests ─────────────────────────────────────────────────────


class TestCrossDomainQueries:
    """Test queries that span ETRM and LCA domains."""

    @pytest.mark.asyncio
    async def test_carbon_intensity_comparison(self, chat_client):
        """Compare carbon intensity of gas vs LCA of alternatives."""
        message = (
            "Compare the carbon intensity of natural gas power generation "
            "(using ETRM market data for gas prices and efficiency) vs "
            "renewable alternatives using LCA data. "
            "Show kg CO2/MWh for each option."
        )

        result = await chat_client.chat(
            message,
            config={
                "tools": [
                    ETRM_TOOLS["market_data"],
                    ETRM_TOOLS["curve_build"],
                    LCA_TOOLS["calculate"],
                    LCA_TOOLS["calculate"],
                ],
                "knowledge_base": {
                    "enabled": True,
                    "domains": ["etrm", "lca", "energy"],
                },
            },
        )

        # Should use both ETRM and LCA tools
        tool_calls = result.get("tool_calls", [])
        etrm_calls = [tc for tc in tool_calls if tc.get("name", "").startswith("etrm.")]
        lca_calls = [tc for tc in tool_calls if tc.get("name", "").startswith("lca.")]

        assert len(etrm_calls) > 0, "Should use ETRM tools"
        assert len(lca_calls) > 0, "Should use LCA tools"

        # Should show comparison
        blocks = result.get("blocks", [])
        assert len(blocks) > 0

        logging.info(
            f"Cross-domain test used {len(etrm_calls)} ETRM and {len(lca_calls)} LCA tools"
        )


class TestMemoryAndKnowledgeBase:
    """Test memory and knowledge base integration."""

    @pytest.mark.asyncio
    async def test_contextual_memory(self, chat_client, etrm_context):
        """Test that chat remembers context across messages."""
        # First message
        result1 = await chat_client.chat(
            "Capture a trade for BP: 5000 MMBtu NG at Henry Hub $4.25, "
            "delivery March 2024, physical, Gas Trading portfolio",
            config={"tools": etrm_context["tools"]},
        )

        # Follow-up referencing previous trade
        result2 = await chat_client.chat(
            "Now book a similar trade but for 10000 MMBtu at $4.30. "
            "Use the same counterparty and location as before.",
            config={"tools": etrm_context["tools"]},
        )

        # Second trade should reference first
        tool_calls = result2.get("tool_calls", [])
        capture_calls = [
            tc for tc in tool_calls if tc.get("name") == ETRM_TOOLS["trade_capture"]
        ]
        assert len(capture_calls) > 0

        # Check that trade data references previous context
        for tc in capture_calls:
            trade_data = tc.get("arguments", {}).get("trade_data", {})
            # Should have inferred counterparty/location from context
            assert trade_data.get("counterparty") in ["BP", "BP Energy", "BP"]

    @pytest.mark.asyncio
    async def test_knowledge_base_query(self, chat_client):
        """Test querying knowledge base for domain info."""
        message = (
            "What are the key differences between ISO 14040 and ISO 14044 "
            "for LCA? And what does EF 3.0 method cover?"
        )

        result = await chat_client.chat(
            message,
            config={
                "tools": ["knowledge_engine.search"],
                "knowledge_base": {"enabled": True, "domains": ["lca", "standards"]},
            },
        )

        # Should use knowledge search
        tool_calls = result.get("tool_calls", [])
        kb_calls = [
            tc for tc in tool_calls if tc.get("name") == "knowledge_engine.search"
        ]
        assert len(kb_calls) > 0

        # Should provide informative response
        response = result.get("response", "")
        assert len(response) > 100, "Should provide substantial answer"
        assert "14040" in response or "14044" in response


class TestRichOutputRendering:
    """Test various rich output formats."""

    @pytest.mark.asyncio
    async def test_table_rendering(self, chat_client, etrm_context):
        """Test that tabular data renders as rich tables."""
        message = (
            "Show me a comparison table of all trades in Gas Trading portfolio "
            "for January 2024 with columns: Trade ID, Counterparty, Commodity, "
            "Quantity, Price, Delivery Period, MTM"
        )

        result = await chat_client.chat(
            message, config={"tools": etrm_context["tools"]}
        )

        blocks = result.get("blocks", [])
        table_blocks = [
            b
            for b in blocks
            if b.get("component_id") in ["rich_table", "simple_table", "ultragrid"]
        ]
        assert len(table_blocks) > 0, "Should render as table"

        # Check table structure
        for tb in table_blocks:
            data = tb.get("data", {})
            assert "headers" in data or "columns" in data
            assert "rows" in data

    @pytest.mark.asyncio
    async def test_chart_rendering(self, chat_client, etrm_context):
        """Test that time series data renders as charts."""
        message = (
            "Plot the forward curve for natural gas at Henry Hub "
            "for the next 12 months as a line chart."
        )

        result = await chat_client.chat(
            message, config={"tools": etrm_context["tools"]}
        )

        blocks = result.get("blocks", [])
        chart_blocks = [b for b in blocks if b.get("component_id") == "chart"]
        assert len(chart_blocks) > 0, "Should render chart"

        for cb in chart_blocks:
            data = cb.get("data", {})
            assert data.get("type") in ["line", "bar", "area"]

    @pytest.mark.asyncio
    async def test_stat_cards_rendering(self, chat_client, etrm_context):
        """Test that KPIs render as stat cards."""
        message = (
            "Show key metrics for Gas Trading portfolio: "
            "Total MTM, Total P&L, VaR 95%, Total Volume, Number of Trades"
        )

        result = await chat_client.chat(
            message, config={"tools": etrm_context["tools"]}
        )

        blocks = result.get("blocks", [])
        stat_blocks = [
            b
            for b in blocks
            if b.get("component_id")
            in ["stat_card", "stat_card_row", "key_value_cards"]
        ]
        assert len(stat_blocks) > 0, "Should render stat cards"

    @pytest.mark.asyncio
    async def test_sankey_diagram_lca(self, chat_client, lca_context):
        """Test Sankey diagram for LCA flow visualization."""
        message = (
            "Generate a Sankey diagram showing the flow of materials "
            "and energy through the aluminum can product system. "
            "Show process flow from bauxite to finished cans."
        )

        result = await chat_client.chat(message, config={"tools": lca_context["tools"]})

        tool_calls = result.get("tool_calls", [])
        sankey_calls = [
            tc for tc in tool_calls if tc.get("name") == LCA_TOOLS["generate_sankey"]
        ]
        assert len(sankey_calls) > 0

        blocks = result.get("blocks", [])
        # Sankey might render as chart or custom component
        assert len(blocks) > 0


# ─── End-to-End Scenario Tests ──────────────────────────────────────────────


class TestEndToEndScenarios:
    """Test complete real-world scenarios."""

    @pytest.mark.asyncio
    async def test_daily_trading_workflow(self, chat_client, etrm_context):
        """Test complete daily trading workflow."""
        # Step 1: Capture morning trades
        result1 = await chat_client.chat(
            "Good morning! I need to capture these overnight trades:\n"
            "1. BP Energy - 15000 MMBtu NG Henry Hub $4.20 physical Feb 2024\n"
            "2. Shell - 75 MW POWER ERCOT_HOUSTON $62.50 financial Feb 2024\n"
            "3. Total - 20000 MMBtu NG TTF $12.50 physical Mar 2024",
            config={"tools": etrm_context["tools"]},
        )

        assert result1.get("tool_calls"), "Should capture trades"

        # Step 2: Build curves
        result2 = await chat_client.chat(
            "Now build forward curves for NG at Henry Hub and TTF, "
            "and POWER at ERCOT Houston for 6 months",
            config={"tools": etrm_context["tools"]},
        )

        assert any(
            tc.get("name") == ETRM_TOOLS["curve_build"]
            for tc in result2.get("tool_calls", [])
        )

        # Step 3: Run valuation
        result3 = await chat_client.chat(
            "Run MTM valuation for all three portfolios: Gas Trading, "
            "Power Trading, and European Gas. Show P&L breakdown.",
            config={"tools": etrm_context["tools"]},
        )

        assert any(
            tc.get("name") == ETRM_TOOLS["valuation"]
            for tc in result3.get("tool_calls", [])
        )

        # Step 4: Risk report
        result4 = await chat_client.chat(
            "Generate daily risk report: VaR 95% and 99%, stress test "
            "for gas price shock +50%, power price shock -30%. "
            "Show position limits utilization.",
            config={"tools": etrm_context["tools"]},
        )

        risk_calls = [
            tc
            for tc in result4.get("tool_calls", [])
            if tc.get("name") in [ETRM_TOOLS["risk_run"], ETRM_TOOLS["position_engine"]]
        ]
        assert len(risk_calls) > 0

        logging.info("Daily trading workflow test passed")

    @pytest.mark.asyncio
    async def test_lca_project_workflow(self, chat_client, lca_context):
        """Test complete LCA project workflow."""
        # Step 1: Define product system
        result1 = await chat_client.chat(
            "Create a product system for PET bottle production: "
            "1 kg PET bottles, including PET resin production, "
            "bottle molding, and packaging. Use processes from ecoinvent.",
            config={"tools": lca_context["tools"]},
        )

        # Step 2: Run calculation
        result2 = await chat_client.chat(
            "Calculate full LCA using EF 3.0 method. Show all impact categories "
            "with characterization, normalization, and weighting.",
            config={"tools": lca_context["tools"]},
        )

        # Step 3: Uncertainty analysis
        result3 = await chat_client.chat(
            "Run Monte Carlo with 10000 iterations for climate change impact. "
            "Check convergence and show 95% confidence interval.",
            config={"tools": lca_context["tools"]},
        )

        # Step 4: Generate EPD
        result4 = await chat_client.chat(
            "Generate EPD per EN 15804 for 1 kg PET bottles. "
            "Modules A1-A3, A4, A5, C1-C4, D. Program operator: EPD International.",
            config={"tools": lca_context["tools"]},
        )

        # Verify all steps used appropriate tools
        all_tools = set()
        for r in [result1, result2, result3, result4]:
            for tc in r.get("tool_calls", []):
                all_tools.add(tc.get("name"))

        expected_tools = {
            LCA_TOOLS["calculate"],
            LCA_TOOLS["monte_carlo"],
            LCA_TOOLS["build_epd_report"],
        }
        assert expected_tools.issubset(all_tools), (
            f"Missing tools: {expected_tools - all_tools}"
        )

        logging.info("LCA project workflow test passed")


# ─── Performance and Stress Tests ────────────────────────────────────────────


class TestPerformance:
    """Test performance under load."""

    @pytest.mark.asyncio
    async def test_concurrent_queries(self, chat_client, etrm_context):
        """Test handling multiple concurrent queries."""
        queries = [
            "What's the current Henry Hub spot price?",
            "Show Gas Trading portfolio positions",
            "Build NG Henry Hub curve for 12 months",
            "Run VaR for Gas Trading at 95%",
            "Get market data for NG at Henry Hub, TTF, NBP",
        ]

        # Send all queries concurrently
        tasks = [
            chat_client.chat(q, config={"tools": etrm_context["tools"]})
            for q in queries
        ]

        results = await asyncio.gather(*tasks, return_exceptions=True)

        # All should succeed
        for i, result in enumerate(results):
            if isinstance(result, Exception):
                pytest.fail(f"Query {i} failed: {result}")
            assert result.get("response"), f"Query {i} should have response"
            assert result.get("trace_id"), f"Query {i} should have trace_id"

        logging.info(f"Concurrent queries test passed: {len(results)} queries")


# ─── Test Runner ────────────────────────────────────────────────────────────

if __name__ == "__main__":
    # Configure logging
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    )

    # Run tests
    pytest.main(
        [
            __file__,
            "-v",
            "--tb=short",
            "-x",  # Stop on first failure
            "--asyncio-mode=auto",
        ]
    )
