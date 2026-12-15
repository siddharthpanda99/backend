"""L2-ROUTES-06 route tests: detective thin HTTP transport (L2-EXPOSE-05).

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_l2_routes05 pattern). Flag-on comes from the
conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

Row count, precisely (from ``mechanics/detective/service_api.py``
as-read): 4 new rows on the new ``detective`` segment
(``collect_clue`` / ``deduction_report`` / ``accusation_score`` /
``case_report``, L2-EXPOSE-05 / EXP-P2-23) = 233 -> 237 routes
(pinned in test_mechanics_routes). The segment is new: the 39
pre-existing segments (live-measured 2026-12-15) contain no
``detective`` and no path collisions result.

Singleton decision (evidence-based, L2-ROUTES-06): ``detective``
stays per-request and does NOT join ``_STATEFUL_SEGMENTS``.
``DetectiveMechanicsService`` defines no ``__init__`` and no method
assigns instance state (verified as-read in ``service_api.py`` —
the only ``self`` use is the static ``_run`` logging helper; a
live introspection finds no ``self.x =`` assignments). Case / clue /
link / solution dicts are deep-copied per call and rebuilt fresh,
and the resulting case dict from ``collect-clue`` is threaded by
the caller into the next POST — exactly what the continuity test
pins (the same accusation against a fresh empty-clues case scores
0 / REJECTED, proving no clue state survives between requests).
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
DETECTIVE_URLS = (
    "collect-clue",
    "deduction-report",
    "accusation-score",
    "case-report",
)

_CLUES = (
    {"clue_id": "c1", "kind": "observe", "reliability": 1.0, "source_id": "src_1"},
    {"clue_id": "c2", "kind": "search", "reliability": 0.8, "source_id": "src_1"},
    {"clue_id": "c3", "kind": "interview", "reliability": 0.6, "source_id": "src_1"},
    {"clue_id": "c4", "kind": "forensic", "reliability": 0.4, "source_id": "src_1"},
)


def _case(clues):
    return {
        "case_id": "case_1",
        "solution_graph_ref": "sol_1",
        "suspects": ["alice", "bob", "carol"],
        "clues": clues,
        "accuse_threshold": 1.0,
        "prove_threshold": 2.0,
        "lockin_k": 3,
    }


def _full_case():
    return _case([dict(c) for c in _CLUES])


def _solution():
    return {
        "ref": "sol_1",
        "culprit_id": "bob",
        "relevance": {
            "bob": {"c1": 1.0, "c2": 0.5, "c3": 1.0, "c4": 1.0},
            "alice": {"c1": 0.5},
        },
        "correct_clues": {"bob": ["c1", "c2", "c3", "c4"], "alice": ["c1"]},
    }


def _links():
    return [
        {"link_id": "l1", "clue_ids": ["c1"], "hypothesis_id": "bob"},
        {"link_id": "l2", "clue_ids": ["c2"], "hypothesis_id": "bob"},
        {"link_id": "l3", "clue_ids": ["c3"], "hypothesis_id": "bob"},
    ]


@pytest.fixture()
def app() -> FastAPI:
    from app.modules.game_engine.routes.mechanics_router import router

    application = FastAPI()
    application.include_router(router, prefix=BASE)
    return application


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def test_detective_registered_and_segment_counted(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    paths = {r.path for r in router.routes if "POST" in (r.methods or set())}
    for suffix in DETECTIVE_URLS:
        assert f"/detective/{suffix}" in paths
    # New segment: 0 pre-existing + 4 L2-ROUTES-06. Full-router count
    # (237) is pinned in test_mechanics_routes.
    assert len([p for p in paths if p.startswith("/detective/")]) == 4
    # Singleton decision: stateless / dict-threaded, per-request
    # (see module docstring).
    assert "detective" not in _STATEFUL_SEGMENTS


def test_detective_collect_deduction_accusation_continuity(client):
    # Collect c1..c4 one POST at a time, threading the returned case
    # dict into the next request (no server-side case state).
    case = _case([])
    for clue in _CLUES:
        resp = client.post(
            f"{BASE}/detective/collect-clue",
            json={"case": case, "clue": dict(clue), "verb": clue["kind"]},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok" and body["added"] is True
        case = body["case"]
    assert [c["clue_id"] for c in case["clues"]] == ["c1", "c2", "c3", "c4"]

    # Duplicate collection is a no-op (first wins, case unchanged).
    dup = client.post(
        f"{BASE}/detective/collect-clue",
        json={"case": case, "clue": dict(_CLUES[0])},
    )
    assert dup.status_code == 200
    assert dup.json()["added"] is False
    assert dup.json()["case"] == case

    # Deduction lock-in over the board: 3 correct asserted links
    # reach lockin_k=3 for bob only.
    deduction = client.post(
        f"{BASE}/detective/deduction-report",
        json={"links": _links(), "solution": _solution()},
    )
    assert deduction.status_code == 200
    deduction_body = deduction.json()
    assert deduction_body["status"] == "ok"
    assert deduction_body["lockin_k"] == 3
    assert deduction_body["confirmed_hypotheses"] == ["bob"]

    # Accusation over the threaded case: evidence is
    # 1.0*1.0 + 0.8*0.5 + 0.6*1.0 + 0.4*1.0 = 2.4 >= prove (2.0) with
    # the lock-in cluster met -> PROVEN.
    scored = client.post(
        f"{BASE}/detective/accusation-score",
        json={
            "case": case,
            "solution": _solution(),
            "target_id": "bob",
            "links": _links(),
        },
    )
    assert scored.status_code == 200
    scored_body = scored.json()
    assert scored_body["status"] == "ok"
    assert scored_body["target_id"] == "bob"
    assert scored_body["evidence_score"] == pytest.approx(2.4)
    assert scored_body["verdict"] == "PROVEN"
    assert scored_body["allowed"] is True

    # Stateless proof: the same accusation (same links) against a
    # fresh empty-clues case scores 0 / REJECTED — the collected
    # clues above live only in the caller-threaded dict.
    unthreaded = client.post(
        f"{BASE}/detective/accusation-score",
        json={
            "case": _case([]),
            "solution": _solution(),
            "target_id": "bob",
            "links": _links(),
        },
    )
    assert unthreaded.status_code == 200
    assert unthreaded.json()["evidence_score"] == pytest.approx(0.0)
    assert unthreaded.json()["verdict"] == "REJECTED"

    # Case report composes the threaded case: per-clue rows, the
    # lock-in report restricted to player-known clues, and one
    # accusation per suspect.
    report = client.post(
        f"{BASE}/detective/case-report",
        json={"case": case, "solution": _solution(), "links": _links()},
    )
    assert report.status_code == 200
    report_body = report.json()
    assert report_body["status"] == "ok"
    assert report_body["case_id"] == "case_1"
    assert report_body["clue_count"] == 4
    assert report_body["known_clue_count"] == 4
    assert report_body["confirmed_hypotheses"] == ["bob"]
    by_target = {row["target_id"]: row for row in report_body["accusations"]}
    assert set(by_target) == {"alice", "bob", "carol"}
    assert by_target["bob"]["verdict"] == "PROVEN"
    assert by_target["carol"]["verdict"] == "REJECTED"
    assert by_target["carol"]["evidence_score"] == pytest.approx(0.0)


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")

    collect = client.post(
        f"{BASE}/detective/collect-clue",
        json={"case": _case([]), "clue": dict(_CLUES[0]), "verb": "observe"},
    )
    assert collect.status_code == 503
    assert "disabled" in collect.json()["detail"]["error"].lower()

    deduction = client.post(
        f"{BASE}/detective/deduction-report",
        json={"links": _links(), "solution": _solution()},
    )
    assert deduction.status_code == 503
    assert "disabled" in deduction.json()["detail"]["error"].lower()

    scored = client.post(
        f"{BASE}/detective/accusation-score",
        json={
            "case": _full_case(),
            "solution": _solution(),
            "target_id": "bob",
            "links": _links(),
        },
    )
    assert scored.status_code == 503
    assert "disabled" in scored.json()["detail"]["error"].lower()

    report = client.post(
        f"{BASE}/detective/case-report",
        json={"case": _full_case(), "solution": _solution(), "links": _links()},
    )
    assert report.status_code == 503
    assert "disabled" in report.json()["detail"]["error"].lower()


def test_bad_input_400_typed(client):
    # Verb must name the clue kind -> typed 400, field-tagged verb.
    verb = client.post(
        f"{BASE}/detective/collect-clue",
        json={
            "case": _case([]),
            "clue": {
                "clue_id": "c9",
                "kind": "search",
                "reliability": 0.5,
                "source_id": "s",
            },
            "verb": "observe",
        },
    )
    assert verb.status_code == 400
    verb_detail = verb.json()["detail"]
    assert verb_detail["details"]["field"] == "verb"
    assert "observe" in verb_detail["error"]

    # Unknown clue kind -> typed 400, field-tagged kind.
    kind = client.post(
        f"{BASE}/detective/collect-clue",
        json={
            "case": _case([]),
            "clue": {
                "clue_id": "c9",
                "kind": "smell",
                "reliability": 0.5,
                "source_id": "s",
            },
        },
    )
    assert kind.status_code == 400
    assert kind.json()["detail"]["details"]["field"] == "kind"

    # Accusation target must be a suspect -> typed 400, field-tagged.
    target = client.post(
        f"{BASE}/detective/accusation-score",
        json={
            "case": _full_case(),
            "solution": _solution(),
            "target_id": "mallory",
            "links": [],
        },
    )
    assert target.status_code == 400
    assert target.json()["detail"]["details"]["field"] == "target_id"

    # lockin_k must be >= 1 -> typed 400, field-tagged lockin_k.
    lockin = client.post(
        f"{BASE}/detective/deduction-report",
        json={"links": _links(), "solution": _solution(), "lockin_k": 0},
    )
    assert lockin.status_code == 400
    assert lockin.json()["detail"]["details"]["field"] == "lockin_k"
