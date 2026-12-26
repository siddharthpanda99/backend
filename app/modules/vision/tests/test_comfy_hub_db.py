"""CPU unit tests for DB-sourced comfy_hub workflow endpoints.

Covers the helpers in ``sota_generation.py`` (normalize + DB fetch/list)
against an in-memory SQLite ``workflow_definitions`` table, plus a
subprocess test of ``mt_run_yaml.py`` loading a ``.json`` definition
exported from the comfy_hub_extract_palette YAML (the shape the DB
holds in its ``definition`` column). No network, no GPU.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from sqlmodel import Session, SQLModel, create_engine

REPO_ROOT = Path("/home/siddharth/Documents/Dev/agentic-platform")
COMMON_LIB_SRC = REPO_ROOT / "Backend Monorepo/Python Libs/common_lib/src"
PALETTE_YAML = (
    COMMON_LIB_SRC
    / "common_lib/templates/workflows/comfy_hub_extract_palette.workflow.yaml"
)
DRIVER = REPO_ROOT / "Backend Monorepo/Python Libs/common_lib/scripts/mt_run_yaml.py"
PALETTE_INPUT_IMAGE = "/home/siddharth/Downloads/e1bc812cc345f76b8f067bc99906e40f.jpg"


@pytest.fixture()
def session():
    from common_lib.modules.workflows.standard.models.definition import (
        WorkflowDefinitionRecord,
    )

    engine = create_engine("sqlite://")
    SQLModel.metadata.create_all(engine, tables=[WorkflowDefinitionRecord.__table__])
    with Session(engine) as s:
        s.add(
            WorkflowDefinitionRecord(
                id="comfy_hub_alpha",
                name="Alpha Row Name",
                description="alpha from row",
                status="ACTIVE",
                definition={
                    "id": "comfy_hub_alpha",
                    "name": "Alpha From Definition",
                    "description": "alpha from definition",
                    "parameters": {"prompt": {"type": "string", "default": "hi"}},
                    "nodes": [
                        {"id": "n1", "name": "Node One", "type": "vision.alpha"},
                        {"id": "n2", "type": "vision.beta"},
                    ],
                },
                input_schema={"ignored": True},
            )
        )
        s.add(
            WorkflowDefinitionRecord(
                id="comfy_hub_beta",
                name="Beta Row Name",
                description=None,
                status="ACTIVE",
                definition={},
                input_schema={"seed": {"type": "integer", "default": 1}},
            )
        )
        s.add(
            WorkflowDefinitionRecord(
                id="comfy_hub_inactive",
                name="Inactive",
                status="DISABLED",
                definition={"nodes": []},
            )
        )
        s.add(
            WorkflowDefinitionRecord(
                id="other_workflow",
                name="Other",
                status="ACTIVE",
                definition={"nodes": []},
            )
        )
        s.commit()
        yield s


class TestNormalizeComfyHubId:
    def test_accepts_bare_id(self):
        from app.modules.vision.routes.sota_generation import _normalize_comfy_hub_id

        assert (
            _normalize_comfy_hub_id("comfy_hub_extract_palette")
            == "comfy_hub_extract_palette"
        )

    def test_accepts_legacy_filename(self):
        from app.modules.vision.routes.sota_generation import _normalize_comfy_hub_id

        assert (
            _normalize_comfy_hub_id(
                "comfy_hub_birefnet_remove_background.workflow.yaml"
            )
            == "comfy_hub_birefnet_remove_background"
        )

    @pytest.mark.parametrize(
        "raw",
        [
            "../comfy_hub_x",
            "comfy_hub_x/../../etc/passwd",
            "comfy_hub_x\\..\\secret",
            "/abs/comfy_hub_x.workflow.yaml",
            "other_workflow",
            "other_workflow.workflow.yaml",
            "comfy_hub_x.yaml",
            "comfy_hub_x.json",
            "comfy_hub_",
            "",
        ],
    )
    def test_rejects_traversal_and_other_ids(self, raw):
        from app.modules.vision.routes.sota_generation import _normalize_comfy_hub_id

        with pytest.raises(HTTPException) as excinfo:
            _normalize_comfy_hub_id(raw)
        assert excinfo.value.status_code == 400


class TestFetchComfyHubDefinitions:
    def test_returns_only_active_comfy_rows(self, session):
        from app.modules.vision.routes.sota_generation import (
            _fetch_comfy_hub_definitions,
        )

        rows = _fetch_comfy_hub_definitions(session)
        assert [r.id for r in rows] == ["comfy_hub_alpha", "comfy_hub_beta"]

    def test_list_item_shape_from_definition(self, session):
        from app.modules.vision.routes.sota_generation import (
            _comfy_hub_list_item,
            _fetch_comfy_hub_definitions,
        )

        items = [_comfy_hub_list_item(r) for r in _fetch_comfy_hub_definitions(session)]
        alpha = items[0]
        assert alpha["id"] == "comfy_hub_alpha"
        assert alpha["filename"] == "comfy_hub_alpha.workflow.yaml"
        assert alpha["name"] == "Alpha From Definition"
        assert alpha["description"] == "alpha from definition"
        assert alpha["parameters"]["prompt"]["default"] == "hi"
        assert alpha["node_count"] == 2
        assert alpha["nodes"][0] == {
            "id": "n1",
            "name": "Node One",
            "type": "vision.alpha",
        }
        assert alpha["nodes"][1]["id"] == "n2"

    def test_list_item_falls_back_to_row_columns(self, session):
        from app.modules.vision.routes.sota_generation import (
            _comfy_hub_list_item,
            _fetch_comfy_hub_definition,
        )

        beta = _fetch_comfy_hub_definition(session, "comfy_hub_beta")
        assert beta is not None
        item = _comfy_hub_list_item(beta)
        assert item["name"] == "Beta Row Name"
        assert item["description"] == ""
        assert item["parameters"] == {"seed": {"type": "integer", "default": 1}}
        assert item["node_count"] == 0
        assert item["nodes"] == []

    def test_fetch_single_inactive_or_missing_returns_none(self, session):
        from app.modules.vision.routes.sota_generation import (
            _fetch_comfy_hub_definition,
        )

        assert _fetch_comfy_hub_definition(session, "comfy_hub_inactive") is None
        assert _fetch_comfy_hub_definition(session, "comfy_hub_missing") is None
        assert _fetch_comfy_hub_definition(session, "comfy_hub_alpha") is not None


class TestDriverJsonDefinition:
    """mt_run_yaml.py must load a .json definition (DB export shape)."""

    def test_driver_runs_from_json_definition(self, tmp_path):
        yaml = pytest.importorskip("yaml")
        if not PALETTE_INPUT_IMAGE or not os.path.isfile(PALETTE_INPUT_IMAGE):
            pytest.skip(f"palette input image not present: {PALETTE_INPUT_IMAGE}")

        definition = yaml.safe_load(PALETTE_YAML.read_text(encoding="utf-8"))
        json_path = tmp_path / "workflow_definition.json"
        json_path.write_text(json.dumps(definition), encoding="utf-8")
        outdir = tmp_path / "out"

        env = dict(os.environ)
        env.update(
            {
                "YAML_PATH": str(json_path),
                "GOLDEN_PNG": "",
                "OUTDIR": str(outdir),
                "NODE_ID": "",
                "FLAGS_CSV": "image_processing.color_palette.enabled",
                "OVERRIDES_JSON": json.dumps(
                    {
                        "image_path": PALETTE_INPUT_IMAGE,
                        "bar_width": 192,
                        "bar_height": 108,
                        "sample_size": 64,
                    }
                ),
                "PYTHONPATH": str(COMMON_LIB_SRC),
            }
        )
        proc = subprocess.run(
            [sys.executable, str(DRIVER)],
            env=env,
            capture_output=True,
            text=True,
            timeout=600,
        )
        assert proc.returncode == 0, proc.stdout[-2000:] + proc.stderr[-2000:]
        assert (outdir / "output.png").is_file()
        meta = json.loads((outdir / "metadata.json").read_text(encoding="utf-8"))
        assert meta["status"] == "PASS-PENDING-VISUAL"
