"""Route coverage for the Agent Factory communication fan-out audit lookup."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

import common_lib.modules.agent_factory.feature_flags  # noqa: F401
from common_lib.modules.agent_factory.agents.models import AgentInstance, AgentProfile
from common_lib.modules.agent_factory.communication.models import (
    MailboxMessageCreate,
    MessageType,
)
from common_lib.modules.agent_factory.communication.service import CommunicationService
from common_lib.modules.common.feature_flags import FeatureFlagStore

import app.modules.agent_factory.communication.routes as communication_routes


def _mk_agent(engine, name: str, tenant_id: str) -> AgentInstance:
    with Session(engine) as session:
        profile = AgentProfile(name=name, role="researcher", tenant_id=tenant_id)
        session.add(profile)
        session.commit()
        session.refresh(profile)
        instance = AgentInstance(
            profile_id=profile.id,
            runtime_provider="nexus_native",
            tenant_id=tenant_id,
        )
        session.add(instance)
        session.commit()
        session.refresh(instance)
    return instance


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(FeatureFlagStore, "_instance", None)
    store = FeatureFlagStore()
    for flag in ("agent_factory", "agent_factory.communication"):
        store.set_enabled(flag, True, persist=False)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [table for table in SQLModel.metadata.sorted_tables if not table.schema]
    SQLModel.metadata.create_all(engine, tables=tables, checkfirst=True)
    service = CommunicationService(engine=engine)
    monkeypatch.setattr(communication_routes, "_service", service)

    app = FastAPI()
    app.include_router(
        communication_routes.router, prefix="/agent-factory/communication"
    )
    with TestClient(app) as test_client:
        yield test_client, engine, service


def test_fanout_lookup_by_primary_and_copy_id_is_tenant_scoped(client):
    test_client, engine, service = client
    tenant_id = "tenant-a"
    sender = _mk_agent(engine, "sender", tenant_id)
    observer = _mk_agent(engine, "observer", tenant_id)
    alice = _mk_agent(engine, "Alice", tenant_id)

    sent = service.send_message(
        MailboxMessageCreate(
            sender_agent_id=sender.id,
            recipient_agent_id=observer.id,
            message_type=MessageType.INFORMATION,
            subject="Review requested",
            body={"text": "@Alice please review"},
            tenant_id=tenant_id,
        ),
        tenant_id,
        participant_agent_ids=[alice.id],
        return_audit=True,
    )
    fanout = sent.fanout
    copy_id = next(
        message_id
        for message_id in fanout.message_ids
        if message_id != fanout.primary_message_id
    )

    by_primary = test_client.get(
        f"/agent-factory/communication/mailbox/{fanout.primary_message_id}/fanout",
        params={"tenant_id": tenant_id},
    )
    assert by_primary.status_code == 200, by_primary.text
    assert by_primary.json()["id"] == str(fanout.id)
    assert by_primary.json()["message_count"] == 2

    by_copy = test_client.get(
        f"/agent-factory/communication/mailbox/{copy_id}/fanout",
        params={"tenant_id": tenant_id},
    )
    assert by_copy.status_code == 200, by_copy.text
    assert by_copy.json()["primary_message_id"] == str(fanout.primary_message_id)
    assert by_copy.json()["message_ids"] == [str(v) for v in fanout.message_ids]

    foreign_tenant = test_client.get(
        f"/agent-factory/communication/mailbox/{fanout.primary_message_id}/fanout",
        params={"tenant_id": "tenant-b"},
    )
    assert foreign_tenant.status_code == 404, foreign_tenant.text
