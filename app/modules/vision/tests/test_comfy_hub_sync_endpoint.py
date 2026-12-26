"""CPU tests for POST /comfy-hub/sync guard + happy-path shape (no server/GPU).

Follows test_comfy_hub_db.py patterns: direct endpoint-function calls with
monkeypatched sync function, plus lock-held 409.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException


def _run(coro):
    return asyncio.run(coro)


class TestSyncEndpoint:
    def test_409_while_lock_held(self):
        from app.modules.vision.routes import sota_generation as mod

        assert mod._COMFY_HUB_SYNC_LOCK.acquire(blocking=False)
        try:
            with pytest.raises(HTTPException) as excinfo:
                _run(mod.sync_comfy_hub_workflows())
            assert excinfo.value.status_code == 409
            assert "already in progress" in str(excinfo.value.detail)
        finally:
            mod._COMFY_HUB_SYNC_LOCK.release()

    def test_happy_path_shape(self, monkeypatch):
        import common_lib.modules.workflows.standard.registry.comfy_hub_sync as sync_mod
        from app.modules.vision.routes import sota_generation as mod

        monkeypatch.setattr(
            sync_mod,
            "sync_comfy_hub_definitions",
            lambda **kw: {
                "inserted": 1,
                "updated": 2,
                "skipped": 0,
                "failed": 0,
                "ids": ["comfy_hub_alpha"],
                "errors": [],
                "files_found": 3,
                "dry_run": False,
                "config_updated": 0,
                "inserted_ids": ["comfy_hub_alpha"],
                "updated_ids": [],
                "config_updated_ids": [],
                "skipped_items": [],
                "failed_items": [],
            },
        )
        result = _run(mod.sync_comfy_hub_workflows())
        for key in (
            "inserted",
            "updated",
            "skipped",
            "failed",
            "ids",
            "errors",
            "synced_at",
        ):
            assert key in result
        assert result["inserted"] == 1 and result["updated"] == 2
        assert result["synced_at"]  # ISO timestamp present
        # lock released after call
        assert mod._COMFY_HUB_SYNC_LOCK.acquire(blocking=False)
        mod._COMFY_HUB_SYNC_LOCK.release()
