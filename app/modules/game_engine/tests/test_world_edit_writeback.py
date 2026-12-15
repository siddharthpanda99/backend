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
            # BG-18 additive fields on the fixture cells (existing
            # BG-11 assertions read state/province only): cell 3 is
            # ocean (elevation < sea_level_m 0, biome 0 water).
            "cells": [
                {
                    "id": 0,
                    "x": 0.1,
                    "y": 0.1,
                    "state_id": 1,
                    "province_id": 1,
                    "elevation": 0.2,
                    "biome_id": 1,
                    "culture_id": 1,
                    "religion_id": 1,
                },
                {
                    "id": 1,
                    "x": 0.4,
                    "y": 0.2,
                    "state_id": 1,
                    "province_id": 1,
                    "elevation": 0.3,
                    "biome_id": 1,
                    "culture_id": 1,
                    "religion_id": 1,
                },
                {
                    "id": 2,
                    "x": 0.8,
                    "y": 0.8,
                    "state_id": 2,
                    "province_id": 2,
                    "elevation": 0.4,
                    "biome_id": 2,
                    "culture_id": 2,
                    "religion_id": 2,
                },
                {
                    "id": 3,
                    "x": 0.9,
                    "y": 0.1,
                    "state_id": 0,
                    "province_id": 0,
                    "elevation": -0.2,
                    "biome_id": 0,
                    "culture_id": 0,
                    "religion_id": 0,
                },
            ],
            "biomes": {
                "0": {"id": 0, "name": "Ocean"},
                "1": {"id": 1, "name": "Hot desert"},
                "2": {"id": 2, "name": "Temperate"},
            },
            "cultures": [
                {"id": 1, "name": "Cult A"},
                {"id": 2, "name": "Cult B"},
            ],
            "religions": [
                {"id": 1, "name": "Faith A"},
                {"id": 2, "name": "Faith B"},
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


class TestRepaintBG18Roundtrip:
    def test_repaint_cell_culture_then_unassign(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(
            client, pid, "repaint-cell-culture", {"cell_id": 0, "culture_id": 2}
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["op"] == "repaint_cell_culture"
        assert body["previous_culture_id"] == 1 and body["culture_id"] == 2
        cell = _row(_get_world(client, pid)["cells"], 0)
        assert cell["culture_id"] == 2
        assert cell["religion_id"] == 1 and cell["biome_id"] == 1  # untouched

        resp = _edit(
            client, pid, "repaint-cell-culture", {"cell_id": 0, "culture_id": 0}
        )
        assert resp.status_code == 200
        assert _row(_get_world(client, pid)["cells"], 0)["culture_id"] == 0

    def test_repaint_cell_religion_then_unassign(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(
            client, pid, "repaint-cell-religion", {"cell_id": 1, "religion_id": 2}
        )
        assert resp.status_code == 200
        assert resp.json()["op"] == "repaint_cell_religion"
        assert resp.json()["previous_religion_id"] == 1
        cell = _row(_get_world(client, pid)["cells"], 1)
        assert cell["religion_id"] == 2 and cell["culture_id"] == 1  # untouched

        resp = _edit(
            client, pid, "repaint-cell-religion", {"cell_id": 1, "religion_id": 0}
        )
        assert resp.status_code == 200
        assert _row(_get_world(client, pid)["cells"], 1)["religion_id"] == 0

    def test_repaint_cell_biome_changes_only_biome(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(client, pid, "repaint-cell-biome", {"cell_id": 0, "biome_id": 2})
        assert resp.status_code == 200
        body = resp.json()
        assert body["op"] == "repaint_cell_biome"
        assert body["previous_biome_id"] == 1 and body["biome_id"] == 2
        cell = _row(_get_world(client, pid)["cells"], 0)
        assert cell["biome_id"] == 2
        assert cell["elevation"] == 0.2 and cell["culture_id"] == 1

    def test_repaint_cell_elevation_modes_roundtrip(self, client, edit_root):
        cases = [
            # (cell_id, body extras, expected elevation)
            (0, {"mode": "raise", "delta": 0.1}, pytest.approx(0.3)),
            (3, {"mode": "raise", "delta": 0.1}, 0.0),  # sub-sea snap to sea
            (0, {"mode": "lower", "delta": 5.0}, -1.0),  # clamped
            (0, {"mode": "setSea"}, 0.0),
            (0, {"mode": "set", "elevation": 0.55}, pytest.approx(0.55)),
        ]
        for cell_id, extras, expected in cases:
            pid = _create_project(client)
            body = {"cell_id": cell_id, **extras}
            resp = _edit(client, pid, "repaint-cell-elevation", body)
            assert resp.status_code == 200, (body, resp.text)
            payload = resp.json()
            assert payload["op"] == "repaint_cell_elevation"
            assert payload["mode"] == extras["mode"]
            assert payload["elevation"] == expected
            cell = _row(_get_world(client, pid)["cells"], cell_id)
            assert cell["elevation"] == expected


class TestRepaintBG18Guards:
    def test_biome_zero_and_ocean_refusals_400_field_pinned(self, client, edit_root):
        pid = _create_project(client)
        before = _get_world(client, pid)

        water = _edit(client, pid, "repaint-cell-biome", {"cell_id": 0, "biome_id": 0})
        assert water.status_code == 400
        details = water.json()["detail"]["details"]
        assert details["field"] == "biome_id" and details["reason"] == "water-biome"

        ocean_cases = [
            ("repaint-cell-culture", {"cell_id": 3, "culture_id": 1}, "culture_id"),
            ("repaint-cell-religion", {"cell_id": 3, "religion_id": 1}, "religion_id"),
            ("repaint-cell-biome", {"cell_id": 3, "biome_id": 1}, "biome_id"),
        ]
        for op, body, field in ocean_cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 400, (op, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["field"] == field and details["reason"] == "ocean", (
                op,
                details,
            )

        # Failed ops wrote nothing.
        assert _get_world(client, pid) == before

    def test_ocean_at_target_culture_is_nochange_success(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(
            client, pid, "repaint-cell-culture", {"cell_id": 3, "culture_id": 0}
        )
        assert resp.status_code == 200
        assert resp.json()["previous_culture_id"] == 0

    def test_unknown_culture_religion_biome_cell_404_with_kind(self, client, edit_root):
        pid = _create_project(client)
        cases = [
            ("repaint-cell-culture", {"cell_id": 0, "culture_id": 999}, "culture", 999),
            (
                "repaint-cell-religion",
                {"cell_id": 0, "religion_id": 999},
                "religion",
                999,
            ),
            ("repaint-cell-biome", {"cell_id": 0, "biome_id": 999}, "biome", 999),
            ("repaint-cell-culture", {"cell_id": 999, "culture_id": 1}, "cell", 999),
            (
                "repaint-cell-elevation",
                {"cell_id": 999, "mode": "set", "elevation": 0.5},
                "cell",
                999,
            ),
        ]
        for op, body, kind, entity_id in cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 404, (op, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["kind"] == kind, (op, details)
            assert details[f"{kind}_id"] == entity_id, (op, details)

    def test_elevation_guards_400_field_pinned(self, client, edit_root):
        pid = _create_project(client)
        cases = [
            ({"cell_id": 0, "mode": "bogus"}, "mode"),
            ({"cell_id": 0, "mode": "raise"}, "delta"),
            ({"cell_id": 0, "mode": "lower"}, "delta"),
            ({"cell_id": 0, "mode": "set"}, "elevation"),
            ({"cell_id": 0, "mode": "set", "elevation": 1.5}, "elevation"),
            ({"cell_id": 0, "mode": "set", "elevation": -1.5}, "elevation"),
        ]
        for body, field in cases:
            resp = _edit(client, pid, "repaint-cell-elevation", body)
            assert resp.status_code == 400, (body, resp.text)
            assert resp.json()["detail"]["details"]["field"] == field, (body, resp.text)
        assert _row(_get_world(client, pid)["cells"], 0)["elevation"] == 0.2

    def test_flag_off_503_culture_and_nothing_written(
        self, client, edit_root, monkeypatch
    ):
        _root, projects, _versions = edit_root
        pid = _create_project(client)
        monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
        resp = _edit(
            client, pid, "repaint-cell-culture", {"cell_id": 0, "culture_id": 2}
        )
        assert resp.status_code == 503
        stored = projects.get(pid)
        assert stored["semantic_world"]["cells"][0]["culture_id"] == 1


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
