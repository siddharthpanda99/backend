"""TF-67h project-delete cleanup route tests (real paths, tmp roots).

Pins the TF-67g F3 fix at the route level: ``DELETE /projects/{id}``
removes BOTH the ``.gengine`` document and the
``<id>.versions.jsonl`` history file (previously the history was
orphaned on disk forever). Order/semantics (see the handler
docstring): document first (typed 404/400/503 unchanged, history
untouched on those paths), then history; a history-removal failure
after the document is gone surfaces a typed 500 whose details state
the partial state (``project_deleted: true``,
``history_removed: false``) instead of a clean 204 over an orphan.

Same seams as ``test_project_versioning_routes``: both stores share
one tmp projects root; the client fixture lives in the sibling
``conftest``.
"""

import pytest

from common_lib.modules.game_engine.exceptions import TerraForgeError
from common_lib.modules.game_engine.terraforge.projects_store import ProjectStore
from common_lib.modules.game_engine.terraforge.projects_versioning_store import (
    ProjectVersioningStore,
    reset_project_versioning_store,
)

BASE = "/api/v1/game-engine/terraforge"


@pytest.fixture()
def versioned_root(tmp_path, monkeypatch):
    from common_lib.modules.game_engine.terraforge import service as service_mod

    root = tmp_path / "projects"
    projects = ProjectStore(root)
    monkeypatch.setattr(service_mod, "get_project_store", lambda: projects)
    versions = reset_project_versioning_store(root)
    return root, projects, versions


def _project_body(name: str = "Route World", seed: str = "42") -> dict:
    return {"name": name, "semantic_world": {"seed": seed}}


def _create_project(client, name: str = "Route World", seed: str = "42") -> str:
    resp = client.post(f"{BASE}/projects", json=_project_body(name=name, seed=seed))
    assert resp.status_code == 201
    return resp.json()["id"]


def _snapshot(client, pid: str, label: str):
    return client.post(f"{BASE}/projects/{pid}/versions", json={"label": label})


class TestDeleteCleanup:
    def test_delete_removes_document_and_history(self, client, versioned_root):
        root, _projects, versions = versioned_root
        pid = _create_project(client)
        assert _snapshot(client, pid, "v1").status_code == 201
        assert (root / f"{pid}.gengine").is_file()
        assert (root / f"{pid}.versions.jsonl").is_file()

        resp = client.delete(f"{BASE}/projects/{pid}")

        assert resp.status_code == 204
        assert resp.content == b""
        assert not (root / f"{pid}.gengine").exists()
        assert not (root / f"{pid}.versions.jsonl").exists()
        assert versions.load_history(pid) == []
        gone = client.get(f"{BASE}/projects/{pid}")
        assert gone.status_code == 404

    def test_delete_without_versions_file_ok(self, client, versioned_root):
        root, _projects, _versions = versioned_root
        pid = _create_project(client)
        assert (root / f"{pid}.gengine").is_file()
        assert not (root / f"{pid}.versions.jsonl").exists()

        resp = client.delete(f"{BASE}/projects/{pid}")

        assert resp.status_code == 204
        assert not (root / f"{pid}.gengine").exists()
        assert not (root / f"{pid}.versions.jsonl").exists()

    def test_delete_missing_project_404_unchanged_history_untouched(
        self, client, versioned_root
    ):
        root, projects, versions = versioned_root

        # Plain missing id: typed 404, nothing created.
        resp = client.delete(f"{BASE}/projects/nope")
        assert resp.status_code == 404
        assert resp.json()["detail"]["details"]["project_id"] == "nope"

        # Pre-existing orphan (document removed out-of-band): the
        # route's document-first step 404s before the history step,
        # so the orphan is left untouched -- pinned TF-67h
        # semantics: unchanged 404 behaviour wins over opportunistic
        # cleanup of a file whose project is already gone.
        pid = _create_project(client)
        assert _snapshot(client, pid, "v1").status_code == 201
        projects.delete(pid)  # bypass the route: leave the orphan
        assert (root / f"{pid}.versions.jsonl").is_file()

        resp = client.delete(f"{BASE}/projects/{pid}")
        assert resp.status_code == 404
        assert resp.json()["detail"]["details"]["project_id"] == pid
        assert (root / f"{pid}.versions.jsonl").is_file()
        assert len(versions.load_history(pid)) == 1

    def test_flag_off_503_and_nothing_removed(
        self, client, versioned_root, monkeypatch
    ):
        root, _projects, versions = versioned_root
        pid = _create_project(client)
        assert _snapshot(client, pid, "v1").status_code == 201

        monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
        resp = client.delete(f"{BASE}/projects/{pid}")

        assert resp.status_code == 503
        assert (root / f"{pid}.gengine").is_file()
        assert (root / f"{pid}.versions.jsonl").is_file()
        assert [r["label"] for r in versions.load_history(pid)] == ["v1"]


class TestHistoryRemovalFailure:
    def test_typed_store_failure_500_partial_state(
        self, client, versioned_root, monkeypatch
    ):
        root, _projects, _versions = versioned_root
        pid = _create_project(client)
        assert _snapshot(client, pid, "v1").status_code == 201

        def _boom(self, project_id):
            raise TerraForgeError(
                "simulated history unlink failure", {"project_id": project_id}
            )

        monkeypatch.setattr(ProjectVersioningStore, "delete_history", _boom)
        resp = client.delete(f"{BASE}/projects/{pid}")

        # Pinned TF-67h semantics: typed 500 (never a clean 204 over
        # an orphan), details state the partial state honestly.
        assert resp.status_code == 500
        details = resp.json()["detail"]["details"]
        assert details["project_id"] == pid
        assert details["project_deleted"] is True
        assert details["history_removed"] is False
        # Document really is gone; history really remains (visible).
        assert not (root / f"{pid}.gengine").exists()
        assert (root / f"{pid}.versions.jsonl").is_file()

    def test_unexpected_store_exception_also_typed_500(
        self, client, versioned_root, monkeypatch
    ):
        root, _projects, _versions = versioned_root
        pid = _create_project(client)
        assert _snapshot(client, pid, "v1").status_code == 201

        def _boom(self, project_id):
            raise RuntimeError("boom (simulated)")

        monkeypatch.setattr(ProjectVersioningStore, "delete_history", _boom)
        resp = client.delete(f"{BASE}/projects/{pid}")

        assert resp.status_code == 500
        details = resp.json()["detail"]["details"]
        assert details["project_id"] == pid
        assert details["project_deleted"] is True
        assert details["history_removed"] is False
        assert "boom" in details["error"]
        assert not (root / f"{pid}.gengine").exists()
        assert (root / f"{pid}.versions.jsonl").is_file()
