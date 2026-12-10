"""Route coverage for Agent Factory memory access (NAOE §9.5)."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient

from common_lib.modules.agent_factory.exceptions import (
    InvalidArgumentError,
    PermissionDeniedError,
    ValidationError as AgentFactoryValidationError,
)
from common_lib.modules.agent_factory.memory.models import (
    MemoryReadResult,
    MemoryWriteResult,
)

import app.modules.agent_factory.memory.routes as memory_routes


class FakeMemoryService:
    def __init__(self) -> None:
        self.write_requests = []
        self.read_requests = []

    def write_memory(self, request):
        self.write_requests.append(request)
        return MemoryWriteResult(
            memory_id="memory-123",
            status="stored",
            agent_id=request.agent_id,
            execution_id=request.execution_id,
            user_id=request.user_id,
            permission_scope="USER",
            permission_grant_id="grant-1",
        )

    def read_memory(self, request):
        self.read_requests.append(request)
        return MemoryReadResult(
            memories=[{"id": "memory-123", "content": "release notes"}],
            agent_id=request.agent_id,
            execution_id=request.execution_id,
            user_id=request.user_id,
            permission_scope="USER",
            permission_grant_id="grant-1",
        )


class FailingMemoryService(FakeMemoryService):
    def __init__(self, error: Exception) -> None:
        super().__init__()
        self.error = error

    def read_memory(self, request):
        raise self.error


def _client(monkeypatch, service: FakeMemoryService) -> TestClient:
    monkeypatch.setattr(memory_routes, "_get_service", lambda: service)
    app = FastAPI()
    app.include_router(memory_routes.router, prefix="/agent-factory/memory")
    return TestClient(app)


def _context() -> dict:
    return {
        "agent_id": "agent-1",
        "execution_id": "exec-1",
        "user_id": "user-1",
        "project_id": "project-1",
        "task_id": "task-1",
        "tenant_id": "tenant-a",
    }


def test_write_memory_route_returns_attributed_result(monkeypatch):
    service = FakeMemoryService()
    client = _client(monkeypatch, service)

    response = client.post(
        "/agent-factory/memory/write",
        json={**_context(), "content": "release notes draft"},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["memory_id"] == "memory-123"
    assert body["user_id"] == "user-1"
    assert body["permission_scope"] == "USER"
    assert service.write_requests[0].content == "release notes draft"


def test_read_memory_route_returns_scoped_results(monkeypatch):
    service = FakeMemoryService()
    client = _client(monkeypatch, service)

    response = client.post(
        "/agent-factory/memory/read",
        json={**_context(), "query": "release notes", "limit": 5},
    )

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["memories"] == [{"id": "memory-123", "content": "release notes"}]
    assert body["permission_scope"] == "USER"
    assert service.read_requests[0].query == "release notes"
    assert service.read_requests[0].limit == 5


def test_read_memory_permission_denial_returns_403(monkeypatch):
    service = FailingMemoryService(
        PermissionDeniedError(
            "Agent agent-1 is not permitted to access memory",
            required_permission="memory.read",
        )
    )
    client = _client(monkeypatch, service)

    response = client.post(
        "/agent-factory/memory/read",
        json={**_context(), "query": "release notes"},
    )

    assert response.status_code == 403, response.text
    assert "not permitted" in response.json()["detail"]


def test_read_memory_invalid_argument_returns_400(monkeypatch):
    service = FailingMemoryService(
        InvalidArgumentError("memory query is required", field="query")
    )
    client = _client(monkeypatch, service)

    response = client.post(
        "/agent-factory/memory/read",
        json={**_context(), "query": "release notes"},
    )

    assert response.status_code == 400, response.text
    assert response.json()["detail"] == "memory query is required"


def test_read_memory_validation_error_returns_422(monkeypatch):
    service = FailingMemoryService(
        AgentFactoryValidationError(
            "memory scope is invalid",
            validation_errors=[{"field": "tenant_id", "message": "unknown tenant"}],
        )
    )
    client = _client(monkeypatch, service)

    response = client.post(
        "/agent-factory/memory/read",
        json={**_context(), "query": "release notes"},
    )

    assert response.status_code == 422, response.text
    assert response.json()["detail"] == "memory scope is invalid"
