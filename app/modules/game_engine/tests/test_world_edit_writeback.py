"""BG-11 world-edit write-back HTTP tests (real paths, tmp roots).

Both stores share one tmp projects root (the established
``test_project_versioning_routes`` seam): the projects store is
monkeypatched into the service module and the versioning-store
singleton is reset to the same root, so the TF-67 snapshot/diff
continuity check runs over the edited document.

Pinned conventions: edit POSTs -> 200 with the save record +
``project`` (re-read stored world); edits are visible on
``GET /projects/{id}``; unknown project -> typed 404
(``details.project_id``); unknown state/burg/cell/province ->
``WorldEditNotFoundError`` 404 (``details.kind`` + ``<kind>_id``);
blank name / out-of-range coords -> typed 400 naming the field;
projects flag off -> 503; a snapshot taken after an edit has a
different ``content_hash`` and ``versions/diff`` shows the edit.
The world here is a tiny hand-authored fixture (the generated
900-point fixture is pinned at the service layer in
``terraforge/tests/test_world_edit_service.py``).
"""

import pytest

from common_lib.modules.game_engine.terraforge.projects_store import ProjectStore
from common_lib.modules.game_engine.terraforge.projects_versioning_store import (
    reset_project_versioning_store,
)

BASE = "/api/v1/game-engine/terraforge"


@pytest.fixture()
def edit_root(tmp_path, monkeypatch):
    from common_lib.modules.game_engine.terraforge import service as service_mod

    root = tmp_path / "projects"
    projects = ProjectStore(root)
    monkeypatch.setattr(service_mod, "get_project_store", lambda: projects)
    versions = reset_project_versioning_store(root)
    return root, projects, versions


def _world_body() -> dict:
    return {
        "name": "Edit World",
        "semantic_world": {
            "seed": "7",
            "cells": [
                {"id": 0, "x": 0.1, "y": 0.1, "state_id": 1, "province_id": 1},
                {"id": 1, "x": 0.4, "y": 0.2, "state_id": 1, "province_id": 1},
                {"id": 2, "x": 0.8, "y": 0.8, "state_id": 2, "province_id": 2},
            ],
            "states": [
                {"id": 1, "name": "Alpha", "cell_count": 2},
                {"id": 2, "name": "Beta", "cell_count": 1},
            ],
            "provinces": [
                {"id": 1, "state_id": 1, "name": "Alpha North"},
                {"id": 2, "state_id": 2, "name": "Beta South"},
            ],
            "burgs": [
                {"id": 1, "name": "Alpha Town", "cell_id": 0, "x": 0.1, "y": 0.1},
                {"id": 2, "name": "Beta Town", "cell_id": 2, "x": 0.8, "y": 0.8},
            ],
        },
    }


def _create_project(client) -> str:
    resp = client.post(f"{BASE}/projects", json=_world_body())
    assert resp.status_code == 201
    return resp.json()["id"]


def _edit(client, pid: str, op: str, body: dict):
    return client.post(f"{BASE}/projects/{pid}/world-edits/{op}", json=body)


def _get_world(client, pid: str) -> dict:
    resp = client.get(f"{BASE}/projects/{pid}")
    assert resp.status_code == 200
    return resp.json()["semantic_world"]


def _row(rows, row_id):
    return next(r for r in rows if r["id"] == row_id)


class TestRenameRoundtrip:
    def test_rename_state_then_get_reflects_and_versions_differ(
        self, client, edit_root
    ):
        pid = _create_project(client)
        before_snap = client.post(
            f"{BASE}/projects/{pid}/versions", json={"label": "before-edit"}
        )
        assert before_snap.status_code == 201

        resp = _edit(
            client, pid, "rename-state", {"state_id": 1, "name": "Alpha Prime"}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["project_id"] == pid
        assert body["op"] == "rename_state"
        assert body["state_id"] == 1 and body["state_name"] == "Alpha Prime"
        assert (
            _row(body["project"]["semantic_world"]["states"], 1)["name"]
            == "Alpha Prime"
        )

        # Roundtrip: GET reflects the edit.
        assert _row(_get_world(client, pid)["states"], 1)["name"] == "Alpha Prime"

        # Versioning continuity: snapshot after the edit differs and
        # the TF-67 diff names the renamed field.
        after_snap = client.post(
            f"{BASE}/projects/{pid}/versions", json={"label": "after-edit"}
        )
        assert after_snap.status_code == 201
        assert after_snap.json()["content_hash"] != before_snap.json()["content_hash"]
        diff = client.post(
            f"{BASE}/projects/{pid}/versions/diff",
            json={
                "from_id": before_snap.json()["version_id"],
                "to_id": after_snap.json()["version_id"],
            },
        )
        assert diff.status_code == 200
        changed = {(c["path"], c["old"], c["new"]) for c in diff.json()["changed"]}
        assert ("semantic_world.states[0].name", "Alpha", "Alpha Prime") in changed

    def test_rename_and_move_burg_then_get_reflects(self, client, edit_root):
        pid = _create_project(client)
        renamed = _edit(client, pid, "rename-burg", {"burg_id": 1, "name": "New Town"})
        assert renamed.status_code == 200
        moved = _edit(client, pid, "move-burg", {"burg_id": 1, "x": 0.25, "y": 0.75})
        assert moved.status_code == 200
        assert moved.json()["x"] == 0.25 and moved.json()["y"] == 0.75

        burg = _row(_get_world(client, pid)["burgs"], 1)
        assert burg["name"] == "New Town"
        assert burg["x"] == 0.25 and burg["y"] == 0.75
        assert burg["cell_id"] == 0  # anchor cell not recomputed


class TestRepaintRoundtrip:
    def test_repaint_cell_state_updates_counts(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(client, pid, "repaint-cell-state", {"cell_id": 1, "state_id": 2})
        assert resp.status_code == 200
        body = resp.json()
        assert body["previous_state_id"] == 1 and body["state_id"] == 2

        world = _get_world(client, pid)
        cell = _row(world["cells"], 1)
        assert cell["state_id"] == 2
        assert cell["province_id"] == 1  # not recomputed (documented)
        assert _row(world["states"], 1)["cell_count"] == 1
        assert _row(world["states"], 2)["cell_count"] == 2

    def test_repaint_cell_province_changes_only_province(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(
            client, pid, "repaint-cell-province", {"cell_id": 1, "province_id": 2}
        )
        assert resp.status_code == 200
        assert resp.json()["previous_province_id"] == 1

        cell = _row(_get_world(client, pid)["cells"], 1)
        assert cell["province_id"] == 2
        assert cell["state_id"] == 1  # not synced (documented two-op move)


class TestTypedErrors:
    def test_unknown_project_404(self, client, edit_root):
        resp = _edit(client, "nope", "rename-state", {"state_id": 1, "name": "X"})
        assert resp.status_code == 404
        assert resp.json()["detail"]["details"]["project_id"] == "nope"

    def test_unknown_entities_404_with_kind(self, client, edit_root):
        pid = _create_project(client)
        cases = [
            ("rename-state", {"state_id": 999, "name": "X"}, "state", 999),
            ("rename-burg", {"burg_id": 999, "name": "X"}, "burg", 999),
            ("move-burg", {"burg_id": 999, "x": 0.5, "y": 0.5}, "burg", 999),
            ("repaint-cell-state", {"cell_id": 999, "state_id": 1}, "cell", 999),
            ("repaint-cell-state", {"cell_id": 1, "state_id": 999}, "state", 999),
            (
                "repaint-cell-province",
                {"cell_id": 1, "province_id": 999},
                "province",
                999,
            ),
        ]
        for op, body, kind, entity_id in cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 404, (op, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["kind"] == kind, (op, details)
            assert details[f"{kind}_id"] == entity_id, (op, details)

    def test_out_of_range_and_blank_name_400_with_field(self, client, edit_root):
        pid = _create_project(client)
        moved = _edit(client, pid, "move-burg", {"burg_id": 1, "x": 1.5, "y": 0.5})
        assert moved.status_code == 400
        assert moved.json()["detail"]["details"]["field"] == "x"

        moved_y = _edit(client, pid, "move-burg", {"burg_id": 1, "x": 0.5, "y": -0.1})
        assert moved_y.status_code == 400
        assert moved_y.json()["detail"]["details"]["field"] == "y"

        blank = _edit(client, pid, "rename-state", {"state_id": 1, "name": "  "})
        assert blank.status_code == 400
        assert blank.json()["detail"]["details"]["field"] == "name"

        # Failed ops wrote nothing.
        assert _row(_get_world(client, pid)["states"], 1)["name"] == "Alpha"

    def test_flag_off_503_and_nothing_written(self, client, edit_root, monkeypatch):
        _root, projects, _versions = edit_root
        pid = _create_project(client)
        monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
        resp = _edit(client, pid, "rename-burg", {"burg_id": 1, "name": "Nope"})
        assert resp.status_code == 503
        stored = projects.get(pid)
        assert stored["semantic_world"]["burgs"][0]["name"] == "Alpha Town"
