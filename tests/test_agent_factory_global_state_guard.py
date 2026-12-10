"""Regression coverage for the suite-wide Agent Factory global-state guard.

The autouse ``restore_agent_factory_globals`` fixture in ``tests/conftest.py`` is
the backstop for tests that replace Agent Factory's engine factory or the
feature-flag singleton with direct assignments. This test deliberately performs
those mutations and then drives the fixture's teardown in the same test, so the
restoration is verified without relying on cross-test ordering.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest


def _guard_fixture():
    path = Path(__file__).with_name("conftest.py")
    spec = importlib.util.spec_from_file_location("_agent_factory_guard_conftest", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.restore_agent_factory_globals


def test_guard_restores_engine_factory_and_feature_flag_singleton():
    from common_lib.modules.agent_factory import db as agent_factory_db
    from common_lib.modules.common.feature_flags import FeatureFlagStore

    original_engine_factory = agent_factory_db.get_agent_factory_engine
    original_engine = getattr(agent_factory_db, "_ENGINE", None)
    original_engine_url = getattr(agent_factory_db, "_ENGINE_URL", None)
    original_flag_store = FeatureFlagStore._instance

    replacement_engine = object()
    replacement_flag_store = object()

    def replacement_engine_factory():
        return replacement_engine

    guard = _guard_fixture().__wrapped__()
    next(guard)
    try:
        agent_factory_db.get_agent_factory_engine = replacement_engine_factory
        agent_factory_db._ENGINE = replacement_engine
        agent_factory_db._ENGINE_URL = "sqlite:///guard-regression.db"
        FeatureFlagStore._instance = replacement_flag_store

        assert agent_factory_db.get_agent_factory_engine is replacement_engine_factory
        assert agent_factory_db._ENGINE is replacement_engine
        assert FeatureFlagStore._instance is replacement_flag_store
    finally:
        with pytest.raises(StopIteration):
            next(guard)

    assert agent_factory_db.get_agent_factory_engine is original_engine_factory
    assert getattr(agent_factory_db, "_ENGINE", None) is original_engine
    assert getattr(agent_factory_db, "_ENGINE_URL", None) == original_engine_url
    assert FeatureFlagStore._instance is original_flag_store
