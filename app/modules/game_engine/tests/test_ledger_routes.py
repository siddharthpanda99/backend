"""TF-ECON-03b: economy ledger-persistence thin routes.

Mounts ONLY the mechanics router at ``/api/v1/game-engine/mechanics``
(the test_mechanics_routes pattern: local ``app``/``client`` fixtures
shadow the terraforge conftest fixtures; flag-on comes from the
conftest autouse fixture). Every ledger root is a pytest ``tmp_path``
passed as ``root_dir`` — the default ``GENERATED_CONTENT`` ledger is
never written by these tests.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics/economy"


@pytest.fixture()
def app() -> FastAPI:
    from app.modules.game_engine.routes.mechanics_router import router

    application = FastAPI()
    application.include_router(router, prefix="/api/v1/game-engine/mechanics")
    return application


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def _entry(kind, amount, actor_from, actor_to, txn):
    return {
        "kind": kind,
        "amount": amount,
        "currency": "caps",
        "actor_from": actor_from,
        "actor_to": actor_to,
        "client_txn_id": txn,
    }


def test_ledger_append_200_shape(client, tmp_path):
    resp = client.post(
        f"{BASE}/ledger-append",
        json={
            "entry": _entry("faucet", 100.0, "system:faucet", "alice", "t1"),
            "root_dir": str(tmp_path),
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["entry"]["seq"] == 1
    assert body["entry"]["actor_to"] == "alice"
    assert body["ledger_path"].endswith("economy_ledger.jsonl")
    assert body["snapshot_path"].endswith("economy_ledger.jsonl.snapshot.json")
    assert (tmp_path / "economy_ledger.jsonl").is_file()


def test_ledger_replay_200_balances(client, tmp_path):
    root = str(tmp_path)
    client.post(
        f"{BASE}/ledger-append",
        json={
            "entry": _entry("faucet", 100.0, "system:faucet", "alice", "t1"),
            "root_dir": root,
        },
    )
    client.post(
        f"{BASE}/ledger-append",
        json={
            "entry": _entry("transfer", 30.0, "alice", "bob", "t2"),
            "root_dir": root,
        },
    )
    resp = client.post(f"{BASE}/ledger-replay", json={"root_dir": root})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["last_seq"] == 2
    # Hand: alice 70, bob 30, faucet -100.
    assert body["balances"] == {
        "alice": {"caps": 70.0},
        "bob": {"caps": 30.0},
        "system:faucet": {"caps": -100.0},
    }


def test_ledger_snapshot_and_verify_200(client, tmp_path):
    root = str(tmp_path)
    client.post(
        f"{BASE}/ledger-append",
        json={
            "entry": _entry("faucet", 40.0, "system:faucet", "alice", "t1"),
            "root_dir": root,
        },
    )
    snap = client.post(f"{BASE}/ledger-snapshot", json={"root_dir": root})
    assert snap.status_code == 200
    snap_body = snap.json()
    assert snap_body["snapshot"]["last_seq"] == 1
    assert snap_body["snapshot"]["balances"] == {
        "system:faucet": {"caps": -40.0},
        "alice": {"caps": 40.0},
    }
    assert (tmp_path / "economy_ledger.jsonl.snapshot.json").is_file()

    verify = client.post(f"{BASE}/ledger-verify", json={"root_dir": root})
    assert verify.status_code == 200
    verify_body = verify.json()
    assert verify_body["ok"] is True
    assert verify_body["last_seq"] == 1
    assert verify_body["head_hash"] == snap_body["snapshot"]["head_hash"]


def test_ledger_flag_off_503(client, tmp_path, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/ledger-append",
        json={
            "entry": _entry("faucet", 1.0, "system:faucet", "alice", "t1"),
            "root_dir": str(tmp_path),
        },
    )
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()


def test_ledger_bad_entry_400_field(client, tmp_path):
    resp = client.post(
        f"{BASE}/ledger-append",
        json={
            "entry": _entry("bogus-kind", 1.0, "a", "b", "bad"),
            "root_dir": str(tmp_path),
        },
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "entry"
    assert not (tmp_path / "economy_ledger.jsonl").exists()


def test_ledger_bad_root_dir_400_field(client):
    resp = client.post(
        f"{BASE}/ledger-replay",
        json={"root_dir": "/etc/ledger-evil"},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "root_dir"


def test_ledger_verify_missing_file_400(client, tmp_path):
    resp = client.post(
        f"{BASE}/ledger-verify", json={"root_dir": str(tmp_path / "fresh")}
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "root_dir"
    assert detail["details"]["foundation_error"] == "LedgerMissingFileError"
