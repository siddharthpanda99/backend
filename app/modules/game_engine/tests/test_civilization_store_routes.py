"""Civilization store route tests (TF-14f): minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_CIVILIZATION_ENABLED``); the flag-off test sets the
service's own env var to ``0`` (the TF-14c sibling pattern in
``test_civilization_routes.py``).

Tmp-root strategy (as-read from the TF-14e request models): the
``*_Req`` models carry ``root_dir`` and the thin handlers pass it
through verbatim to ``CivilizationMechanicsService`` /
``CivilizationStore(root_dir)``, so tests pass ``str(tmp_path)`` in
the JSON body — no monkeypatch of the store default root constant is
needed, and the default ``GENERATED_CONTENT/terraforge_civ`` root is
never written.

Load semantics under test (as-read in the TF-14e service): a load on a
world that was never saved is 200 with ``state: null``, not a 404.
"""

from __future__ import annotations

BASE = "/api/v1/game-engine/terraforge"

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


def test_campaign_save_load_roundtrip_http(client, tmp_path):
    root = str(tmp_path)
    saved = client.post(
        f"{BASE}/civilization/store/save-campaign",
        json={"world_id": "world_1", "state": ARMY_STATE, "root_dir": root},
    )
    assert saved.status_code == 200
    assert saved.json() == {"status": "ok", "state": ARMY_STATE}
    # The store really persisted under the tmp root (not an echo).
    assert (tmp_path / "campaign_world_1.json").is_file()

    loaded = client.post(
        f"{BASE}/civilization/store/load-campaign",
        json={"world_id": "world_1", "root_dir": root},
    )
    assert loaded.status_code == 200
    assert loaded.json() == {"status": "ok", "state": ARMY_STATE}


def test_diplomacy_save_load_roundtrip_http(client, tmp_path):
    root = str(tmp_path)
    state = _diplomacy_state(grievance=50)
    saved = client.post(
        f"{BASE}/civilization/store/save-diplomacy",
        json={"world_id": "world_1", "state": state, "root_dir": root},
    )
    assert saved.status_code == 200
    assert saved.json() == {"status": "ok", "state": state}
    assert (tmp_path / "diplomacy_world_1.json").is_file()

    loaded = client.post(
        f"{BASE}/civilization/store/load-diplomacy",
        json={"world_id": "world_1", "root_dir": root},
    )
    assert loaded.status_code == 200
    assert loaded.json() == {"status": "ok", "state": state}


def test_load_missing_returns_200_null_state(client, tmp_path):
    root = str(tmp_path)
    campaign = client.post(
        f"{BASE}/civilization/store/load-campaign",
        json={"world_id": "world_1", "root_dir": root},
    )
    assert campaign.status_code == 200
    assert campaign.json() == {"status": "ok", "state": None}

    diplomacy = client.post(
        f"{BASE}/civilization/store/load-diplomacy",
        json={"world_id": "world_1", "root_dir": root},
    )
    assert diplomacy.status_code == 200
    assert diplomacy.json() == {"status": "ok", "state": None}


def test_snapshot_combined_and_partial_none(client, tmp_path):
    root = str(tmp_path)
    client.post(
        f"{BASE}/civilization/store/save-campaign",
        json={"world_id": "world_1", "state": ARMY_STATE, "root_dir": root},
    )
    snap = client.post(
        f"{BASE}/civilization/store/snapshot",
        json={"world_id": "world_1", "root_dir": root},
    )
    assert snap.status_code == 200
    assert snap.json() == {
        "status": "ok",
        "campaign": ARMY_STATE,
        "diplomacy": None,
    }

    dip = _diplomacy_state(grievance=50)
    client.post(
        f"{BASE}/civilization/store/save-diplomacy",
        json={"world_id": "world_1", "state": dip, "root_dir": root},
    )
    snap = client.post(
        f"{BASE}/civilization/store/snapshot",
        json={"world_id": "world_1", "root_dir": root},
    )
    assert snap.status_code == 200
    body = snap.json()
    assert body["status"] == "ok"
    assert body["campaign"] == ARMY_STATE
    assert body["diplomacy"] == dip


def test_delete_idempotent(client, tmp_path):
    root = str(tmp_path)
    client.post(
        f"{BASE}/civilization/store/save-campaign",
        json={"world_id": "world_1", "state": ARMY_STATE, "root_dir": root},
    )
    client.post(
        f"{BASE}/civilization/store/save-diplomacy",
        json={
            "world_id": "world_1",
            "state": _diplomacy_state(),
            "root_dir": root,
        },
    )

    deleted = client.post(
        f"{BASE}/civilization/store/delete",
        json={"world_id": "world_1", "root_dir": root},
    )
    assert deleted.status_code == 200
    assert deleted.json() == {
        "status": "ok",
        "campaign_removed": True,
        "diplomacy_removed": True,
    }
    assert not (tmp_path / "campaign_world_1.json").exists()
    assert not (tmp_path / "diplomacy_world_1.json").exists()

    # Idempotent: a repeat delete is success-noop with false booleans.
    again = client.post(
        f"{BASE}/civilization/store/delete",
        json={"world_id": "world_1", "root_dir": root},
    )
    assert again.status_code == 200
    assert again.json() == {
        "status": "ok",
        "campaign_removed": False,
        "diplomacy_removed": False,
    }


def test_traversal_world_id_400_field(client, tmp_path):
    root = str(tmp_path)
    for path, payload in (
        (
            "/civilization/store/save-campaign",
            {"world_id": "../x", "state": ARMY_STATE, "root_dir": root},
        ),
        (
            "/civilization/store/load-campaign",
            {"world_id": "../x", "root_dir": root},
        ),
        (
            "/civilization/store/snapshot",
            {"world_id": "../x", "root_dir": root},
        ),
    ):
        resp = client.post(f"{BASE}{path}", json=payload)
        assert resp.status_code == 400, path
        detail = resp.json()["detail"]
        assert detail["error"]
        assert detail["details"]["field"] == "world_id", path
    assert not list(tmp_path.iterdir())  # nothing escaped/written


def test_flag_off_503(client, monkeypatch, tmp_path):
    monkeypatch.setenv("GAME_MECHANICS_CIVILIZATION_ENABLED", "0")
    resp = client.post(
        f"{BASE}/civilization/store/save-campaign",
        json={
            "world_id": "world_1",
            "state": ARMY_STATE,
            "root_dir": str(tmp_path),
        },
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_CIVILIZATION_ENABLED"
    assert not list(tmp_path.iterdir())  # nothing written while disabled
