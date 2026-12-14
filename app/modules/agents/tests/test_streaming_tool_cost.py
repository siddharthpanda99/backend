"""Per-tool cost fields on the Backend ``tool_end`` SSE event.

Pins the honesty rule for ``_tool_end_cost_fields`` (the additive fields
the ``on_tool_end`` branch of ``stream_agent_generator`` now attaches):

* ``duration_ms`` is the stream's own measured tool wall-clock, present
  only when a tool start was tracked;
* ``cost_usd`` is forwarded ONLY when the tool's own JSON output reported
  a numeric cost (top-level or ``usage.cost_usd``) — absent or
  non-numeric means the field is omitted, never estimated.

Pure-helper tests: no agent graph, no provider, no DB.
"""

from __future__ import annotations

import json

from app.modules.agents.runtime.core.streaming import _tool_end_cost_fields


class TestToolEndCostFields:
    def test_measured_duration_only(self) -> None:
        assert _tool_end_cost_fields("plain output", 12.345) == {"duration_ms": 12.35}

    def test_no_start_no_duration(self) -> None:
        assert _tool_end_cost_fields("plain output", None) == {}

    def test_reported_cost_forwarded(self) -> None:
        out = json.dumps({"result": "ok", "cost_usd": 0.0025})
        fields = _tool_end_cost_fields(out, 7.0)
        assert fields == {"duration_ms": 7.0, "cost_usd": 0.0025}

    def test_nested_usage_cost_forwarded(self) -> None:
        out = json.dumps({"usage": {"cost_usd": 0.01}})
        assert _tool_end_cost_fields(out, None) == {"cost_usd": 0.01}

    def test_string_cost_omitted(self) -> None:
        out = json.dumps({"cost_usd": "0.01"})
        assert _tool_end_cost_fields(out, 3.0) == {"duration_ms": 3.0}

    def test_bool_cost_omitted(self) -> None:
        out = json.dumps({"cost_usd": True})
        assert _tool_end_cost_fields(out, None) == {}

    def test_non_json_output_has_no_cost(self) -> None:
        assert _tool_end_cost_fields("not json at all", 1.0) == {"duration_ms": 1.0}

    def test_dict_output_accepted(self) -> None:
        assert _tool_end_cost_fields({"cost_usd": 2}, 0.0) == {
            "duration_ms": 0.0,
            "cost_usd": 2.0,
        }
