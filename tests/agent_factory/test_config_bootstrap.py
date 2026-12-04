"""Backend startup wires the Agent Factory ConfigService to the app database."""

from __future__ import annotations


def test_bootstrap_delegates_to_common_lib_binding(monkeypatch):
    from common_lib.modules.agent_factory.config import service as config_service

    calls: list[bool] = []

    def _fake_bind():
        calls.append(True)
        return "bound-service"

    monkeypatch.setattr(config_service, "bind_config_service", _fake_bind)

    from app.core.agent_factory_bootstrap import bind_agent_factory_config_service

    assert bind_agent_factory_config_service() == "bound-service"
    assert calls == [True]


def test_bootstrap_binds_the_agent_factory_engine(monkeypatch):
    from sqlmodel import SQLModel, create_engine

    from common_lib.modules.agent_factory import db as db_module
    from common_lib.modules.agent_factory.config.service import (
        get_config_service,
        set_config_service,
    )

    engine = create_engine("sqlite:///:memory:")
    tables = [t for t in SQLModel.metadata.sorted_tables if not t.schema]
    SQLModel.metadata.create_all(engine, tables=tables)
    monkeypatch.setattr(db_module, "get_agent_factory_engine", lambda: engine)

    from app.core.agent_factory_bootstrap import bind_agent_factory_config_service

    try:
        bound = bind_agent_factory_config_service()
        assert bound is get_config_service()
        assert bound._engine is engine
    finally:
        set_config_service(None)
