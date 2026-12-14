"""Journeys mechanics route tests (TF-12g): minimal app, real services.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_JOURNEYS_ENABLED``); the flag-off test sets the
service's own env var to ``0`` (the TF-80b/TF-80f sibling pattern).
Graph fixtures mirror the TF-12f service test's hand-summed line
fixture A-B-C-D (road then rail, mode switch at C, E isolated)
from ``common_lib/.../terraforge/tests/test_journeys_service.py``.
"""

from __future__ import annotations

import pytest

BASE = "/api/v1/game-engine/terraforge"

# TF-12f line fixture: A-B-C-D, road then rail with the mode switch
# at C, E isolated (unreachable goals land there). world_size_m=1000:
# distances 300+100 road, 300 rail; durations norm_len x weight
# (road 1.0, rail 0.7) x hours_per_cost.


def _nodes() -> dict:
    return {
        "A": {"x": 0.0, "y": 0.0, "elev_m": 10.0},
        "B": {"x": 0.3, "y": 0.0, "elev_m": 60.0},
        "C": {"x": 0.4, "y": 0.0, "elev_m": 50.0},
        "D": {"x": 0.7, "y": 0.0, "elev_m": 110.0},
        "E": {"x": 0.9, "y": 0.0},
    }


def _edges() -> list[dict]:
    return [
        {"id": "e-ab", "mode": "road", "from_node": "A", "to_node": "B"},
        {"id": "e-bc", "mode": "road", "from_node": "B", "to_node": "C"},
        {"id": "e-cd", "mode": "rail", "from_node": "C", "to_node": "D"},
    ]


def _build_payload(start_id: str = "A", goal_id: str = "D") -> dict:
    return {
        "graph_nodes": _nodes(),
        "edges": _edges(),
        "start_id": start_id,
        "goal_id": goal_id,
        "world_size_m": 1000.0,
    }


def _build_ok(client, **kwargs):
    resp = client.post(f"{BASE}/journeys/build", json=_build_payload(**kwargs))
    assert resp.status_code == 200
    return resp.json()


def test_build_journey_grouped_legs_200(client):
    body = _build_ok(client)
    assert body["status"] == "ok"
    assert body["journey"] is not None

    # Legs grouped: road A->C over e-ab+e-bc, rail C->D over e-cd.
    legs = body["journey"]["legs"]
    assert len(legs) == 2
    road, rail = legs
    assert road["mode"] == "road"
    assert (road["from_node"], road["to_node"]) == ("A", "C")
    assert road["edge_ids"] == ["e-ab", "e-bc"]
    assert road["distance_m"] == pytest.approx(400.0)
    assert road["duration_h"] == pytest.approx(0.4)
    assert road["elevation_gain_m"] == pytest.approx(50.0)
    assert rail["mode"] == "rail"
    assert (rail["from_node"], rail["to_node"]) == ("C", "D")
    assert rail["edge_ids"] == ["e-cd"]
    assert rail["distance_m"] == pytest.approx(300.0)
    assert rail["duration_h"] == pytest.approx(0.21)
    assert rail["elevation_gain_m"] == pytest.approx(60.0)

    assert body["journey"]["total_distance_m"] == pytest.approx(700.0)
    assert body["journey"]["total_duration_h"] == pytest.approx(0.61)
    assert body["journey"]["modes_used"] == ["road", "rail"]
    assert body["summary"] == {
        "leg_count": 2,
        "mode_switches": 1,
        "longest_leg_mode": "road",
        "total_duration_h": pytest.approx(0.61),
    }


def test_summarize_journey_200_roundtrip(client):
    built = _build_ok(client)
    resp = client.post(f"{BASE}/journeys/summarize", json={"journey": built["journey"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body == {
        "status": "ok",
        "leg_count": 2,
        "mode_switches": 1,
        "longest_leg_mode": "road",
        "total_duration_h": pytest.approx(0.61),
    }


def test_build_journey_unreachable_200_journey_null(client):
    # As-read service semantics: unreachable is a normal 200 result
    # (status/journey/summary verbatim), not an HTTP error.
    resp = client.post(
        f"{BASE}/journeys/build", json=_build_payload(start_id="A", goal_id="E")
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "unreachable"
    assert body["journey"] is None
    assert body["summary"] is None


def _assert_flag_off(resp):
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_JOURNEYS_ENABLED"


def test_journeys_flag_off_503(client, monkeypatch):
    journey = _build_ok(client)["journey"]  # built before the flag is off
    monkeypatch.setenv("GAME_MECHANICS_JOURNEYS_ENABLED", "0")
    _assert_flag_off(client.post(f"{BASE}/journeys/build", json=_build_payload()))
    _assert_flag_off(
        client.post(f"{BASE}/journeys/summarize", json={"journey": journey})
    )


def test_bad_graph_unknown_start_400_typed(client):
    resp = client.post(f"{BASE}/journeys/build", json=_build_payload(start_id="ZZZ"))
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "ZZZ" in detail["error"]
    assert isinstance(detail["details"], dict)
    assert detail["details"]["field"] == "start_id"
    assert detail["details"]["node_id"] == "ZZZ"
