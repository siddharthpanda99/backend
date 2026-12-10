"""Route and lifecycle coverage for unified orchestration executions (NAOE §20)."""

from __future__ import annotations

import asyncio
import threading
import time
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

import common_lib.modules.agent_factory.feature_flags  # noqa: F401
from common_lib.modules.agent_factory.agents.models import AgentInstance, AgentProfile
from common_lib.modules.agent_factory.communication.service import CommunicationService
from common_lib.modules.agent_factory.events.schemas import EventPublishRequest
from common_lib.modules.agent_factory.events.service import (
    EventStoreService,
    get_shared_event_store_service,
)
from common_lib.modules.agent_factory.convoys.models import Convoy
from common_lib.modules.agent_factory.missions.models import Mission
from common_lib.modules.agent_factory.orchestration.service import OrchestrationService
from common_lib.modules.common.feature_flags import FeatureFlagStore

from app.modules.agent_factory.orchestration.routes import (
    get_orchestration_service,
    router,
)


@pytest.fixture()
def orchestration_client(monkeypatch):
    monkeypatch.setattr(FeatureFlagStore, "_instance", None)
    store = FeatureFlagStore()
    for flag in (
        "agent_factory",
        "agent_factory.orchestration",
        "agent_factory.work_items",
        "agent_factory.communication",
        "agent_factory.events",
    ):
        store.set_enabled(flag, True, persist=False)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [t for t in SQLModel.metadata.sorted_tables if not t.schema]
    SQLModel.metadata.create_all(engine, tables=tables, checkfirst=True)
    service = OrchestrationService(engine=engine)

    app = FastAPI()
    app.include_router(router, prefix="/agent-factory/orchestration")
    app.dependency_overrides[get_orchestration_service] = lambda: service
    with TestClient(app) as client:
        yield engine, service, client


def _create_agent(engine, name: str, tenant: str = "default"):
    profile = AgentProfile(name=name, role="researcher", tenant_id=tenant)
    with Session(engine, expire_on_commit=False) as session:
        session.add(profile)
        session.commit()
        session.refresh(profile)
        instance = AgentInstance(
            profile_id=profile.id,
            runtime_provider="nexus_native",
            tenant_id=tenant,
        )
        session.add(instance)
        session.commit()
        session.refresh(instance)
    return profile, instance


def test_execution_lifecycle_and_tenant_checks(orchestration_client):
    _, _, client = orchestration_client

    created = client.post(
        "/agent-factory/orchestration/executions",
        json={"objective": "Ship §20", "kind": "MISSION"},
    )
    assert created.status_code == 200, created.text
    execution = created.json()
    assert execution["status"] == "RUNNING"
    assert execution["started_at"] is not None
    execution_id = execution["id"]

    listed = client.get("/agent-factory/orchestration/executions")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    fetched = client.get(f"/agent-factory/orchestration/executions/{execution_id}")
    assert fetched.status_code == 200
    assert fetched.json()["objective"] == "Ship §20"

    patched = client.patch(
        f"/agent-factory/orchestration/executions/{execution_id}",
        json={"objective": "Ship §20 fully"},
    )
    assert patched.status_code == 200
    assert patched.json()["objective"] == "Ship §20 fully"

    paused = client.post(f"/agent-factory/orchestration/executions/{execution_id}/pause")
    assert paused.status_code == 200
    assert paused.json()["status"] == "PAUSED"
    assert (
        client.post(f"/agent-factory/orchestration/executions/{execution_id}/pause").status_code
        == 409
    )

    resumed = client.post(f"/agent-factory/orchestration/executions/{execution_id}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "RUNNING"

    cancelled = client.post(
        f"/agent-factory/orchestration/executions/{execution_id}/cancel",
        params={"reason": "superseded"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["error"] == "superseded"
    assert (
        client.post(f"/agent-factory/orchestration/executions/{execution_id}/resume").status_code
        == 409
    )

    # Tenant isolation: the same id is not visible from another tenant.
    hidden = client.get(
        f"/agent-factory/orchestration/executions/{execution_id}",
        params={"tenant_id": "other"},
    )
    assert hidden.status_code == 404
    assert client.get(
        "/agent-factory/orchestration/executions", params={"tenant_id": "other"}
    ).json()["count"] == 0


def test_execution_subresources_and_message_routing(orchestration_client):
    engine, _, client = orchestration_client
    _, agent = _create_agent(engine, "Worker")
    mission_id = uuid.uuid4()
    with Session(engine) as session:
        session.add(
            Mission(
                id=mission_id,
                tenant_id="default",
                name="§20 mission",
                objective="Expose subresources",
                status="ACTIVE",
            )
        )
        session.commit()
    board = CommunicationService(engine=engine).create_board(
        {"name": "Execution board", "mission_id": mission_id}, "default"
    )

    created = client.post(
        "/agent-factory/orchestration/executions",
        json={
            "objective": "Subresource execution",
            "mission_id": str(mission_id),
            "board_id": str(board.id),
        },
    )
    assert created.status_code == 200, created.text
    execution_id = created.json()["id"]

    added_agent = client.post(
        f"/agent-factory/orchestration/executions/{execution_id}/agents",
        json={"agent_instance_id": str(agent.id)},
    )
    assert added_agent.status_code == 200, added_agent.text
    agents = client.get(f"/agent-factory/orchestration/executions/{execution_id}/agents")
    assert agents.status_code == 200
    assert agents.json()["count"] == 1
    assert agents.json()["items"][0]["id"] == str(agent.id)

    task = client.post(
        f"/agent-factory/orchestration/executions/{execution_id}/tasks",
        json={
            "title": "Implement execution API",
            "assignee_agent_id": str(agent.id),
            "dependencies": [],
        },
    )
    assert task.status_code == 200, task.text
    assert task.json()["mission_id"] == str(mission_id)
    tasks = client.get(f"/agent-factory/orchestration/executions/{execution_id}/tasks")
    assert tasks.status_code == 200
    assert tasks.json()["count"] == 1

    graph = client.get(f"/agent-factory/orchestration/executions/{execution_id}/graph")
    assert graph.status_code == 200
    assert [node["id"] for node in graph.json()["nodes"]] == [task.json()["id"]]

    board_response = client.get(
        f"/agent-factory/orchestration/executions/{execution_id}/board"
    )
    assert board_response.status_code == 200
    assert board_response.json()["board"]["id"] == str(board.id)

    message = client.post(
        f"/agent-factory/orchestration/executions/{execution_id}/messages",
        json={
            "sender_agent_id": str(agent.id),
            "recipient_agent_id": str(agent.id),
            "subject": "Execution update",
            "body": {"text": "progress"},
        },
    )
    assert message.status_code == 200, message.text
    assert message.json()["mission_id"] == str(mission_id)

    events = client.get(f"/agent-factory/orchestration/executions/{execution_id}/events")
    assert events.status_code == 200
    assert events.json()["total"] == 0

    # Subresources are tenant scoped too.
    assert client.get(
        f"/agent-factory/orchestration/executions/{execution_id}/agents",
        params={"tenant_id": "other"},
    ).status_code == 404


def test_execution_stream_starts_with_reconnect_snapshot(orchestration_client):
    engine, service, client = orchestration_client
    _, agent = _create_agent(engine, "Snapshot Worker")
    execution = service.create_execution({"objective": "Stream me"})
    service.add_agent(execution.id, agent.id)

    async def first_frame():
        stream = service.stream_execution(execution.id)
        try:
            return await anext(stream)
        finally:
            await stream.aclose()

    frame = asyncio.run(first_frame())
    assert frame["event"] == "snapshot"
    snapshot = frame["data"]
    assert snapshot["execution"]["id"] == str(execution.id)
    assert snapshot["agents"][0]["id"] == str(agent.id)
    assert snapshot["tasks"] == []
    assert snapshot["graph"] == {"nodes": [], "edges": []}

    # The streaming endpoint validates the execution before opening the stream.
    missing = client.get(
        f"/agent-factory/orchestration/executions/{uuid.uuid4()}/events/stream"
    )
    assert missing.status_code == 404


def test_execution_stream_receives_events_published_after_subscribe(
    orchestration_client,
):
    engine, service, _ = orchestration_client
    execution = service.create_execution({"objective": "Live stream"})

    async def scenario():
        stream = service.stream_execution(execution.id, heartbeat_interval=30)
        try:
            first = await anext(stream)
            assert first["event"] == "snapshot"

            # Consuming the initial heartbeat means stream_events has registered
            # its queue in the shared service's subscriber registry.
            heartbeat = await anext(stream)
            assert heartbeat["event"] == "heartbeat"

            published = get_shared_event_store_service(engine).publish_event(
                EventPublishRequest(
                    event_type="execution.progress",
                    category="execution",
                    correlation_id=str(execution.id),
                    payload={"status": "LIVE"},
                )
            )

            frame = await asyncio.wait_for(anext(stream), timeout=2)
            return published, frame
        finally:
            await stream.aclose()

    published, frame = asyncio.run(scenario())
    assert frame["event"] == "message"
    assert frame["data"]["id"] == str(published.event_id)
    assert frame["data"]["event_type"] == "execution.progress"
    assert frame["data"]["payload"] == {"status": "LIVE"}


def test_execution_stream_receives_events_from_separate_service_instance(
    orchestration_client,
):
    """Publishers that construct EventStoreService directly still reach the stream."""
    engine, service, _ = orchestration_client
    execution = service.create_execution({"objective": "Cross-instance stream"})

    async def scenario():
        stream = service.stream_execution(execution.id, heartbeat_interval=30)
        try:
            first = await anext(stream)
            assert first["event"] == "snapshot"

            # The heartbeat confirms stream_events has registered its queue.
            heartbeat = await anext(stream)
            assert heartbeat["event"] == "heartbeat"

            publisher = EventStoreService(engine=engine)
            published = publisher.publish_event(
                EventPublishRequest(
                    event_type="mission.work_item.completed",
                    category="work_item",
                    correlation_id=str(execution.id),
                    payload={"status": "DONE"},
                )
            )

            frame = await asyncio.wait_for(anext(stream), timeout=2)
            return published, frame
        finally:
            await stream.aclose()

    published, frame = asyncio.run(scenario())
    assert frame["event"] == "message"
    assert frame["data"]["id"] == str(published.event_id)
    assert frame["data"]["event_type"] == "mission.work_item.completed"
    assert frame["data"]["payload"] == {"status": "DONE"}


def test_execution_stream_replay_applies_execution_scope(orchestration_client):
    engine, service, _ = orchestration_client
    execution = service.create_execution({"objective": "Replay scope"})
    events = get_shared_event_store_service(engine)

    baseline = events.publish_event(
        EventPublishRequest(
            event_type="execution.started",
            category="execution",
            correlation_id=str(execution.id),
        )
    )
    time.sleep(0.01)
    matching = events.publish_event(
        EventPublishRequest(
            event_type="execution.progress",
            category="execution",
            correlation_id=str(execution.id),
        )
    )
    other_execution = events.publish_event(
        EventPublishRequest(
            event_type="execution.progress",
            category="execution",
            correlation_id=str(uuid.uuid4()),
        )
    )
    other_tenant = events.publish_event(
        EventPublishRequest(
            event_type="execution.progress",
            category="execution",
            tenant_id="other",
            correlation_id=str(execution.id),
        )
    )

    async def replay():
        stream = service.stream_execution(
            execution.id,
            last_event_id=baseline.event_id,
            heartbeat_interval=30,
        )
        frames = []
        try:
            snapshot = await anext(stream)
            assert snapshot["event"] == "snapshot"
            while True:
                frame = await asyncio.wait_for(anext(stream), timeout=2)
                if frame["event"] == "heartbeat":
                    break
                frames.append(frame)
        finally:
            await stream.aclose()
        return frames

    frames = asyncio.run(replay())
    assert [frame["data"]["id"] for frame in frames] == [str(matching.event_id)]
    replayed_ids = {frame["data"]["id"] for frame in frames}
    assert str(other_execution.event_id) not in replayed_ids
    assert str(other_tenant.event_id) not in replayed_ids


def _replay_event_ids(service, execution, last_event_id):
    async def replay():
        stream = service.stream_execution(
            execution.id,
            last_event_id=last_event_id,
            heartbeat_interval=30,
        )
        frames = []
        try:
            snapshot = await anext(stream)
            assert snapshot["event"] == "snapshot"
            while True:
                frame = await asyncio.wait_for(anext(stream), timeout=2)
                if frame["event"] == "heartbeat":
                    break
                frames.append(frame)
        finally:
            await stream.aclose()
        return frames

    return asyncio.run(replay())


def test_execution_stream_replay_filters_by_mission_scope(orchestration_client):
    engine, service, _ = orchestration_client
    mission_id = uuid.uuid4()
    other_mission_id = uuid.uuid4()
    with Session(engine) as session:
        session.add(
            Mission(
                id=mission_id,
                tenant_id="default",
                name="Scoped mission",
                objective="Mission replay",
                status="ACTIVE",
            )
        )
        session.commit()

    execution = service.create_execution(
        {"objective": "Mission replay", "mission_id": str(mission_id)}
    )
    events = get_shared_event_store_service(engine)

    baseline = events.publish_event(
        EventPublishRequest(
            event_type="mission.started",
            category="mission",
            mission_id=mission_id,
        )
    )
    time.sleep(0.01)
    matching = events.publish_event(
        EventPublishRequest(
            event_type="mission.progress",
            category="mission",
            mission_id=mission_id,
            payload={"source": "matching"},
        )
    )
    unrelated_mission = events.publish_event(
        EventPublishRequest(
            event_type="mission.progress",
            category="mission",
            mission_id=other_mission_id,
            payload={"source": "unrelated-mission"},
        )
    )
    other_tenant = events.publish_event(
        EventPublishRequest(
            event_type="mission.progress",
            category="mission",
            tenant_id="other",
            mission_id=mission_id,
            payload={"source": "other-tenant"},
        )
    )

    frames = _replay_event_ids(service, execution, baseline.event_id)
    replayed_ids = {frame["data"]["id"] for frame in frames}
    assert str(matching.event_id) in replayed_ids
    assert str(unrelated_mission.event_id) not in replayed_ids
    assert str(other_tenant.event_id) not in replayed_ids


def test_execution_stream_replay_filters_by_convoy_scope(orchestration_client):
    engine, service, _ = orchestration_client
    convoy_id = uuid.uuid4()
    other_convoy_id = uuid.uuid4()
    with Session(engine) as session:
        session.add(Convoy(id=convoy_id, tenant_id="default", name="Scoped convoy"))
        session.commit()

    execution = service.create_execution(
        {"objective": "Convoy replay", "convoy_id": str(convoy_id)}
    )
    events = get_shared_event_store_service(engine)

    baseline = events.publish_event(
        EventPublishRequest(
            event_type="convoy.started",
            category="convoy",
            convoy_id=convoy_id,
        )
    )
    time.sleep(0.01)
    matching = events.publish_event(
        EventPublishRequest(
            event_type="convoy.progress",
            category="convoy",
            convoy_id=convoy_id,
            payload={"source": "matching"},
        )
    )
    unrelated_convoy = events.publish_event(
        EventPublishRequest(
            event_type="convoy.progress",
            category="convoy",
            convoy_id=other_convoy_id,
            payload={"source": "unrelated-convoy"},
        )
    )
    other_tenant = events.publish_event(
        EventPublishRequest(
            event_type="convoy.progress",
            category="convoy",
            tenant_id="other",
            convoy_id=convoy_id,
            payload={"source": "other-tenant"},
        )
    )

    frames = _replay_event_ids(service, execution, baseline.event_id)
    replayed_ids = {frame["data"]["id"] for frame in frames}
    assert str(matching.event_id) in replayed_ids
    assert str(unrelated_convoy.event_id) not in replayed_ids
    assert str(other_tenant.event_id) not in replayed_ids


def test_execution_stream_live_filters_by_mission_scope(orchestration_client):
    """A same-tenant event for another mission must not be delivered live.

    The replay tests prove the backlog query filters by scope; this proves the
    live path does too. The unrelated event is published *first*, so if the
    subscriber filter let it through it would head the queue and arrive before
    the matching event -- ordering, not a timeout, is the assertion.
    """
    engine, service, _ = orchestration_client
    mission_id = uuid.uuid4()
    other_mission_id = uuid.uuid4()
    with Session(engine) as session:
        session.add(
            Mission(
                id=mission_id,
                tenant_id="default",
                name="Live scoped mission",
                objective="Mission live stream",
                status="ACTIVE",
            )
        )
        session.commit()

    execution = service.create_execution(
        {"objective": "Mission live stream", "mission_id": str(mission_id)}
    )

    async def scenario():
        stream = service.stream_execution(execution.id, heartbeat_interval=30)
        try:
            assert (await anext(stream))["event"] == "snapshot"
            # The heartbeat confirms the queue and its filters are registered.
            assert (await anext(stream))["event"] == "heartbeat"

            events = get_shared_event_store_service(engine)
            unrelated = events.publish_event(
                EventPublishRequest(
                    event_type="mission.progress",
                    category="mission",
                    mission_id=other_mission_id,
                    payload={"source": "unrelated-mission"},
                )
            )
            matching = events.publish_event(
                EventPublishRequest(
                    event_type="mission.progress",
                    category="mission",
                    mission_id=mission_id,
                    payload={"source": "matching"},
                )
            )

            frame = await asyncio.wait_for(anext(stream), timeout=2)
            return unrelated, matching, frame
        finally:
            await stream.aclose()

    unrelated, matching, frame = asyncio.run(scenario())
    assert frame["event"] == "message"
    assert frame["data"]["id"] != str(unrelated.event_id)
    assert frame["data"]["id"] == str(matching.event_id)
    assert frame["data"]["mission_id"] == str(mission_id)
    assert frame["data"]["payload"] == {"source": "matching"}


def test_execution_stream_live_filters_by_convoy_scope(orchestration_client):
    """A same-tenant event for another convoy must not be delivered live."""
    engine, service, _ = orchestration_client
    convoy_id = uuid.uuid4()
    other_convoy_id = uuid.uuid4()
    with Session(engine) as session:
        session.add(Convoy(id=convoy_id, tenant_id="default", name="Live scoped convoy"))
        session.commit()

    execution = service.create_execution(
        {"objective": "Convoy live stream", "convoy_id": str(convoy_id)}
    )

    async def scenario():
        stream = service.stream_execution(execution.id, heartbeat_interval=30)
        try:
            assert (await anext(stream))["event"] == "snapshot"
            assert (await anext(stream))["event"] == "heartbeat"

            events = get_shared_event_store_service(engine)
            unrelated = events.publish_event(
                EventPublishRequest(
                    event_type="convoy.progress",
                    category="convoy",
                    convoy_id=other_convoy_id,
                    payload={"source": "unrelated-convoy"},
                )
            )
            matching = events.publish_event(
                EventPublishRequest(
                    event_type="convoy.progress",
                    category="convoy",
                    convoy_id=convoy_id,
                    payload={"source": "matching"},
                )
            )

            frame = await asyncio.wait_for(anext(stream), timeout=2)
            return unrelated, matching, frame
        finally:
            await stream.aclose()

    unrelated, matching, frame = asyncio.run(scenario())
    assert frame["event"] == "message"
    assert frame["data"]["id"] != str(unrelated.event_id)
    assert frame["data"]["id"] == str(matching.event_id)
    assert frame["data"]["convoy_id"] == str(convoy_id)
    assert frame["data"]["payload"] == {"source": "matching"}


def test_execution_stream_receives_events_published_from_worker_thread(
    orchestration_client,
):
    """A mission publisher on a worker thread must wake the open stream.

    ``publish_event`` is synchronous and runs on worker threads (sync FastAPI
    routes, job workers), while the subscriber's queue belongs to the event
    loop. ``asyncio.Queue`` is not thread-safe, so the handoff must be scheduled
    onto that loop. Latency alone cannot prove it: the loop's own 1.0s poll and
    any test timeout both wake the selector, which then drains callbacks queued
    by a plain cross-thread ``put_nowait`` -- the event arrives, only late. So
    this asserts the handoff went through ``loop.call_soon_threadsafe``.
    """
    engine, service, _ = orchestration_client
    mission_id = uuid.uuid4()
    with Session(engine) as session:
        session.add(
            Mission(
                id=mission_id,
                tenant_id="default",
                name="Threaded publisher mission",
                objective="Threaded publish",
                status="ACTIVE",
            )
        )
        session.commit()

    execution = service.create_execution(
        {"objective": "Threaded publish", "mission_id": str(mission_id)}
    )

    async def scenario():
        stream = service.stream_execution(execution.id, heartbeat_interval=30)
        try:
            assert (await anext(stream))["event"] == "snapshot"
            assert (await anext(stream))["event"] == "heartbeat"

            loop = asyncio.get_running_loop()
            thread_safe_handoffs: list[object] = []
            real_call_soon_threadsafe = loop.call_soon_threadsafe

            def record_call_soon_threadsafe(callback, *args, **kwargs):
                # Only record handoffs that carry a subscriber queue; the loop
                # itself schedules unrelated callbacks (asyncio.to_thread does).
                if any(isinstance(arg, asyncio.Queue) for arg in args):
                    thread_safe_handoffs.append(callback)
                return real_call_soon_threadsafe(callback, *args, **kwargs)

            published: dict[str, object] = {}
            worker_finished = threading.Event()

            def publish_from_worker():
                try:
                    published["response"] = get_shared_event_store_service(
                        engine
                    ).publish_event(
                        EventPublishRequest(
                            event_type="mission.progress",
                            category="mission",
                            mission_id=mission_id,
                            payload={"source": "worker-thread"},
                        )
                    )
                finally:
                    worker_finished.set()

            loop.call_soon_threadsafe = record_call_soon_threadsafe
            try:
                worker = threading.Thread(
                    target=publish_from_worker, name="mission-event-publisher"
                )
                worker.start()
                try:
                    frame = await asyncio.wait_for(anext(stream), timeout=2)
                finally:
                    await asyncio.to_thread(worker_finished.wait, 5)
                    worker.join(timeout=5)
            finally:
                loop.call_soon_threadsafe = real_call_soon_threadsafe
            return published["response"], frame, thread_safe_handoffs
        finally:
            await stream.aclose()

    response, frame, thread_safe_handoffs = asyncio.run(scenario())
    assert frame["event"] == "message"
    assert frame["data"]["id"] == str(response.event_id)
    assert frame["data"]["mission_id"] == str(mission_id)
    assert frame["data"]["payload"] == {"source": "worker-thread"}
    assert thread_safe_handoffs, (
        "worker-thread publish did not hand the event to the loop with "
        "call_soon_threadsafe"
    )
