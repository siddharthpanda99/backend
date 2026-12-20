# Agentic Chat Integration Tests

Integration tests for the agentic chat interface with ETRM and LCA usecases.

## Overview

These tests verify the complete agentic flow:
1. **Intent Detection** - Classify user messages
2. **Planning** - Generate execution plans
3. **Search/Research** - Query knowledge bases and external sources
4. **LLM Reasoning** - Tool-calling with structured output
5. **Review** - Validate outputs
6. **Format** - Render rich UI blocks
7. **Synthesize** - Produce final response

## Test Categories

| Marker | Description |
|--------|-------------|
| `etrm` | ETRM (Energy Trading & Risk Management) tests |
| `lca` | LCA (Life Cycle Assessment) tests |
| `cross_domain` | Tests spanning ETRM + LCA |
| `memory` | Memory/knowledge base integration |
| `rich_output` | Rich UI block rendering (tables, charts, cards) |
| `performance` | Concurrent query handling |

## Prerequisites

1. **Backend services running** at `http://localhost:8000` (or set `TEST_API_BASE_URL`)
2. **LLM API keys** configured in environment:
   - `ANTHROPIC_API_KEY` (for Claude)
   - `OPENAI_API_KEY` (for GPT)
3. **Database** with ETRM and LCA seed data loaded
4. **Feature flags enabled** for ETRM/LCA tools

## Running Tests

```bash
# Run all integration tests
cd Backend Monorepo/Backend
pytest tests/integration/agentic_chat/ -v

# Run only ETRM tests
pytest tests/integration/agentic_chat/ -v -m etrm

# Run only LCA tests
pytest tests/integration/agentic_chat/ -v -m lca

# Run cross-domain tests
pytest tests/integration/agentic_chat/ -v -m cross_domain

# Run with specific LLM
TEST_LLM_MODEL=anthropic:claude-sonnet-4-6 pytest tests/integration/agentic_chat/ -v

# Run with custom base URL
TEST_API_BASE_URL=http://staging:8000 pytest tests/integration/agentic_chat/ -v
```

## Test Configuration

### Environment Variables

| Variable | Default | Description |
|----------|---------|-------------|
| `TEST_API_BASE_URL` | `http://localhost:8000` | Base URL for API |
| `TEST_LLM_MODEL` | `anthropic:claude-sonnet-4-6` | LLM model to use |
| `ANTHROPIC_API_KEY` | - | Anthropic API key |
| `OPENAI_API_KEY` | - | OpenAI API key |

### Feature Flags Required

The following feature flags must be enabled for tests to pass:

**ETRM:**
- `etrm.enabled=true`
- `etrm.trade_capture=true`
- `etrm.curve_construction=true`
- `etrm.valuation=true`
- `etrm.risk=true`
- `etrm.position_engine=true`
- `etrm.market_data=true`

**LCA:**
- `life_cycle_assessment.enabled=true`
- `life_cycle_assessment.inventory=true`
- `life_cycle_assessment.impact_assessment=true`
- `life_cycle_assessment.monte_carlo=true`
- `life_cycle_assessment.sensitivity=true`
- `life_cycle_assessment.validation=true`

## Test Structure

```
test_agentic_flow_integration.py
├── Fixtures
│   ├── chat_client - HTTP client for API
│   ├── etrm_context - ETRM tool config
│   └── lca_context - LCA tool config
├── TestETRMTradeCapture
├── TestETRMCurveConstruction
├── TestETRMValuationAndRisk
├── TestETRMPositionAndMarketData
├── TestLCACalculation
├── TestLCAUncertaintyAndSensitivity
├── TestLCAValidationAndReporting
├── TestCrossDomainQueries
├── TestMemoryAndKnowledgeBase
├── TestRichOutputRendering
├── TestEndToEndScenarios
└── TestPerformance
```

## Expected Test Behavior

Each test:
1. Sends a natural language query to the chat endpoint
2. Verifies the agentic flow executes correctly
2. Checks that appropriate tools are called
3. Verifies tool results are successful
4. Validates rich output rendering (tables, charts, cards)
5. Checks conversation context is maintained

## Troubleshooting

### Common Issues

| Issue | Solution |
|-------|----------|
| `Connection refused` | Ensure backend is running on port 8000 |
| `Tool not found` | Verify feature flags are enabled |
| `LLM timeout` | Increase timeout or use faster model |
| `Database error` | Run seed scripts for ETRM/LCA |

### Debugging

Enable debug logging:
```bash
pytest tests/integration/agentic_chat/ -v -s --log-cli-level=DEBUG
```

Check trace IDs in test output for debugging agentic flow execution.