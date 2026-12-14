"""TF-67e project-version restore route tests (real paths, tmp roots).

Same seams as ``test_project_versioning_routes`` (TF-67b): both
stores share one tmp projects root (projects store monkeypatched
into the service module; versioning-store singleton reset to the
same root). The client fixture lives in the sibling ``conftest``.

Pinned conventions (see the router TF-67e section): restore ->
200 ``{project_id, restored_from_version_id, new_version}`` where
the new record is labelled ``restore:<short>`` with
``parent_id`` = the restored-from id and the restored content;
missing project -> typed 404 (``details.project_id``, checked
before any version lookup); unknown version -> typed 400
(``details.field == "version_id"``); projects flag off -> 503.
"""

import pytest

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


def _restore(client, pid: str, version_id: str):
    return client.post(f"{BASE}/projects/{pid}/versions/{version_id}/restore")


class TestRestoreFlow:
    def test_restore_200_overwrites_current_and_versions_the_restore(
        self, client, versioned_root
    ):
        root, projects, versions = versioned_root
        pid = _create_project(client)
        v1 = _snapshot(client, pid, "v1").json()
        original = client.get(f"{BASE}/projects/{pid}").json()

        put = client.put(
            f"{BASE}/projects/{pid}",
            json=_project_body(name="Route World v2", seed="43"),
        )
        assert put.status_code == 200
        v2 = _snapshot(client, pid, "v2").json()
        assert v2["tick"] == 2

        resp = _restore(client, pid, v1["version_id"])
        assert resp.status_code == 200
        body = resp.json()
        assert set(body) == {"project_id", "restored_from_version_id", "new_version"}
        assert body["project_id"] == pid
        assert body["restored_from_version_id"] == v1["version_id"]
        new = body["new_version"]
        assert new["version_id"] != v1["version_id"]
        assert new["label"] == f"restore:{v1['version_id'][:8]}"
        assert new["parent_id"] == v1["version_id"]
        assert new["tick"] == 3
        assert new["content_hash"] == v1["content_hash"]
        assert new["project"]["name"] == "Route World"

        # Current stored project is back to exactly the v1 content.
        current = client.get(f"{BASE}/projects/{pid}").json()
        assert current == original == v1["project"]
        assert current["semantic_world"]["seed"] == "42"
        assert projects.get(pid) == v1["project"]

        # History preserved: v1, v2, then the restore record.
        listing = client.get(f"{BASE}/projects/{pid}/versions").json()
        assert listing["count"] == 3
        assert [v["label"] for v in listing["versions"]] == [
            "v1",
            "v2",
            f"restore:{v1['version_id'][:8]}",
        ]
        assert [r["label"] for r in versions.load_history(pid)] == [
            "v1",
            "v2",
            f"restore:{v1['version_id'][:8]}",
        ]
        assert (root / f"{pid}.gengine").is_file()
        assert (root / f"{pid}.versions.jsonl").is_file()

    def test_repeat_restore_is_idempotent(self, client, versioned_root):
        _root, _projects, versions = versioned_root
        pid = _create_project(client)
        v1 = _snapshot(client, pid, "v1").json()
        client.put(f"{BASE}/projects/{pid}", json=_project_body(name="Changed"))

        first = _restore(client, pid, v1["version_id"])
        assert first.status_code == 200
        client.put(f"{BASE}/projects/{pid}", json=_project_body(name="Changed again"))
        second = _restore(client, pid, v1["version_id"])
        assert second.status_code == 200

        assert (
            second.json()["new_version"]["version_id"]
            == (first.json()["new_version"]["version_id"])
        )
        current = client.get(f"{BASE}/projects/{pid}").json()
        assert current["name"] == "Route World"
        assert [r["label"] for r in versions.load_history(pid)] == [
            "v1",
            f"restore:{v1['version_id'][:8]}",
        ]


class TestTypedErrors:
    def test_unknown_version_400_typed_and_nothing_written(
        self, client, versioned_root
    ):
        _root, _projects, versions = versioned_root
        pid = _create_project(client)
        v1 = _snapshot(client, pid, "v1").json()
        client.put(f"{BASE}/projects/{pid}", json=_project_body(name="Changed"))
        missing = "0" * 64

        resp = _restore(client, pid, missing)
        assert resp.status_code == 400
        detail = resp.json()["detail"]["details"]
        assert detail["field"] == "version_id"
        assert detail["version_id"] == missing
        assert detail["project_id"] == pid

        # Current document and history unchanged.
        current = client.get(f"{BASE}/projects/{pid}").json()
        assert current["name"] == "Changed"
        assert [r["label"] for r in versions.load_history(pid)] == ["v1"]
        assert versions.load_history(pid)[0]["version_id"] == v1["version_id"]

    def test_missing_project_404_typed_before_version_lookup(
        self, client, versioned_root
    ):
        resp = _restore(client, "nope", "a" * 64)
        assert resp.status_code == 404
        assert resp.json()["detail"]["details"]["project_id"] == "nope"

    def test_flag_off_503_and_nothing_written(
        self, client, versioned_root, monkeypatch
    ):
        _root, _projects, versions = versioned_root
        pid = _create_project(client)
        v1 = _snapshot(client, pid, "v1").json()
        client.put(f"{BASE}/projects/{pid}", json=_project_body(name="Changed"))

        # Mirror the sibling TF-67b flag-off test: the gate lives in
        # TerraForgeService.get_project (read via _stored_project),
        # so restore 503s before any version lookup or write.
        monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
        resp = _restore(client, pid, v1["version_id"])
        assert resp.status_code == 503

        monkeypatch.setenv("TERRAFORGE_ENABLED", "1")
        current = client.get(f"{BASE}/projects/{pid}").json()
        assert current["name"] == "Changed"
        assert isinstance(versions, ProjectVersioningStore)
        assert [r["label"] for r in versions.load_history(pid)] == ["v1"]
