"""API tests for the hospital management intake routes.

The app here is a bare ``FastAPI`` with only this module's router. That is enough
to prove the route layer, the flag gates, and the HTTP mapping. No platform auth
is involved: auth is added by ``ROUTER_DEFINITIONS`` when the real app mounts the
router, not by the router itself.

Storage is a throwaway SQLite engine with only the entity-registry tables, so the
test proves again that no hospital table is needed.
"""

from __future__ import annotations

from datetime import datetime, timezone
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, create_engine

from app.modules.hospital_management.routes import router
from common_lib.modules.app_builder.usecases.apps.hospital_management.core import flags
from common_lib.modules.app_builder.usecases.apps.hospital_management.intake.service import IntakeService

_FACILITY = str(uuid4())


@pytest.fixture
def entity_engine():
    """SQLite with the registry's three tables only."""
    from common_lib.modules.integration.ports.app_builder.entity_registry_port import (
        get_entity_instance_record,
        get_entity_type_definition_record,
        get_entity_type_version_record,
    )

    classes = (
        get_entity_type_definition_record(),
        get_entity_type_version_record(),
        get_entity_instance_record(),
    )
    # StaticPool keeps one connection, so the TestClient thread sees the tables.
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(bind=engine, tables=[c.__table__ for c in classes])
    return engine


@pytest.fixture
def client():
    app = FastAPI()
    # The router has no prefix of its own; ROUTER_DEFINITIONS adds /hospital.
    app.include_router(router, prefix="/hospital")
    return TestClient(app)


@pytest.fixture
def flags_off(monkeypatch: pytest.MonkeyPatch):
    """Every hospital flag off, and the cached tree dropped."""
    for dotted in flags.FLAGS:
        monkeypatch.delenv(flags._env_name(dotted), raising=False)
    flags.reset_cache()
    yield
    flags.reset_cache()


@pytest.fixture
def flags_on(flags_off, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENABLED", "1")
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__PERSISTENCE", "1")
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENCOUNTERS", "1")
    flags.reset_cache()


@pytest.fixture
def wired(flags_on, entity_engine, monkeypatch: pytest.MonkeyPatch):
    """Point the router at a service bound to the throwaway engine."""
    service = IntakeService(engine=entity_engine)
    service.install_entity_types(engine=entity_engine)
    monkeypatch.setattr(
        "app.modules.hospital_management.routes._intake_service", service
    )
    return service


def _patient(mrn: str = "MRN-8008") -> dict:
    return {
        "mrn": mrn,
        "given_name": "Leila",
        "family_name": "Haddad",
        "date_of_birth": "1983-04-21",
        "country_code": "FR",
    }


def _consent() -> dict:
    return {
        "purpose": "treatment",
        "status": "granted",
        "country_code": "FR",
        "granted_at": datetime.now(timezone.utc).isoformat(),
    }


# ── happy paths ──────────────────────────────────────────────────────


def test_post_patients_creates_a_patient(client, wired) -> None:
    resp = client.post("/hospital/patients", json=_patient())

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["entity_type_id"] == "hm_patient"
    assert body["data"]["mrn"] == "MRN-8008"
    assert body["instance_id"]


def test_post_intake_creates_three_records(client, wired) -> None:
    resp = client.post(
        "/hospital/intake",
        json={
            "patient": _patient("MRN-9009"),
            "consent": _consent(),
            "facility_id": _FACILITY,
        },
    )

    assert resp.status_code == 200, resp.text
    body = resp.json()
    patient_id = body["patient"]["instance_id"]
    assert body["consent"]["data"]["patient_id"] == patient_id
    assert body["encounter"]["data"]["patient_id"] == patient_id
    assert body["encounter"]["data"]["facility_id"] == _FACILITY


def test_post_intake_refuses_expired_consent_with_403(client, wired) -> None:
    resp = client.post(
        "/hospital/intake",
        json={
            "patient": _patient("MRN-9010"),
            "consent": {**_consent(), "expires_at": "2020-01-01T00:00:00+00:00"},
            "facility_id": _FACILITY,
        },
    )
    assert resp.status_code == 403, resp.text
    assert resp.json()["error"] == "hospital_consent_missing"


def test_duplicate_mrn_returns_409(client, wired) -> None:
    client.post("/hospital/patients", json=_patient("MRN-9011"))
    resp = client.post("/hospital/patients", json=_patient("MRN-9011"))
    assert resp.status_code == 409, resp.text


# ── flags off: each gated route returns 503 ──────────────────────────


def test_create_patient_503_when_persistence_off(client, flags_off, monkeypatch) -> None:
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENABLED", "1")
    flags.reset_cache()

    resp = client.post("/hospital/patients", json=_patient())
    assert resp.status_code == 503, resp.text


def test_read_patient_503_when_persistence_off(client, flags_off, monkeypatch) -> None:
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENABLED", "1")
    flags.reset_cache()

    resp = client.get("/hospital/patients/anything")
    assert resp.status_code == 503, resp.text


def test_intake_503_when_encounters_off(client, flags_off, monkeypatch) -> None:
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENABLED", "1")
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__PERSISTENCE", "1")
    flags.reset_cache()

    resp = client.post(
        "/hospital/intake",
        json={
            "patient": _patient(),
            "consent": _consent(),
            "facility_id": _FACILITY,
        },
    )
    assert resp.status_code == 503, resp.text


def test_intake_503_when_master_flag_off(client, flags_off) -> None:
    resp = client.post(
        "/hospital/intake",
        json={
            "patient": _patient(),
            "consent": _consent(),
            "facility_id": _FACILITY,
        },
    )
    assert resp.status_code == 503, resp.text


def test_meta_routes_stay_open_when_flags_are_off(client, flags_off) -> None:
    """An operator must be able to ask 'is it on?' while it is off."""
    assert client.get("/hospital/health").status_code == 200
    assert client.get("/hospital/flags").status_code == 200
