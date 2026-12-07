"""Suite-wide guards against Agent Factory global-state leaks.

Several route tests replace the Agent Factory engine factory or the feature-flag
singleton.  ``monkeypatch`` handles fixtures, but a direct module-level or
test-body assignment would otherwise survive the test and change the behaviour
of every later module in the same pytest process.  Restore those globals after
each test as a backstop; the individual tests still own their setup.

Imports are deliberately inside the fixture: importing ``common_lib`` at
collection time would initialise its database configuration before test modules
(such as Character Studio) get a chance to point it at a temporary SQLite file.
"""

from __future__ import annotations

import pytest


@pytest.fixture(autouse=True)
def restore_agent_factory_globals():
    from common_lib.modules.agent_factory import db as agent_factory_db
    from common_lib.modules.common.feature_flags import FeatureFlagStore

    original_engine_factory = agent_factory_db.get_agent_factory_engine
    original_engine = getattr(agent_factory_db, "_ENGINE", None)
    original_engine_url = getattr(agent_factory_db, "_ENGINE_URL", None)
    original_flag_store = FeatureFlagStore._instance
    try:
        yield
    finally:
        if agent_factory_db.get_agent_factory_engine is not original_engine_factory:
            agent_factory_db.get_agent_factory_engine = original_engine_factory
        if getattr(agent_factory_db, "_ENGINE", None) is not original_engine:
            agent_factory_db._ENGINE = original_engine
        if getattr(agent_factory_db, "_ENGINE_URL", None) != original_engine_url:
            agent_factory_db._ENGINE_URL = original_engine_url
        if FeatureFlagStore._instance is not original_flag_store:
            FeatureFlagStore._instance = original_flag_store
