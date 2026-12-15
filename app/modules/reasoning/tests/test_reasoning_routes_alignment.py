"""LH regression (LIVE rerun-2 check 2): route/service signature alignment.

The Backend routes passed kwargs the common_lib services did not accept —
``list_templates(include_inactive)``, ``list_runs(template_id)`` and
``create_plan(context=, template_id=)`` all died with TypeError -> HTTP 500
on the primary ChatStudio surface ("Reasoning plan failed (500)" banners).
Also pinned: the three asyncio-driving handlers are sync (threadpool), and
a successful builder run (whose dict always carries ``error: ""``) is not
mistaken for a failure.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

import common_lib.modules.reasoning.models  # noqa: F401  (register tables)
from common_lib.modules.reasoning.builder import ReasoningBuilderService
from common_lib.modules.reasoning.service import ReasoningPlannerService


@pytest.fixture()
def client(monkeypatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(
        engine,
        tables=[
            SQLModel.metadata.tables["reasoning_templates"],
            SQLModel.metadata.tables["reasoning_runs"],
            SQLModel.metadata.tables["reasoning_plans"],
        ],
    )
    session = Session(engine)

    import app.modules.reasoning.routes as routes

    monkeypatch.setattr(
        routes, "_service", lambda: ReasoningPlannerService(session=session)
    )
    monkeypatch.setattr(
        routes, "_builder_service", lambda: ReasoningBuilderService(session=session)
    )
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1/reasoning")
    return TestClient(app, raise_server_exceptions=False)


def test_list_templates_with_include_inactive(client):
    resp = client.get("/api/v1/reasoning/templates?include_inactive=true")
    assert resp.status_code == 200, resp.text
    assert isinstance(resp.json(), list)


def test_list_runs_with_template_id(client):
    resp = client.get("/api/v1/reasoning/builder/runs?template_id=rt_anything")
    assert resp.status_code == 200, resp.text
    assert resp.json() == []


def test_create_plan_with_context_and_template_id(client):
    tmpl = client.post(
        "/api/v1/reasoning/templates",
        json={"name": "LH Probe", "instructions": "Be precise.", "topics": ["t1"]},
    )
    assert tmpl.status_code == 200, tmpl.text
    template_id = tmpl.json()["id"]
    resp = client.post(
        "/api/v1/reasoning/plan",
        json={
            "request_text": "LH probe plan",
            "session_id": "lh-probe",
            "use_llm": False,
            "template_id": template_id,
            "context": {"source": "lh-test"},
        },
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["template_id"] == template_id


def test_builder_run_success_is_not_error(client):
    tmpl = client.post(
        "/api/v1/reasoning/templates",
        json={"name": "LH Run Probe", "instructions": "x", "topics": ["t1"]},
    )
    assert tmpl.status_code == 200, tmpl.text
    resp = client.post(
        "/api/v1/reasoning/builder/run",
        json={
            "request_text": "LH probe request",
            "template_id": tmpl.json()["id"],
            "use_llm": False,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["id"].startswith("rr_")
    assert body["error"] == ""


def test_explain_step_ok(client):
    resp = client.post(
        "/api/v1/reasoning/explain",
        json={"step": {"title": "LH step"}, "request_text": "probe", "use_llm": False},
    )
    assert resp.status_code == 200, resp.text
    assert "explanation" in resp.json()
