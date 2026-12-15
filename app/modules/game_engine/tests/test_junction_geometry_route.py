"""Networks junction-geometry route tests (L2-ROUTES-09): minimal app, real services.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1``); the flag-off test sets
``GAME_ENGINE_ENABLED=0`` -- the networks service gates ONLY on that
flag (``_require_enabled`` in ``networks/service_api.py`` as-read; no
``TERRAFORGE_*`` sub-flag exists for this segment). The graph fixture
mirrors the hand-computed crossroads anchor in
``common_lib/.../terraforge/tests/test_travel_networks_junction_geometry.py``
(EXP-NET-04): centre ``c`` degree 4 at-grade, four settlement terminals.

Live imported counts measured 2026-12-15: 118 routes total (117
before this slice + 1), 97 POST (96 + 1), pinned below. Singleton
verdict: ``NetworksMechanicsService`` defines no ``__init__`` and no
method assigns instance state (``_run`` is a static logging helper),
so the segment stays per-request via ``_networks_service`` (the
TF-12g ``_journeys_service`` precedent) -- no singleton.
"""

from __future__ import annotations

import copy

BASE = "/api/v1/game-engine/terraforge"
NEW_PATH = "/networks/junction-geometry"


def _node(node_id, kind="junction", x=0.5, y=0.5):
    return {"id": node_id, "kind": kind, "x": x, "y": y}


def _edge(edge_id, from_node, to_node, points):
    return {
        "id": edge_id,
        "mode": "road",
        "road_class": "collector",
        "from_node": from_node,
        "to_node": to_node,
        "points": points,
    }


def _crossroads() -> dict:
    return {
        "nodes": [
            _node("c", x=0.5, y=0.5),
            _node("e", kind="settlement", x=0.9, y=0.5),
            _node("w", kind="settlement", x=0.1, y=0.5),
            _node("n", kind="settlement", x=0.5, y=0.9),
            _node("s", kind="settlement", x=0.5, y=0.1),
        ],
        "edges": [
            _edge("e_east", "c", "e", [[0.5, 0.5], [0.9, 0.5]]),
            _edge("e_west", "w", "c", [[0.1, 0.5], [0.5, 0.5]]),
            _edge("e_north", "c", "n", [[0.5, 0.5], [0.5, 0.9]]),
            _edge("e_south", "s", "c", [[0.5, 0.1], [0.5, 0.5]]),
        ],
        "interchanges": [],
    }


def _post(client, graph):
    return client.post(f"{BASE}{NEW_PATH}", json={"graph": graph})


def test_junction_geometry_registered_counts_and_no_duplicates():
    from app.modules.game_engine.routes.terraforge_router import router

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    # Measured live totals (117/96 pre-slice + 1) and no duplicate registration.
    assert len(router.routes) == 118
    assert len(post_paths) == 97
    assert len(paths) == len(post_paths)
    assert NEW_PATH in paths
    # Segment totals: networks 0 pre-existing + 1; journeys rows intact.
    assert len([p for p in paths if p.startswith("/networks/")]) == 1
    assert "/journeys/build" in paths and "/journeys/summarize" in paths


def test_junction_geometry_crossroads_continuity_200(client):
    graph = _crossroads()
    snapshot = copy.deepcopy(graph)
    resp = _post(client, graph)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["counts"] == {
        "node_count": 5,
        "edge_count": 4,
        "junction_count": 1,
        "geometry_point_count": 0,
        "terminal_count": 4,
        "isolated_count": 0,
        "sharp_angle_warning_count": 0,
        "switchback_segment_count": 0,
    }
    (junction,) = body["junctions"]
    assert junction["node_id"] == "c"
    assert junction["junction_kind"] == "at_grade"
    assert junction["degree"] == 4

    # Stateless continuity: the same graph POSTed again yields the same
    # report, and the caller's fixture is never mutated.
    again = _post(client, graph)
    assert again.status_code == 200
    assert again.json()["junctions"] == body["junctions"]
    assert again.json()["counts"] == body["counts"]
    assert graph == snapshot


def test_junction_geometry_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = _post(client, _crossroads())
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_ENGINE_ENABLED"


def test_junction_geometry_bad_graph_dangling_edge_400_typed(client):
    bad = _crossroads()
    bad["edges"][0]["to_node"] = "ghost"
    resp = _post(client, bad)
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "ghost" in detail["error"]
    assert isinstance(detail["details"], dict)
    assert detail["details"]["field"] == "edges"
    assert detail["details"]["edge_id"] == "e_east"
    assert detail["details"]["node_id"] == "ghost"
