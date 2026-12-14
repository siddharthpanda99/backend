"""Civilization route tests (TF-14c): minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_CIVILIZATION_ENABLED``); the flag-off test sets the
service's own env var to ``0`` (the generation-graph sibling pattern).
Fixtures mirror ``test_civ_sim_service.py`` (common_lib): the campaign
arrival geometry and the diplomacy war-grievance gate boundary.
"""

from __future__ import annotations

BASE = "/api/v1/game-engine/terraforge"

VALID_SPEC = {
    "field_division": "plain",
    "charges": ["lion"],
    "colors": ["moonlit_silver", "ember_red"],
    "border": None,
}

ARMY_STATE = {
    "units": [
        {
            "id": 1,
            "kind": "infantry",
            "strength": 100,
            "morale": 0.8,
            "pos": [0, 0],
            "owner": "A",
        }
    ],
    "supplies": 1000,
    "tick": 0,
}

# Plain-dict (JSON-shaped) terrain keys: direct row costs 2/step, every
# detour cell costs 50 (same fixture geometry as test_civ_sim_service).
TERRAIN = {"1,0": 2, "2,0": 2}
for _x in range(0, 3):
    for _y in (-1, 1):
        TERRAIN[f"{_x},{_y}"] = 50


def _diplomacy_state(
    grievance: int = 0, score: int = -10, kind: str = "neutral"
) -> dict:
    return {
        "relations": {
            "1|2": {"score": score, "kind": kind, "wars_recent": kind == "war"}
        },
        "attitudes": {"1|2": {"grievance": grievance, "hostility": 3}},
        "cooldowns": {},
        "tick": 0,
    }


def test_emblem_randomize_deterministic_seed_svg_non_empty(client):
    payload = {"seed": 42}
    first = client.post(f"{BASE}/civilization/emblem/randomize", json=payload)
    second = client.post(f"{BASE}/civilization/emblem/randomize", json=payload)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json() == second.json()  # seeded determinism
    body = first.json()
    assert body["status"] == "ok" and body["seed"] == 42
    assert body["spec"]
    assert body["svg_path"].startswith("<path")


def test_emblem_compose_200(client):
    resp = client.post(f"{BASE}/civilization/emblem/compose", json={"spec": VALID_SPEC})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["svg_path"].startswith("<path")
    assert "#D8DCE2" in body["svg_path"] and "#9C3226" in body["svg_path"]


def test_emblem_validate_problems_list(client):
    bad = {**VALID_SPEC, "colors": ["moonlit_silver", "harvest_gold"]}  # same tincture
    resp = client.post(f"{BASE}/civilization/emblem/validate", json={"spec": bad})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["valid"] is False
    assert isinstance(body["problems"], list) and body["problems"]
    assert any("contrast" in problem for problem in body["problems"])


def test_campaign_tick_fixture_arrival(client):
    step1_resp = client.post(
        f"{BASE}/civilization/campaign/tick",
        json={
            "state": ARMY_STATE,
            "orders": {"1": {"move_target": [2, 0]}},
            "terrain_costs": TERRAIN,
        },
    )
    assert step1_resp.status_code == 200
    step1 = step1_resp.json()
    assert step1["status"] == "ok"
    assert step1["state"]["units"][0]["pos"] == [1, 0]
    assert not any(event["type"] == "arrived" for event in step1["events"])

    # No new order (destination persists) -> enters (2, 0), arrives.
    step2_resp = client.post(
        f"{BASE}/civilization/campaign/tick",
        json={"state": step1["state"], "orders": {}, "terrain_costs": TERRAIN},
    )
    assert step2_resp.status_code == 200
    step2 = step2_resp.json()
    unit = step2["state"]["units"][0]
    assert unit["pos"] == [2, 0]
    assert any(
        event["type"] == "arrived" and event["unit_id"] == 1
        for event in step2["events"]
    )
    assert step2["state"]["tick"] == 2


def test_diplomacy_relation_symmetric(client):
    state = _diplomacy_state(score=-42)
    forward = client.post(
        f"{BASE}/civilization/diplomacy/relation",
        json={"a": 1, "b": 2, "state": state},
    )
    reverse = client.post(
        f"{BASE}/civilization/diplomacy/relation",
        json={"a": 2, "b": 1, "state": state},
    )
    assert forward.status_code == 200 and reverse.status_code == 200
    fwd, rev = forward.json(), reverse.json()
    assert fwd["score"] == -42 and fwd["kind"] == "rival"
    assert rev["score"] == fwd["score"] and rev["kind"] == fwd["kind"]  # symmetric


def test_diplomacy_resolve_war_gate(client):
    below = client.post(
        f"{BASE}/civilization/diplomacy/resolve",
        json={
            "state": _diplomacy_state(grievance=49),
            "action": "war",
            "actor": 1,
            "target": 2,
        },
    )
    assert below.status_code == 200
    below_body = below.json()
    assert below_body["event"]["type"] == "action_rejected"
    assert below_body["event"]["reason"] == "insufficient_grievance"
    assert below_body["event"]["grievance"] == 49
    assert below_body["state"]["relations"]["1|2"]["kind"] == "neutral"

    passes = client.post(
        f"{BASE}/civilization/diplomacy/resolve",
        json={
            "state": _diplomacy_state(grievance=50),
            "action": "war",
            "actor": 1,
            "target": 2,
        },
    )
    assert passes.status_code == 200
    passes_body = passes.json()
    assert passes_body["event"]["type"] == "war_declared"
    assert passes_body["state"]["relations"]["1|2"]["kind"] == "war"


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_CIVILIZATION_ENABLED", "0")
    resp = client.post(f"{BASE}/civilization/emblem/randomize", json={"seed": 42})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_CIVILIZATION_ENABLED"


def test_bad_input_400_typed(client):
    resp = client.post(f"{BASE}/civilization/campaign/tick", json={})
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"]
    assert isinstance(detail["details"], dict)
