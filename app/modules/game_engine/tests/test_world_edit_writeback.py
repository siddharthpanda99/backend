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
            # BG-20 additive fixture rows: route 1 (3 points) + route 2
            # (2 points, the delete floor), river 0 (VectorRiver has no
            # segment rows as-read), one story marker, two labels.
            "routes": [
                {
                    "id": 1,
                    "route_type": "road",
                    "points": [[0.1, 0.1], [0.4, 0.2], [0.8, 0.8]],
                },
                {
                    "id": 2,
                    "route_type": "trail",
                    "points": [[0.2, 0.2], [0.6, 0.6]],
                },
            ],
            "rivers": [
                {
                    "id": 0,
                    "name": "Test River",
                    "points": [[0.1, 0.5], [0.5, 0.5], [0.9, 0.5]],
                },
            ],
            "story_markers": [
                {
                    "id": 1,
                    "type": "treasure",
                    "name": "Test Treasure",
                    "x": 0.3,
                    "y": 0.3,
                    "note": "buried",
                },
            ],
            "labels": [
                {
                    "id": 1,
                    "kind": "state",
                    "text": "Alpha",
                    "x": 0.1,
                    "y": 0.1,
                    "entity_id": 1,
                },
                {
                    "id": 2,
                    "kind": "ocean",
                    "text": "Great Ocean",
                    "x": 0.9,
                    "y": 0.1,
                    "entity_id": None,
                },
            ],
            # BG-21 additive fixture rows: journey 1 (BG-17 lite +
            # two typed segments — segment 0 carries 3 points so it
            # has an interior point, segment 1 exactly 2 points, the
            # delete floor) and journey 2 (legacy lite row with NO
            # ``segments`` key).
            "journeys": [
                {
                    "id": 1,
                    "name": "Alpha Town to Beta Town",
                    "route_points": [[0.1, 0.1], [0.4, 0.2], [0.8, 0.8], [0.9, 0.9]],
                    "burg_ids": [1, 2],
                    "transport": "horse",
                    "segments": [
                        {
                            "id": 1,
                            "name": "Alpha Town → Beta Town",
                            "from_burg_id": 1,
                            "to_burg_id": 2,
                            "from_cell_id": 0,
                            "to_cell_id": 2,
                            "transport": "horse",
                            "points": [[0.1, 0.1], [0.4, 0.2], [0.8, 0.8]],
                        },
                        {
                            "id": 2,
                            "name": "Beta Town → Beta Town",
                            "from_burg_id": 2,
                            "to_burg_id": 2,
                            "from_cell_id": 2,
                            "to_cell_id": 2,
                            "transport": "foot",
                            "points": [[0.8, 0.8], [0.9, 0.9]],
                        },
                    ],
                },
                {
                    "id": 2,
                    "name": "Legacy Walk",
                    "route_points": [[0.1, 0.1], [0.8, 0.8]],
                    "burg_ids": [1, 2],
                    "transport": "foot",
                },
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


class TestEntityEditsBG20Roundtrip:
    """BG-20 route/river points + province rename + marker/label edits."""

    def test_move_insert_delete_route_point_roundtrip(self, client, edit_root):
        pid = _create_project(client)

        moved = _edit(
            client,
            pid,
            "move-route-point",
            {"route_id": 1, "point_index": 1, "x": 0.25, "y": 0.75},
        )
        assert moved.status_code == 200, moved.text
        body = moved.json()
        assert body["op"] == "move_route_point"
        assert body["previous"] == pytest.approx([0.4, 0.2])
        assert body["x"] == 0.25 and body["y"] == 0.75
        route = _row(_get_world(client, pid)["routes"], 1)
        assert route["points"][1] == pytest.approx([0.25, 0.75])
        assert route["points"][0] == pytest.approx([0.1, 0.1])

        inserted = _edit(
            client,
            pid,
            "insert-route-point",
            {"route_id": 1, "after_index": 0, "x": 0.3, "y": 0.3},
        )
        assert inserted.status_code == 200, inserted.text
        assert inserted.json()["point_index"] == 1
        route = _row(_get_world(client, pid)["routes"], 1)
        assert len(route["points"]) == 4
        assert route["points"][1] == pytest.approx([0.3, 0.3])
        assert route["points"][2] == pytest.approx([0.25, 0.75])

        deleted = _edit(
            client, pid, "delete-route-point", {"route_id": 1, "point_index": 1}
        )
        assert deleted.status_code == 200, deleted.text
        assert deleted.json()["previous"] == pytest.approx([0.3, 0.3])
        route = _row(_get_world(client, pid)["routes"], 1)
        expected_points = [[0.1, 0.1], [0.25, 0.75], [0.8, 0.8]]
        assert len(route["points"]) == len(expected_points)
        for got, want in zip(route["points"], expected_points):
            assert got == pytest.approx(want)

    def test_move_river_point_roundtrip(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(
            client,
            pid,
            "move-river-point",
            {"river_id": 0, "point_index": 1, "x": 0.5, "y": 0.6},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "move_river_point"
        assert body["river_id"] == 0
        assert body["previous"] == pytest.approx([0.5, 0.5])
        river = _row(_get_world(client, pid)["rivers"], 0)
        assert river["points"][1] == pytest.approx([0.5, 0.6])
        assert river["points"][0] == pytest.approx([0.1, 0.5])
        assert river["name"] == "Test River"

    def test_rename_province_roundtrip(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(
            client,
            pid,
            "rename-province",
            {"province_id": 1, "name": "  Alpha North Prime  "},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "rename_province"
        assert body["province_id"] == 1
        assert body["province_name"] == "Alpha North Prime"
        world = _get_world(client, pid)
        assert _row(world["provinces"], 1)["name"] == "Alpha North Prime"
        # Cells keep their province link; the owning state is untouched.
        assert _row(world["cells"], 0)["province_id"] == 1
        assert _row(world["states"], 1)["name"] == "Alpha"

    def test_move_marker_and_rename_label_roundtrip(self, client, edit_root):
        pid = _create_project(client)
        moved = _edit(
            client, pid, "move-marker", {"marker_id": 1, "x": 0.15, "y": 0.85}
        )
        assert moved.status_code == 200, moved.text
        assert moved.json()["op"] == "move_marker"
        assert moved.json()["previous"] == pytest.approx([0.3, 0.3])
        marker = _row(_get_world(client, pid)["story_markers"], 1)
        assert marker["x"] == 0.15 and marker["y"] == 0.85
        assert marker["name"] == "Test Treasure"

        renamed = _edit(
            client, pid, "rename-label", {"label_id": 1, "text": "Alpha Label"}
        )
        assert renamed.status_code == 200, renamed.text
        assert renamed.json()["op"] == "rename_label"
        assert renamed.json()["label_text"] == "Alpha Label"
        world = _get_world(client, pid)
        assert _row(world["labels"], 1)["text"] == "Alpha Label"
        # Renaming label text does NOT rename the owning state row.
        assert _row(world["states"], 1)["name"] == "Alpha"


class TestEntityEditsBG20Guards:
    def test_delete_route_point_floor_refused_400(self, client, edit_root):
        pid = _create_project(client)
        before = _get_world(client, pid)
        # Route 2 stores exactly 2 points: any delete hits the floor.
        resp = _edit(
            client, pid, "delete-route-point", {"route_id": 2, "point_index": 0}
        )
        assert resp.status_code == 400, resp.text
        details = resp.json()["detail"]["details"]
        assert details["field"] == "point_index"
        assert details["reason"] == "min-points"
        assert details["route_id"] == 2 and details["point_count"] == 2
        assert _get_world(client, pid) == before

    def test_index_and_coord_guards_400_field_pinned(self, client, edit_root):
        pid = _create_project(client)
        before = _get_world(client, pid)
        cases = [
            (
                "move-route-point",
                {"route_id": 1, "point_index": 99, "x": 0.5, "y": 0.5},
                "point_index",
            ),
            (
                "move-route-point",
                {"route_id": 1, "point_index": -1, "x": 0.5, "y": 0.5},
                "point_index",
            ),
            (
                "move-route-point",
                {"route_id": 1, "point_index": 0, "x": 1.5, "y": 0.5},
                "x",
            ),
            (
                "move-route-point",
                {"route_id": 1, "point_index": 0, "x": 0.5, "y": -0.1},
                "y",
            ),
            (
                "insert-route-point",
                {"route_id": 1, "after_index": 2, "x": 0.5, "y": 0.5},
                "after_index",
            ),
            (
                "insert-route-point",
                {"route_id": 1, "after_index": -1, "x": 0.5, "y": 0.5},
                "after_index",
            ),
            (
                "delete-route-point",
                {"route_id": 1, "point_index": 99},
                "point_index",
            ),
            (
                "move-river-point",
                {"river_id": 0, "point_index": 99, "x": 0.5, "y": 0.5},
                "point_index",
            ),
            ("rename-province", {"province_id": 1, "name": "  "}, "name"),
            ("rename-label", {"label_id": 1, "text": " "}, "text"),
            ("move-marker", {"marker_id": 1, "x": 0.5, "y": 1.5}, "y"),
        ]
        for op, body, field in cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 400, (op, body, resp.text)
            assert resp.json()["detail"]["details"]["field"] == field, (
                op,
                body,
                resp.text,
            )
        assert _get_world(client, pid) == before

    def test_unknown_entities_404_with_kind(self, client, edit_root):
        pid = _create_project(client)
        cases = [
            (
                "move-route-point",
                {"route_id": 999, "point_index": 0, "x": 0.5, "y": 0.5},
                "route",
                999,
            ),
            (
                "insert-route-point",
                {"route_id": 999, "after_index": 0, "x": 0.5, "y": 0.5},
                "route",
                999,
            ),
            ("delete-route-point", {"route_id": 999, "point_index": 0}, "route", 999),
            (
                "move-river-point",
                {"river_id": 999, "point_index": 0, "x": 0.5, "y": 0.5},
                "river",
                999,
            ),
            ("rename-province", {"province_id": 999, "name": "X"}, "province", 999),
            (
                "move-marker",
                {"marker_id": 999, "x": 0.5, "y": 0.5},
                "marker",
                999,
            ),
            ("rename-label", {"label_id": 999, "text": "X"}, "label", 999),
        ]
        for op, body, kind, entity_id in cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 404, (op, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["kind"] == kind, (op, details)
            assert details[f"{kind}_id"] == entity_id, (op, details)

    def test_flag_off_503_and_nothing_written(self, client, edit_root, monkeypatch):
        _root, projects, _versions = edit_root
        pid = _create_project(client)
        before = _get_world(client, pid)
        monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
        resp = _edit(
            client,
            pid,
            "move-route-point",
            {"route_id": 1, "point_index": 0, "x": 0.5, "y": 0.5},
        )
        assert resp.status_code == 503, resp.text
        resp = _edit(client, pid, "rename-province", {"province_id": 1, "name": "Nope"})
        assert resp.status_code == 503, resp.text
        # Nothing written (checked via the store: GET is itself 503
        # while the flag is off).
        stored = projects.get(pid)
        assert stored["semantic_world"]["routes"] == before["routes"]
        assert stored["semantic_world"]["provinces"] == before["provinces"]


class TestJourneyEditsBG21Roundtrip:
    """BG-21 journey-segment point edits + persisted visibility."""

    def test_move_journey_point_roundtrip(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(
            client,
            pid,
            "move-journey-point",
            {
                "journey_id": 1,
                "segment_index": 0,
                "point_index": 1,
                "x": 0.25,
                "y": 0.75,
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "move_journey_point"
        assert body["journey_id"] == 1 and body["segment_index"] == 0
        assert body["point_index"] == 1
        assert body["previous"] == pytest.approx([0.4, 0.2])
        assert body["x"] == 0.25 and body["y"] == 0.75
        assert body["point_count"] == 3

        journey = _row(_get_world(client, pid)["journeys"], 1)
        segment = journey["segments"][0]
        assert segment["points"][1] == pytest.approx([0.25, 0.75])
        # Endpoints (burg coords) + sibling segment untouched.
        assert segment["points"][0] == pytest.approx([0.1, 0.1])
        assert segment["points"][2] == pytest.approx([0.8, 0.8])
        assert journey["segments"][1]["points"] == [[0.8, 0.8], [0.9, 0.9]]
        # The lite journey polyline is NOT rewritten by a segment edit.
        assert journey["route_points"] == [
            [0.1, 0.1],
            [0.4, 0.2],
            [0.8, 0.8],
            [0.9, 0.9],
        ]
        assert journey["burg_ids"] == [1, 2]
        # A point edit adds no ``visible`` key to the BG-17 row.
        assert "visible" not in segment

    def test_insert_then_delete_journey_point_roundtrip(self, client, edit_root):
        pid = _create_project(client)
        inserted = _edit(
            client,
            pid,
            "insert-journey-point",
            {"journey_id": 1, "segment_index": 0, "after_index": 1, "x": 0.6, "y": 0.5},
        )
        assert inserted.status_code == 200, inserted.text
        body = inserted.json()
        assert body["op"] == "insert_journey_point"
        assert body["after_index"] == 1 and body["point_index"] == 2
        assert body["point_count"] == 4
        journey = _row(_get_world(client, pid)["journeys"], 1)
        assert journey["segments"][0]["points"] == [
            [0.1, 0.1],
            [0.4, 0.2],
            [0.6, 0.5],
            [0.8, 0.8],
        ]

        deleted = _edit(
            client,
            pid,
            "delete-journey-point",
            {"journey_id": 1, "segment_index": 0, "point_index": 2},
        )
        assert deleted.status_code == 200, deleted.text
        assert deleted.json()["previous"] == pytest.approx([0.6, 0.5])
        assert deleted.json()["point_count"] == 3
        journey = _row(_get_world(client, pid)["journeys"], 1)
        assert journey["segments"][0]["points"] == [[0.1, 0.1], [0.4, 0.2], [0.8, 0.8]]

    def test_delete_interior_journey_point_roundtrip(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(
            client,
            pid,
            "delete-journey-point",
            {"journey_id": 1, "segment_index": 0, "point_index": 1},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["previous"] == pytest.approx([0.4, 0.2])
        journey = _row(_get_world(client, pid)["journeys"], 1)
        assert journey["segments"][0]["points"] == [[0.1, 0.1], [0.8, 0.8]]

    def test_set_journey_segment_visible_roundtrip(self, client, edit_root):
        pid = _create_project(client)
        hidden = _edit(
            client,
            pid,
            "set-journey-segment-visible",
            {"journey_id": 1, "segment_index": 0, "visible": False},
        )
        assert hidden.status_code == 200, hidden.text
        body = hidden.json()
        assert body["op"] == "set_journey_segment_visible"
        assert body["journey_id"] == 1 and body["segment_index"] == 0
        assert body["visible"] is False
        # Key was absent before the edit (BG-17 default-visible).
        assert body["previous_visible"] is None

        journey = _row(_get_world(client, pid)["journeys"], 1)
        assert journey["segments"][0]["visible"] is False
        # Only the edited segment gained the key.
        assert "visible" not in journey["segments"][1]
        assert journey["segments"][0]["points"] == [[0.1, 0.1], [0.4, 0.2], [0.8, 0.8]]

        shown = _edit(
            client,
            pid,
            "set-journey-segment-visible",
            {"journey_id": 1, "segment_index": 0, "visible": True},
        )
        assert shown.status_code == 200, shown.text
        assert shown.json()["previous_visible"] is False
        journey = _row(_get_world(client, pid)["journeys"], 1)
        assert journey["segments"][0]["visible"] is True
        # The legacy journey still carries no ``segments``/``visible``.
        legacy = _row(_get_world(client, pid)["journeys"], 2)
        assert "segments" not in legacy


class TestJourneyEditsBG21Guards:
    def test_endpoint_move_and_delete_refused_400_endpoint_locked(
        self, client, edit_root
    ):
        pid = _create_project(client)
        before = _get_world(client, pid)
        cases = [
            (
                "move-journey-point",
                {
                    "journey_id": 1,
                    "segment_index": 0,
                    "point_index": 0,
                    "x": 0.5,
                    "y": 0.5,
                },
            ),
            (
                "move-journey-point",
                {
                    "journey_id": 1,
                    "segment_index": 0,
                    "point_index": 2,
                    "x": 0.5,
                    "y": 0.5,
                },
            ),
            (
                "delete-journey-point",
                {"journey_id": 1, "segment_index": 0, "point_index": 0},
            ),
            (
                "delete-journey-point",
                {"journey_id": 1, "segment_index": 0, "point_index": 2},
            ),
        ]
        for op, body in cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 400, (op, body, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["field"] == "point_index", (op, details)
            assert details["reason"] == "endpoint-locked", (op, details)
            assert details["journey_id"] == 1 and details["segment_index"] == 0
        assert _get_world(client, pid) == before

    def test_delete_two_point_segment_refused_400_min_points(self, client, edit_root):
        pid = _create_project(client)
        before = _get_world(client, pid)
        # Segment 1 stores exactly 2 points: the floor fires BEFORE
        # the endpoint lock (TF-ED-27 guard order).
        resp = _edit(
            client,
            pid,
            "delete-journey-point",
            {"journey_id": 1, "segment_index": 1, "point_index": 0},
        )
        assert resp.status_code == 400, resp.text
        details = resp.json()["detail"]["details"]
        assert details["field"] == "point_index"
        assert details["reason"] == "min-points"
        assert details["journey_id"] == 1 and details["segment_index"] == 1
        assert details["point_count"] == 2
        assert _get_world(client, pid) == before

    def test_index_and_coord_guards_400_field_pinned(self, client, edit_root):
        pid = _create_project(client)
        before = _get_world(client, pid)
        cases = [
            (
                "move-journey-point",
                {
                    "journey_id": 1,
                    "segment_index": 0,
                    "point_index": 99,
                    "x": 0.5,
                    "y": 0.5,
                },
                "point_index",
            ),
            (
                "move-journey-point",
                {
                    "journey_id": 1,
                    "segment_index": 0,
                    "point_index": -1,
                    "x": 0.5,
                    "y": 0.5,
                },
                "point_index",
            ),
            (
                "move-journey-point",
                {
                    "journey_id": 1,
                    "segment_index": 0,
                    "point_index": 1,
                    "x": 1.5,
                    "y": 0.5,
                },
                "x",
            ),
            (
                "move-journey-point",
                {
                    "journey_id": 1,
                    "segment_index": 0,
                    "point_index": 1,
                    "x": 0.5,
                    "y": -0.1,
                },
                "y",
            ),
            (
                "insert-journey-point",
                {
                    "journey_id": 1,
                    "segment_index": 0,
                    "after_index": 2,
                    "x": 0.5,
                    "y": 0.5,
                },
                "after_index",
            ),
            (
                "insert-journey-point",
                {
                    "journey_id": 1,
                    "segment_index": 0,
                    "after_index": -1,
                    "x": 0.5,
                    "y": 0.5,
                },
                "after_index",
            ),
            (
                "delete-journey-point",
                {"journey_id": 1, "segment_index": 0, "point_index": 99},
                "point_index",
            ),
        ]
        for op, body, field in cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 400, (op, body, resp.text)
            assert resp.json()["detail"]["details"]["field"] == field, (
                op,
                body,
                resp.text,
            )
        assert _get_world(client, pid) == before

    def test_unknown_journey_and_segment_404_with_kind(self, client, edit_root):
        pid = _create_project(client)
        journey_cases = [
            (
                "move-journey-point",
                {
                    "journey_id": 999,
                    "segment_index": 0,
                    "point_index": 1,
                    "x": 0.5,
                    "y": 0.5,
                },
            ),
            (
                "insert-journey-point",
                {
                    "journey_id": 999,
                    "segment_index": 0,
                    "after_index": 0,
                    "x": 0.5,
                    "y": 0.5,
                },
            ),
            (
                "delete-journey-point",
                {"journey_id": 999, "segment_index": 0, "point_index": 1},
            ),
            (
                "set-journey-segment-visible",
                {"journey_id": 999, "segment_index": 0, "visible": False},
            ),
        ]
        for op, body in journey_cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 404, (op, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["kind"] == "journey", (op, details)
            assert details["journey_id"] == 999, (op, details)

        segment_cases = [
            (
                "move-journey-point",
                {
                    "journey_id": 1,
                    "segment_index": 99,
                    "point_index": 1,
                    "x": 0.5,
                    "y": 0.5,
                },
            ),
            (
                "insert-journey-point",
                {
                    "journey_id": 1,
                    "segment_index": 99,
                    "after_index": 0,
                    "x": 0.5,
                    "y": 0.5,
                },
            ),
            (
                "delete-journey-point",
                {"journey_id": 1, "segment_index": 99, "point_index": 1},
            ),
            (
                "set-journey-segment-visible",
                {"journey_id": 1, "segment_index": 99, "visible": False},
            ),
            # Legacy journey 2 carries no ``segments`` key at all.
            (
                "set-journey-segment-visible",
                {"journey_id": 2, "segment_index": 0, "visible": False},
            ),
            (
                "move-journey-point",
                {
                    "journey_id": 2,
                    "segment_index": 0,
                    "point_index": 1,
                    "x": 0.5,
                    "y": 0.5,
                },
            ),
        ]
        for op, body in segment_cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 404, (op, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["kind"] == "journey_segment", (op, details)
            assert details["journey_id"] == body["journey_id"], (op, details)
            assert details["segment_index"] == body["segment_index"], (op, details)
            assert details["journey_segment_id"] == body["segment_index"], (op, details)

    def test_flag_off_503_and_nothing_written(self, client, edit_root, monkeypatch):
        _root, projects, _versions = edit_root
        pid = _create_project(client)
        before = _get_world(client, pid)
        monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
        resp = _edit(
            client,
            pid,
            "move-journey-point",
            {"journey_id": 1, "segment_index": 0, "point_index": 1, "x": 0.5, "y": 0.5},
        )
        assert resp.status_code == 503, resp.text
        resp = _edit(
            client,
            pid,
            "set-journey-segment-visible",
            {"journey_id": 1, "segment_index": 0, "visible": False},
        )
        assert resp.status_code == 503, resp.text
        # Nothing written (checked via the store: GET is itself 503
        # while the flag is off).
        stored = projects.get(pid)
        assert stored["semantic_world"]["journeys"] == before["journeys"]


class TestEntityCreatesBG22Roundtrip:
    """BG-22 create-burg/marker/label/route + move-label roundtrips."""

    def test_create_burg_roundtrip_and_defaults(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(
            client,
            pid,
            "create-burg",
            {
                "x": 0.4,
                "y": 0.2,
                "name": "  New Burg  ",
                "rank": "town",
                "state_id": 1,
                "province_id": 1,
                "culture_id": 1,
                "population": 42,
            },
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "create_burg"
        assert body["burg_id"] == 3
        assert body["x"] == pytest.approx(0.4) and body["y"] == pytest.approx(0.2)
        assert body["previous"] is None

        burg = _row(_get_world(client, pid)["burgs"], 3)
        assert burg["name"] == "New Burg"
        assert burg["rank"] == "town"
        assert burg["population"] == pytest.approx(42.0)
        assert burg["state_id"] == 1 and burg["province_id"] == 1
        assert burg["culture_id"] == 1
        # (0.4, 0.2) is exactly cell 1's centre: the anchor cell.
        assert burg["cell_id"] == 1

        # Minimal create: defaults only (name "", rank village,
        # population 0.0, ids from anchor cell 0).
        resp = _edit(client, pid, "create-burg", {"x": 0.1, "y": 0.1})
        assert resp.status_code == 200, resp.text
        assert resp.json()["burg_id"] == 4
        burg = _row(_get_world(client, pid)["burgs"], 4)
        assert burg["name"] == "" and burg["rank"] == "village"
        assert burg["population"] == 0.0
        assert burg["cell_id"] == 0
        assert burg["state_id"] == 1 and burg["province_id"] == 1
        assert burg["culture_id"] == 1

    def test_create_marker_and_create_move_label_roundtrip(self, client, edit_root):
        pid = _create_project(client)
        resp = _edit(
            client, pid, "create-marker", {"x": 0.3, "y": 0.3, "label": "  Cairn  "}
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "create_marker"
        assert body["marker_id"] == 2
        marker = _row(_get_world(client, pid)["story_markers"], 2)
        assert marker["name"] == "Cairn"
        assert marker["type"] == "" and marker["burg_id"] is None

        resp = _edit(client, pid, "create-marker", {"x": 0.2, "y": 0.2})
        assert resp.status_code == 200, resp.text
        assert resp.json()["marker_id"] == 3
        assert _row(_get_world(client, pid)["story_markers"], 3)["name"] == ""

        resp = _edit(
            client,
            pid,
            "create-label",
            {"x": 0.5, "y": 0.5, "text": "  Free Label  "},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "create_label"
        assert body["label_id"] == 3 and body["text"] == "Free Label"
        label = _row(_get_world(client, pid)["labels"], 3)
        assert label["text"] == "Free Label"
        assert label["kind"] == "" and label["entity_id"] is None
        # Nearest cell centre to (0.5, 0.5) is cell 1 (0.4, 0.2).
        assert label["cell_id"] == 1

        resp = _edit(client, pid, "move-label", {"label_id": 1, "x": 0.15, "y": 0.85})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "move_label"
        assert body["label_id"] == 1
        assert body["previous"] == pytest.approx([0.1, 0.1])
        label = _row(_get_world(client, pid)["labels"], 1)
        assert label["x"] == pytest.approx(0.15) and label["y"] == pytest.approx(0.85)
        assert label["text"] == "Alpha"  # text untouched by a move

    def test_create_route_roundtrip_default_and_kind(self, client, edit_root):
        pid = _create_project(client)
        # Fixture cells carry no neighbours, so the economy builder
        # cannot resolve a path: documented straight fallback.
        resp = _edit(
            client,
            pid,
            "create-route",
            {"from_burg_id": 1, "to_burg_id": 2},
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "create_route"
        assert body["route_id"] == 3
        assert body["from_burg_id"] == 1 and body["to_burg_id"] == 2
        assert body["kind"] == "road" and body["point_count"] == 2
        route = _row(_get_world(client, pid)["routes"], 3)
        assert route["route_type"] == "road"
        assert route["from_burg"] == 1 and route["to_burg"] == 2
        assert route["points"][0] == pytest.approx([0.1, 0.1])
        assert route["points"][1] == pytest.approx([0.8, 0.8])
        assert route["width_m"] == pytest.approx(6.0)

        resp = _edit(
            client,
            pid,
            "create-route",
            {"from_burg_id": 2, "to_burg_id": 1, "kind": "trail"},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["route_id"] == 4
        assert resp.json()["kind"] == "trail"
        route = _row(_get_world(client, pid)["routes"], 4)
        assert route["route_type"] == "trail"
        assert route["width_m"] == pytest.approx(3.0)


class TestEntityCreatesBG22Guards:
    def test_create_guards_400_field_pinned_and_nothing_written(
        self, client, edit_root
    ):
        pid = _create_project(client)
        before = _get_world(client, pid)
        cases = [
            # Ocean refusal: (0.9, 0.1) is cell 3's centre (ocean).
            ("create-burg", {"x": 0.9, "y": 0.1}, "x", "ocean"),
            ("create-burg", {"x": 1.5, "y": 0.5}, "x", None),
            ("create-burg", {"x": 0.5, "y": -0.1}, "y", None),
            ("create-burg", {"x": 0.1, "y": 0.1, "name": "  "}, "name", None),
            ("create-burg", {"x": 0.1, "y": 0.1, "rank": "mega"}, "rank", None),
            (
                "create-burg",
                {"x": 0.1, "y": 0.1, "population": -1},
                "population",
                None,
            ),
            ("create-marker", {"x": 0.5, "y": 1.5}, "y", None),
            ("create-label", {"x": 0.5, "y": 0.5, "text": "  "}, "text", None),
            ("create-label", {"x": -0.5, "y": 0.5, "text": "Ok"}, "x", None),
            ("move-label", {"label_id": 1, "x": 0.5, "y": 2.0}, "y", None),
            (
                "create-route",
                {"from_burg_id": 1, "to_burg_id": 1},
                "to_burg_id",
                "self-route",
            ),
            (
                "create-route",
                {"from_burg_id": 1, "to_burg_id": 2, "kind": "canal"},
                "kind",
                None,
            ),
        ]
        for op, body, field, reason in cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 400, (op, body, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["field"] == field, (op, body, details)
            if reason is not None:
                assert details["reason"] == reason, (op, body, details)
        assert _get_world(client, pid) == before

    def test_create_unknown_refs_404_kind_pinned(self, client, edit_root):
        pid = _create_project(client)
        before = _get_world(client, pid)
        cases = [
            ("create-burg", {"x": 0.1, "y": 0.1, "state_id": 999}, "state", 999),
            ("create-burg", {"x": 0.1, "y": 0.1, "province_id": 999}, "province", 999),
            ("create-burg", {"x": 0.1, "y": 0.1, "culture_id": 999}, "culture", 999),
            (
                "create-route",
                {"from_burg_id": 999, "to_burg_id": 2},
                "burg",
                999,
            ),
            (
                "create-route",
                {"from_burg_id": 1, "to_burg_id": 999},
                "burg",
                999,
            ),
            ("move-label", {"label_id": 999, "x": 0.5, "y": 0.5}, "label", 999),
        ]
        for op, body, kind, entity_id in cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 404, (op, body, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["kind"] == kind, (op, details)
            assert details[f"{kind}_id"] == entity_id, (op, details)
        assert _get_world(client, pid) == before

    def test_flag_off_503_and_nothing_written(self, client, edit_root, monkeypatch):
        _root, projects, _versions = edit_root
        pid = _create_project(client)
        before = _get_world(client, pid)
        monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
        for op, body in [
            ("create-burg", {"x": 0.1, "y": 0.1}),
            ("create-marker", {"x": 0.5, "y": 0.5}),
            ("create-label", {"x": 0.5, "y": 0.5, "text": "Nope"}),
            ("move-label", {"label_id": 1, "x": 0.5, "y": 0.5}),
            ("create-route", {"from_burg_id": 1, "to_burg_id": 2}),
        ]:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 503, (op, resp.text)
        # Nothing written (checked via the store: GET is itself 503
        # while the flag is off).
        stored = projects.get(pid)
        assert stored["semantic_world"]["burgs"] == before["burgs"]
        assert stored["semantic_world"]["story_markers"] == before["story_markers"]
        assert stored["semantic_world"]["labels"] == before["labels"]
        assert stored["semantic_world"]["routes"] == before["routes"]


class TestEntityDeletesBG23Roundtrip:
    """BG-23 delete-route/marker/label roundtrips (persisted deletes)."""

    def test_delete_route_roundtrip_previous_exact_no_journey_cascade(
        self, client, edit_root
    ):
        pid = _create_project(client)
        before = _get_world(client, pid)
        previous = _row(before["routes"], 1)

        resp = _edit(client, pid, "delete-route", {"route_id": 1})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "delete_route"
        assert body["route_id"] == 1
        # previous is the removed route dict, exact (as GET showed it).
        assert body["previous"] == previous

        world = _get_world(client, pid)
        assert [r["id"] for r in world["routes"]] == [2]
        # No cascade: journeys embed their own points (no route_id
        # as-read) and are byte-identical after the route delete.
        assert world["journeys"] == before["journeys"]
        assert world["burgs"] == before["burgs"]

    def test_delete_marker_roundtrip_previous_exact(self, client, edit_root):
        pid = _create_project(client)
        previous = _row(_get_world(client, pid)["story_markers"], 1)

        resp = _edit(client, pid, "delete-marker", {"marker_id": 1})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "delete_marker"
        assert body["marker_id"] == 1
        assert body["previous"] == previous
        assert _get_world(client, pid)["story_markers"] == []

    def test_delete_label_roundtrip_previous_exact_and_order(self, client, edit_root):
        pid = _create_project(client)
        previous = _row(_get_world(client, pid)["labels"], 1)

        resp = _edit(client, pid, "delete-label", {"label_id": 1})
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["op"] == "delete_label"
        assert body["label_id"] == 1
        assert body["previous"] == previous

        world = _get_world(client, pid)
        # Remaining labels keep their stored order.
        assert [label["id"] for label in world["labels"]] == [2]


class TestEntityDeletesBG23Guards:
    def test_unknown_ids_404_kind_pinned_and_nothing_written(self, client, edit_root):
        pid = _create_project(client)
        before = _get_world(client, pid)
        cases = [
            ("delete-route", {"route_id": 999}, "route", 999),
            ("delete-marker", {"marker_id": 999}, "marker", 999),
            ("delete-label", {"label_id": 999}, "label", 999),
        ]
        for op, body, kind, entity_id in cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 404, (op, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["kind"] == kind, (op, details)
            assert details[f"{kind}_id"] == entity_id, (op, details)
        assert _get_world(client, pid) == before

    def test_missing_or_null_id_400_field_pinned_and_nothing_written(
        self, client, edit_root
    ):
        pid = _create_project(client)
        before = _get_world(client, pid)
        cases = [
            ("delete-route", {}, "route_id"),
            ("delete-route", {"route_id": None}, "route_id"),
            ("delete-marker", {}, "marker_id"),
            ("delete-marker", {"marker_id": None}, "marker_id"),
            ("delete-label", {}, "label_id"),
            ("delete-label", {"label_id": None}, "label_id"),
        ]
        for op, body, field in cases:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 400, (op, body, resp.text)
            details = resp.json()["detail"]["details"]
            assert details["field"] == field, (op, body, details)
        assert _get_world(client, pid) == before

    def test_flag_off_503_and_nothing_written(self, client, edit_root, monkeypatch):
        _root, projects, _versions = edit_root
        pid = _create_project(client)
        before = _get_world(client, pid)
        monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
        for op, body in [
            ("delete-route", {"route_id": 1}),
            ("delete-marker", {"marker_id": 1}),
            ("delete-label", {"label_id": 1}),
        ]:
            resp = _edit(client, pid, op, body)
            assert resp.status_code == 503, (op, resp.text)
        # Nothing written (checked via the store: GET is itself 503
        # while the flag is off).
        stored = projects.get(pid)
        assert stored["semantic_world"]["routes"] == before["routes"]
        assert stored["semantic_world"]["story_markers"] == before["story_markers"]
        assert stored["semantic_world"]["labels"] == before["labels"]
