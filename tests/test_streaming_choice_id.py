"""HITL decision resume: choice_id must persist into approved_actions entries.

The UI decision payload may carry ``choice_id`` (the picked choice among
proposals). The streaming handler must store it on the approved_actions
entry it writes to graph state, and omit it entirely when absent so
existing approve/modify flows are unchanged.
"""

from __future__ import annotations

from app.modules.agents.runtime.core.streaming import _build_approved_action


def test_choice_id_persisted_when_present():
    decision = {
        "action": "approve",
        "tool": "web.search",
        "tool_input": {"query": "x"},
        "request_id": "req-1",
        "choice_id": "choice-42",
    }

    approved = _build_approved_action(decision)

    assert approved["choice_id"] == "choice-42"
    assert approved["tool"] == "web.search"
    assert approved["tool_input"] == {"query": "x"}
    assert approved["request_id"] == "req-1"
    assert approved["approved_at"]


def test_choice_id_omitted_when_absent():
    decision = {
        "action": "approve",
        "tool": "web.search",
        "tool_input": {"query": "x"},
        "request_id": "req-1",
    }

    approved = _build_approved_action(decision)

    assert "choice_id" not in approved
    assert approved["tool"] == "web.search"
    assert approved["request_id"] == "req-1"
