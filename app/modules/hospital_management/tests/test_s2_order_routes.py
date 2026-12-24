"""API tests for the hospital management order routes.

The app is a bare ``FastAPI`` with only this module's router, so the tests prove
the route layer, the orders gate, and the HTTP mapping. Storage is a throwaway
SQLite engine with only the entity-registry tables.

The gate must judge against a rule set; the product default blocks everything
until a clinician signs one, so these tests inject the same test-only synthetic
fixture the module tests use.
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
from common_lib.modules.app_builder.usecases.apps.hospital_management.ordering.service import OrderingService
from common_lib.modules.app_builder.usecases.apps.hospital_management.tests.fixtures import synthetic_rule_set

_FACILITY = str(uuid4())
_ROUTES = "app.modules.hospital_management.routes"


@pytest.fixture
def entity_engine():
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
    app.include_router(router, prefix="/hospital")
    return TestClient(app)


@pytest.fixture
def flags_off(monkeypatch: pytest.MonkeyPatch):
    for dotted in flags.FLAGS:
        monkeypatch.delenv(flags._env_name(dotted), raising=False)
    flags.reset_cache()
    yield
    flags.reset_cache()


@pytest.fixture
def flags_on(flags_off, monkeypatch: pytest.MonkeyPatch):
    for dotted in (
        "HOSPITAL_MANAGEMENT__ENABLED",
        "HOSPITAL_MANAGEMENT__PERSISTENCE",
        "HOSPITAL_MANAGEMENT__ENCOUNTERS",
        "HOSPITAL_MANAGEMENT__ORDERS",
    ):
        monkeypatch.setenv(dotted, "1")
    flags.reset_cache()


@pytest.fixture
def wired(flags_on, entity_engine, monkeypatch: pytest.MonkeyPatch) -> dict:
    """One patient with an encounter, and both services bound to the test engine."""
    intake = IntakeService(engine=entity_engine)
    intake.install_entity_types(engine=entity_engine)
    created = intake.intake(
        {
            "patient": {
                "mrn": "MRN-8100",
                "given_name": "Yara",
                "family_name": "Mansour",
                "date_of_birth": "1979-01-19",
                "country_code": "FR",
            },
            "consent": {
                "purpose": "treatment",
                "status": "granted",
                "country_code": "FR",
                "granted_at": datetime.now(timezone.utc).isoformat(),
            },
            "facility_id": _FACILITY,
        },
        engine=entity_engine,
    )
    orders = OrderingService(
        engine=entity_engine, rule_set=synthetic_rule_set.SYNTHETIC_RULE_SET
    )
    monkeypatch.setattr(f"{_ROUTES}._intake_service", intake)
    monkeypatch.setattr(f"{_ROUTES}._ordering_service", orders)
    return {
        "patient_id": created["patient"]["instance_id"],
        "encounter_id": created["encounter"]["instance_id"],
        "engine": entity_engine,
        "intake": intake,
    }


def _order(wired: dict, **overrides) -> dict:
    base = {
        "patient_id": wired["patient_id"],
        "encounter_id": wired["encounter_id"],
        "drug_code": "paracetamol",
        "dose_amount": 500,
        "dose_unit": "mg",
        "route": "oral",
        "frequency": "four_times_daily",
    }
    base.update(overrides)
    return base


def test_post_order_allows_a_safe_order(client, wired) -> None:
    resp = client.post("/hospital/orders", json=_order(wired))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["order"]["data"]["status"] == "active"
    assert body["decision"]["action"] == "allow"
    assert body["decision"]["rules_checked"] == 4
    assert body["decision"]["rule_set_version"] == synthetic_rule_set.RULE_SET_VERSION

    order_id = body["order"]["instance_id"]
    read = client.get(f"/hospital/orders/{order_id}")
    assert read.status_code == 200, read.text
    assert read.json()["data"]["drug_code"] == "paracetamol"


def test_default_service_blocks_without_an_approved_rule_set(
    client, wired, monkeypatch
) -> None:
    """No injected rules means the production default: every order blocks."""
    monkeypatch.setattr(
        f"{_ROUTES}._ordering_service", OrderingService(engine=wired["engine"])
    )

    resp = client.post("/hospital/orders", json=_order(wired))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["order"]["data"]["status"] == "blocked"
    assert body["decision"]["action"] == "block"
    assert body["decision"]["rule_set_version"] == "none"
    codes = [finding["code"] for finding in body["decision"]["findings"]]
    assert "no_approved_rule_set" in codes


def test_post_order_blocks_and_stores_a_dose_over_the_ceiling(client, wired) -> None:
    """Still 200: the order was stored, as blocked, with the reason."""
    resp = client.post("/hospital/orders", json=_order(wired, dose_amount=5000))

    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["order"]["data"]["status"] == "blocked"
    assert body["decision"]["action"] == "block"
    assert body["decision"]["allowed"] is False
    codes = [finding["code"] for finding in body["decision"]["findings"]]
    assert "dose_above_hard_max" in codes


def test_post_order_503_when_orders_flag_off(client, flags_off, monkeypatch) -> None:
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENABLED", "1")
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__PERSISTENCE", "1")
    flags.reset_cache()

    resp = client.post(
        "/hospital/orders", json=_order({"patient_id": "p", "encounter_id": "e"})
    )
    assert resp.status_code == 503, resp.text
    assert "hospital_management.orders" in resp.json()["message"]


def test_read_order_503_when_orders_flag_off(client, flags_off, monkeypatch) -> None:
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENABLED", "1")
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__PERSISTENCE", "1")
    flags.reset_cache()

    resp = client.get("/hospital/orders/anything")
    assert resp.status_code == 503, resp.text
    assert "hospital_management.orders" in resp.json()["message"]


def test_list_orders_filters_by_patient_and_reports_count(client, wired) -> None:
    for drug in ("paracetamol", "ibuprofen"):
        created = client.post("/hospital/orders", json=_order(wired, drug_code=drug))
        assert created.status_code == 200, created.text

    other = wired["intake"].intake(
        {
            "patient": {
                "mrn": "MRN-8101",
                "given_name": "Noah",
                "family_name": "Bauer",
                "date_of_birth": "1988-06-02",
                "country_code": "DE",
            },
            "consent": {
                "purpose": "treatment",
                "status": "granted",
                "country_code": "DE",
                "granted_at": datetime.now(timezone.utc).isoformat(),
            },
            "facility_id": _FACILITY,
        },
        engine=wired["engine"],
    )
    other_order = client.post(
        "/hospital/orders",
        json=_order(
            wired,
            patient_id=other["patient"]["instance_id"],
            encounter_id=other["encounter"]["instance_id"],
        ),
    )
    assert other_order.status_code == 200, other_order.text

    everyone = client.get("/hospital/orders")
    assert everyone.status_code == 200, everyone.text
    assert everyone.json()["count"] == 3
    assert len(everyone.json()["orders"]) == 3

    one_patient = client.get(
        "/hospital/orders", params={"patient_id": wired["patient_id"]}
    )
    assert one_patient.status_code == 200, one_patient.text
    assert one_patient.json()["count"] == 2
    assert {
        record["data"]["patient_id"] for record in one_patient.json()["orders"]
    } == {wired["patient_id"]}

    # The rule set that judged each order travels with the stored record.
    versions = {
        record["data"]["rule_set_version"] for record in one_patient.json()["orders"]
    }
    assert versions == {synthetic_rule_set.RULE_SET_VERSION}


def test_list_orders_503_when_orders_flag_off(client, flags_off, monkeypatch) -> None:
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENABLED", "1")
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__PERSISTENCE", "1")
    flags.reset_cache()

    resp = client.get("/hospital/orders")
    assert resp.status_code == 503, resp.text
    assert "hospital_management.orders" in resp.json()["message"]


def test_order_routes_503_when_master_flag_off(client, flags_off) -> None:
    for call in (
        lambda: client.post(
            "/hospital/orders", json=_order({"patient_id": "p", "encounter_id": "e"})
        ),
        lambda: client.get("/hospital/orders"),
        lambda: client.get("/hospital/orders/anything"),
    ):
        resp = call()
        assert resp.status_code == 503, resp.text
        assert "hospital_management.enabled" in resp.json()["message"]


def test_order_routes_503_when_persistence_off(client, flags_off, monkeypatch) -> None:
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENABLED", "1")
    flags.reset_cache()

    resp = client.get("/hospital/orders")
    assert resp.status_code == 503, resp.text
    assert "hospital_management.persistence" in resp.json()["message"]


def test_unknown_order_is_404(client, wired) -> None:
    resp = client.get("/hospital/orders/no-such-order")

    assert resp.status_code == 404, resp.text
    assert resp.json()["error"] == "hospital_unknown_order"


def test_bad_frequency_is_400(client, wired) -> None:
    resp = client.post("/hospital/orders", json=_order(wired, frequency="hourly"))

    assert resp.status_code == 400, resp.text
    assert resp.json()["error"] == "hospital_invalid_request"


def test_unknown_patient_is_404(client, wired) -> None:
    resp = client.post("/hospital/orders", json=_order(wired, patient_id="nobody"))

    assert resp.status_code == 404, resp.text
    assert resp.json()["error"] == "hospital_unknown_patient"


def test_missing_patient_404_is_a_clean_error_envelope(wired) -> None:
    """A 404 keeps the domain envelope even with the platform's flattening handler."""
    from fastapi.responses import JSONResponse
    from starlette.exceptions import HTTPException as StarletteHTTPException

    app = FastAPI()
    app.include_router(router, prefix="/hospital")

    @app.exception_handler(StarletteHTTPException)
    async def flatten(request, exc):  # noqa: ANN001, ARG001
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": f"HTTP_{exc.status_code}",
                "message": str(exc.detail),
                "module": "Api",
                "detail": None,
            },
        )

    resp = TestClient(app).get("/hospital/patients/nobody")

    assert resp.status_code == 404, resp.text
    body = resp.json()
    assert set(body) == {"error", "message", "status_hint", "details"}
    assert body["error"] == "hospital_unknown_patient"
    assert body["status_hint"] == 404
    assert isinstance(body["message"], str)
    assert not body["message"].startswith("{")
    assert "hospital_unknown_patient" not in body["message"]
    assert body["details"] == {"patient_id": "nobody"}


def test_flag_off_503_is_a_clean_error_envelope(flags_off) -> None:
    """A flag gate keeps the same envelope shape as a domain 404."""
    from fastapi.responses import JSONResponse
    from starlette.exceptions import HTTPException as StarletteHTTPException

    app = FastAPI()
    app.include_router(router, prefix="/hospital")

    @app.exception_handler(StarletteHTTPException)
    async def flatten(request, exc):  # noqa: ANN001, ARG001
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": f"HTTP_{exc.status_code}",
                "message": str(exc.detail),
                "module": "Api",
                "detail": None,
            },
        )

    resp = TestClient(app).get("/hospital/orders")

    assert resp.status_code == 503, resp.text
    body = resp.json()
    assert set(body) == {"error", "message", "status_hint", "details"}
    assert body["error"] == "hospital_feature_disabled"
    assert body["status_hint"] == 503
    assert body["details"] == {"capability": "hospital_management.enabled"}
    assert "hospital_management.enabled" in body["message"]


def test_list_limit_out_of_range_is_400(client, wired) -> None:
    resp = client.get("/hospital/orders", params={"limit": 0})

    assert resp.status_code == 400, resp.text
    assert resp.json()["error"] == "hospital_invalid_request"
