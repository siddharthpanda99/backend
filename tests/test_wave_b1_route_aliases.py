"""Wave B1 route-alignment tests (backend only, no server/GPU).

- V7: background-removal router must not double-prefix (registry owns
  ``/image-processing/background-removal``; frontend calls
  ``/api/v1/image-processing/background-removal/remove``).
- V10: ``POST /workflows/execute`` + ``GET /workflows/executions/{id}``
  delegate routes exist with the panel's contract.
- SAM3: bare-root/segment aliases exist and stay on HOLD (501, no execution).
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

_BACKEND_ROOT = Path(__file__).resolve().parents[1]
_REPO_ROOT = _BACKEND_ROOT.parents[1]
for _p in (
    str(_BACKEND_ROOT),
    str(_REPO_ROOT / "Backend Monorepo" / "Python Libs" / "common_lib" / "src"),
):
    if _p not in sys.path:
        sys.path.insert(0, _p)


def _route_methods(router) -> set[tuple[str, str]]:
    out: set[tuple[str, str]] = set()
    for route in router.routes:
        for method in getattr(route, "methods", set()) or set():
            out.add((route.path, method))
    return out


def test_v7_background_removal_no_double_prefix() -> None:
    from app.modules.image_processing.routes.background_removal_routes import router

    assert router.prefix in ("", None)
    paths = _route_methods(router)
    assert ("/remove", "POST") in paths
    # Registry prefix (app/core/routers.py) + router path == frontend URL.
    routers_py = (_BACKEND_ROOT / "app" / "core" / "routers.py").read_text(
        encoding="utf-8"
    )
    assert '"/image-processing/background-removal"' in routers_py
    frontend_url = "/api/v1/image-processing/background-removal/remove"
    computed = "/api/v1" + "/image-processing/background-removal" + "/remove"
    assert computed == frontend_url
    assert "background-removal/background-removal" not in computed


def test_v10_workflows_execute_and_executions_routes_exist() -> None:
    from app.modules.workflows.routes.index import router

    routes = _route_methods(router)
    assert ("/execute", "POST") in routes
    assert ("/executions/{execution_id}", "GET") in routes


def test_v10_execution_status_mapping() -> None:
    from app.modules.workflows.routes.index import _frontend_job_status

    assert _frontend_job_status("pending") == "queued"
    assert _frontend_job_status("queued") == "queued"
    assert _frontend_job_status("running") == "running"
    assert _frontend_job_status("completed") == "completed"
    assert _frontend_job_status("failed") == "failed"
    assert _frontend_job_status(None) == "queued"


def test_sam3_alias_routes_exist_and_hold() -> None:
    from fastapi import HTTPException

    from app.modules.sam3.routes.router import (
        router,
        sam3_segment_alias,
        sam3_segment_root_alias,
    )

    routes = _route_methods(router)
    assert ("/segment", "POST") in routes
    assert (("", "POST") in routes) or (("/", "POST") in routes)

    # HOLD: aliases must not execute segmentation — they raise 501 directly.
    with pytest.raises(HTTPException) as exc_root:
        asyncio.run(sam3_segment_root_alias(payload={"image": "x"}))
    assert exc_root.value.status_code == 501

    with pytest.raises(HTTPException) as exc_seg:
        asyncio.run(sam3_segment_alias(payload={"image": "x"}))
    assert exc_seg.value.status_code == 501
