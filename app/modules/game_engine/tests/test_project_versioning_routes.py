"""TF-67b project-versioning route tests (real paths, tmp roots).

Both stores share one tmp projects root: the projects store is
monkeypatched into the service module (the established
``test_projects_routes`` seam) and the versioning-store singleton is
reset to the same root (now ``<id>.versions.jsonl`` beside the
``.gengine`` file). The three-way ``__missing__`` flow seeds plain
core records directly (the core is dict-shaped, not
``ProjectFile``-validated), then drives the HTTP preview.

Pinned conventions (see the router section header): snapshot/branch
-> 201, diff/three-way/list are POST/GET -> 200; unknown project ->
typed 404 (``details.project_id``); unknown version id -> typed 400
(``details.field`` names the body field); projects flag off -> 503.
"""

import pytest

from common_lib.modules.game_engine.terraforge.projects_store import ProjectStore
from common_lib.modules.game_engine.terraforge.projects_versioning import snapshot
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


class TestSnapshotListDiff:
    def test_snapshot_list_diff_flow(self, client, versioned_root):
        root, _projects, _versions = versioned_root
        pid = _create_project(client)

        v1_resp = _snapshot(client, pid, "v1")
        assert v1_resp.status_code == 201
        v1 = v1_resp.json()
        assert v1["project_id"] == pid
        assert v1["label"] == "v1"
        assert v1["parent_id"] is None
        assert v1["tick"] == 1
        assert len(v1["version_id"]) == 64 and len(v1["content_hash"]) == 64
        assert v1["project"]["name"] == "Route World"
        # History persisted beside the .gengine document.
        assert (root / f"{pid}.gengine").is_file()
        assert (root / f"{pid}.versions.jsonl").is_file()

        put = client.put(
            f"{BASE}/projects/{pid}",
            json=_project_body(name="Route World v2", seed="43"),
        )
        assert put.status_code == 200
        v2_resp = _snapshot(client, pid, "v2")
        assert v2_resp.status_code == 201
        v2 = v2_resp.json()
        assert v2["tick"] == 2
        assert v2["version_id"] != v1["version_id"]
        assert v2["content_hash"] != v1["content_hash"]

        listed = client.get(f"{BASE}/projects/{pid}/versions")
        assert listed.status_code == 200
        listing = listed.json()
        assert listing["project_id"] == pid
        assert listing["count"] == 2
        assert [v["label"] for v in listing["versions"]] == ["v1", "v2"]
        assert [v["version_id"] for v in listing["versions"]] == [
            v1["version_id"],
            v2["version_id"],
        ]

        diffed = client.post(
            f"{BASE}/projects/{pid}/versions/diff",
            json={"from_id": v1["version_id"], "to_id": v2["version_id"]},
        )
        assert diffed.status_code == 200
        diff = diffed.json()
        assert diff["from_id"] == v1["version_id"]
        assert diff["to_id"] == v2["version_id"]
        assert diff["added"] == {} and diff["removed"] == {}
        assert diff["length_changes"] == []
        assert diff["changed"] == [
            {"path": "name", "old": "Route World", "new": "Route World v2"},
            {"path": "semantic_world.seed", "old": "42", "new": "43"},
        ]

    def test_list_empty_for_existing_project_without_versions(
        self, client, versioned_root
    ):
        pid = _create_project(client)
        resp = client.get(f"{BASE}/projects/{pid}/versions")
        assert resp.status_code == 200
        assert resp.json() == {"project_id": pid, "versions": [], "count": 0}

    def test_branch_parent_link_and_persistence(self, client, versioned_root):
        pid = _create_project(client)
        v1 = _snapshot(client, pid, "v1").json()
        client.put(f"{BASE}/projects/{pid}", json=_project_body(name="Later"))
        v2 = _snapshot(client, pid, "v2").json()

        branched = client.post(
            f"{BASE}/projects/{pid}/versions/branch",
            json={"from_version_id": v1["version_id"], "label": "feature-x"},
        )
        assert branched.status_code == 201
        rec = branched.json()
        assert rec["parent_id"] == v1["version_id"]
        assert rec["label"] == "feature-x"
        assert rec["project"]["name"] == "Route World"  # branched-from content
        assert rec["content_hash"] == v1["content_hash"]
        assert rec["tick"] == 3

        listing = client.get(f"{BASE}/projects/{pid}/versions").json()
        assert listing["count"] == 3
        listed_ids = [v["version_id"] for v in listing["versions"]]
        assert listed_ids[:2] == [v1["version_id"], v2["version_id"]]
        assert listed_ids[2] == rec["version_id"]


class TestThreeWayWireEncoding:
    def test_conflict_payload_encodes_missing_on_the_wire(self, client, versioned_root):
        _root, _projects, versions = versioned_root
        pid = _create_project(client)

        base = snapshot({"x": 1, "y": 2, "name": "A"}, "base", 1)
        ours = snapshot({"y": 2, "name": "B"}, "ours", 2)  # deletes x
        theirs = snapshot({"x": 9, "y": 2, "name": "C"}, "theirs", 3)  # modifies x
        for record in (base, ours, theirs):
            versions.append(pid, record)

        resp = client.post(
            f"{BASE}/projects/{pid}/versions/three-way",
            json={
                "base_id": base.version_id,
                "ours_id": ours.version_id,
                "theirs_id": theirs.version_id,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["base_id"] == base.version_id
        assert body["mergeable"] is False
        assert body["conflicts"] == [
            {"path": "name", "base": "A", "ours": "B", "theirs": "C"},
            {"path": "x", "base": 1, "ours": {"__missing__": True}, "theirs": 9},
        ]
        assert body["clean_paths"] == []

    def test_clean_preview_has_no_conflicts(self, client, versioned_root):
        _root, _projects, versions = versioned_root
        pid = _create_project(client)
        base = snapshot({"a": 1, "b": 1}, "base", 1)
        ours = snapshot({"a": 2, "b": 1}, "ours", 2)
        theirs = snapshot({"a": 1, "b": 2}, "theirs", 3)
        for record in (base, ours, theirs):
            versions.append(pid, record)

        resp = client.post(
            f"{BASE}/projects/{pid}/versions/three-way",
            json={
                "base_id": base.version_id,
                "ours_id": ours.version_id,
                "theirs_id": theirs.version_id,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["mergeable"] is True
        assert body["conflicts"] == []
        assert body["clean_paths"] == ["a", "b"]


class TestTypedErrors:
    def test_unknown_project_404_typed_on_all_routes(self, client, versioned_root):
        snap = _snapshot(client, "nope", "v1")
        assert snap.status_code == 404
        assert snap.json()["detail"]["details"]["project_id"] == "nope"

        listed = client.get(f"{BASE}/projects/nope/versions")
        assert listed.status_code == 404
        assert listed.json()["detail"]["details"]["project_id"] == "nope"

        diffed = client.post(
            f"{BASE}/projects/nope/versions/diff",
            json={"from_id": "a" * 64, "to_id": "b" * 64},
        )
        assert diffed.status_code == 404

        branched = client.post(
            f"{BASE}/projects/nope/versions/branch",
            json={"from_version_id": "a" * 64, "label": "x"},
        )
        assert branched.status_code == 404

        three = client.post(
            f"{BASE}/projects/nope/versions/three-way",
            json={"base_id": "a" * 64, "ours_id": "b" * 64, "theirs_id": "c" * 64},
        )
        assert three.status_code == 404

    def test_unknown_version_400_typed_with_field(self, client, versioned_root):
        pid = _create_project(client)
        v1 = _snapshot(client, pid, "v1").json()
        missing = "0" * 64

        diffed = client.post(
            f"{BASE}/projects/{pid}/versions/diff",
            json={"from_id": missing, "to_id": v1["version_id"]},
        )
        assert diffed.status_code == 400
        detail = diffed.json()["detail"]["details"]
        assert detail["field"] == "from_id"
        assert detail["version_id"] == missing

        diffed_to = client.post(
            f"{BASE}/projects/{pid}/versions/diff",
            json={"from_id": v1["version_id"], "to_id": missing},
        )
        assert diffed_to.status_code == 400
        assert diffed_to.json()["detail"]["details"]["field"] == "to_id"

        branched = client.post(
            f"{BASE}/projects/{pid}/versions/branch",
            json={"from_version_id": missing, "label": "nowhere"},
        )
        assert branched.status_code == 400
        assert branched.json()["detail"]["details"]["field"] == "from_version_id"

        three = client.post(
            f"{BASE}/projects/{pid}/versions/three-way",
            json={
                "base_id": v1["version_id"],
                "ours_id": v1["version_id"],
                "theirs_id": missing,
            },
        )
        assert three.status_code == 400
        assert three.json()["detail"]["details"]["field"] == "theirs_id"

    def test_flag_off_503_and_nothing_written(
        self, client, versioned_root, monkeypatch
    ):
        _root, _projects, versions = versioned_root
        pid = _create_project(client)
        assert _snapshot(client, pid, "v1").status_code == 201

        # Mirror the sibling projects flag-off route test: the gate
        # lives in TerraForgeService.get_project (read via
        # _stored_project), so every versioning route 503s first.
        monkeypatch.setenv("TERRAFORGE_ENABLED", "0")

        snap = _snapshot(client, pid, "v2")
        assert snap.status_code == 503
        listed = client.get(f"{BASE}/projects/{pid}/versions")
        assert listed.status_code == 503
        diffed = client.post(
            f"{BASE}/projects/{pid}/versions/diff",
            json={"from_id": "a" * 64, "to_id": "b" * 64},
        )
        assert diffed.status_code == 503

        # The failed snapshot wrote nothing.
        assert isinstance(versions, ProjectVersioningStore)
        assert [r["label"] for r in versions.load_history(pid)] == ["v1"]
