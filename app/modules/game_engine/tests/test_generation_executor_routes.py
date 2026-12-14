"""Generation-graph executor route tests (TF-44c): minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_GENERATION_GRAPH_ENABLED``); flag-off sets the
service's own env var to ``0`` (the generation-graph sibling pattern).

Handlers cross HTTP as DATA: ``handler_kinds`` binds each stage kind
to a builtin pure kind (``constant`` / ``add`` / ``concat``) — no
callables on the wire.
"""

from __future__ import annotations

BASE = "/api/v1/game-engine/terraforge"

DIAMOND_STAGES = [
    {"stage_id": "d", "kind": "demo.add", "params": {}, "depends_on": ["b", "c"]},
    {"stage_id": "c", "kind": "demo.add", "params": {"delta": 2}, "depends_on": ["a"]},
    {"stage_id": "b", "kind": "demo.add", "params": {"delta": 1}, "depends_on": ["a"]},
    {"stage_id": "a", "kind": "demo.src", "params": {"value": 1}},
]
DIAMOND_HANDLER_KINDS = {"demo.src": "constant", "demo.add": "add"}

CHAIN_STAGES = [
    {"stage_id": "a", "kind": "demo.src", "params": {"value": 1}},
    {"stage_id": "b", "kind": "demo.add", "params": {"delta": 10}, "depends_on": ["a"]},
    {"stage_id": "c", "kind": "demo.add", "params": {"delta": 1}, "depends_on": ["b"]},
]


def test_execute_plan_diamond_200(client):
    resp = client.post(
        f"{BASE}/generation-graph/execute-plan",
        json={
            "stages": DIAMOND_STAGES,
            "rerun_stage_ids": ["d", "c", "a", "b"],
            "initial_outputs": {"a": 0, "b": 0, "c": 0, "d": 0},
            "handler_kinds": DIAMOND_HANDLER_KINDS,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    # a=1 (constant), b=a+1=2, c=a+2=3, d=b+c=5 (add).
    assert body["outputs"] == {"a": 1, "b": 2, "c": 3, "d": 5}
    assert body["executed"] == ["a", "b", "c", "d"]
    assert body["skipped_locked"] == []
    assert [e["stage_id"] for e in body["events"]] == ["a", "b", "c", "d"]


def test_execute_partial_lock_shield_200(client):
    resp = client.post(
        f"{BASE}/generation-graph/execute-partial",
        json={
            "stages": CHAIN_STAGES,
            "changed_stage_ids": ["a"],
            "locks": [{"stage_id": "b", "locked": True}],
            "initial_outputs": {"a": 0, "b": 555, "c": 666},
            "handler_kinds": DIAMOND_HANDLER_KINDS,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["plan"]["rerun_stage_ids"] == ["a"]
    assert body["plan"]["skipped_locked_stage_ids"] == ["b"]
    assert body["executed"] == ["a"]
    assert body["skipped_locked"] == ["b"]
    # Locked b preserves its authored output; shield-only dependent c never ran.
    assert body["outputs"]["b"] == 555
    assert body["outputs"]["c"] == 666


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_GENERATION_GRAPH_ENABLED", "0")
    resp = client.post(
        f"{BASE}/generation-graph/execute-plan",
        json={
            "stages": DIAMOND_STAGES,
            "rerun_stage_ids": ["a"],
            "handler_kinds": DIAMOND_HANDLER_KINDS,
        },
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_GENERATION_GRAPH_ENABLED"

    resp2 = client.post(
        f"{BASE}/generation-graph/execute-partial",
        json={"stages": CHAIN_STAGES, "changed_stage_ids": ["a"]},
    )
    assert resp2.status_code == 503


def test_bad_stage_400_typed(client):
    # Stage without an id -> typed executor InvalidArgumentError -> 400.
    resp = client.post(
        f"{BASE}/generation-graph/execute-plan",
        json={
            "stages": [{"kind": "constant", "params": {"value": 1}}],
            "rerun_stage_ids": ["a"],
        },
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"]
    assert isinstance(detail["details"], dict)


def test_unknown_handler_kind_400_typed(client):
    resp = client.post(
        f"{BASE}/generation-graph/execute-plan",
        json={
            "stages": DIAMOND_STAGES,
            "rerun_stage_ids": ["a"],
            "handler_kinds": {"demo.src": "bogus-kind"},
        },
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "bogus-kind" in detail["error"]
    assert detail["details"]["field"] == "handler_kinds"
    assert detail["details"]["available_handler_kinds"] == ["constant", "add", "concat"]
