"""Service + route tests for the five formerly orphaned LCA extension routes.

``POST /life-cycle-assessment/cost|social|epd|import|export`` handlers called
``_lca_service.aggregate_costs / aggregate_social / build_epd_report /
import_dataset / export_dataset``, none of which existed on ``LCAService`` —
every call raised ``AttributeError`` and surfaced as a 500 via ``http_error``.
The methods now live in common_lib ``service.py`` (moved verbatim from the
``lca.*`` ``@node`` wrappers in ``extension_nodes.py``, which now delegate
to them — the ``suggest_mappings`` pattern), so these tests pin:

* service-level behaviour on a seeded tmp engine (real computations, typed
  errors, wrapper↔service parity),
* the HTTP 200 shapes, each route's own flag/persistence guard (503), and
  typed-error translation (400, never the old AttributeError 500).

Pattern mirrors ``test_suggest_mappings_route.py``: bare router on a
minimal FastAPI app, tmp StaticPool engine + production demo seed, DB
ports monkeypatched at the tmp engine (the route's sessionless
``LCAService`` singleton resolves sessions through the DB port). Tmp
engines only; no dev-DB writes.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine

from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core import (
    models as M,
)
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.errors import (
    LCAInvalidRequest,
)
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.service import (
    LCAService,
)
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.schema import (
    ensure_seed_data,
)

_LCA_ENV = {
    "LIFE_CYCLE_ASSESSMENT__ENABLED": "1",
    "LIFE_CYCLE_ASSESSMENT__PERSISTENCE": "1",
    "LIFE_CYCLE_ASSESSMENT__LCC": "1",
    "LIFE_CYCLE_ASSESSMENT__SLCA": "1",
    "LIFE_CYCLE_ASSESSMENT__IMPORT": "1",
    "LIFE_CYCLE_ASSESSMENT__EXPORT": "1",
}

_COST = "/life-cycle-assessment/cost"
_SOCIAL = "/life-cycle-assessment/social"
_EPD = "/life-cycle-assessment/epd"
_IMPORT = "/life-cycle-assessment/import"
_EXPORT = "/life-cycle-assessment/export"

_COST_ROWS = [
    {
        "id": "c-capex",
        "amount": 100.0,
        "cost_type": "operating_cost",
        "currency_id": "EUR",
        "process_id": "p1",
    },
    {
        "id": "c-rev",
        "amount": -20.0,
        "cost_type": "operating_cost",
        "currency_id": "EUR",
        "process_id": "p1",
    },
]

_SOCIAL_ROWS = [
    {
        "id": "s-hours",
        "name": "Working hours",
        "social_aspect": "worker",
        "value": 10.0,
        "indicator_unit": "hours",
        "process_id": "p1",
    },
    {
        "id": "s-risk",
        "name": "Forced labour risk",
        "social_aspect": "worker",
        "qualitative_result": "high",
    },
]


def _make_engine() -> Any:
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(bind=engine, tables=list(M.lca_table_objects()))
    return engine


@pytest.fixture()
def lca_tmp_engine(monkeypatch: pytest.MonkeyPatch):
    """Tmp engine + production demo seed; DB ports pointed at it."""
    for key, value in _LCA_ENV.items():
        monkeypatch.setenv(key, value)

    engine = _make_engine()
    seed_counts = ensure_seed_data(engine)
    assert seed_counts["demo_product_systems"] >= 1, seed_counts

    import common_lib.modules.integration.adapters.database_adapter as adapter
    import common_lib.modules.integration.ports.data_storage.data_storage_port as dsp

    class _FakePort:
        def get_engine(self) -> Any:
            return engine

    monkeypatch.setattr(adapter, "get_db_port", lambda: _FakePort())
    monkeypatch.setattr(dsp, "get_data_storage_engine", lambda: engine)
    return engine


@pytest.fixture()
def lca_service(lca_tmp_engine) -> LCAService:
    """Seeded tmp-engine service (mirrors test_service_suggest_mappings)."""
    return LCAService(session=Session(lca_tmp_engine))


@pytest.fixture()
def client(lca_tmp_engine):
    from app.modules.life_cycle_assessment.routes import router as lca_router

    app = FastAPI()
    app.include_router(lca_router, prefix="/life-cycle-assessment")
    return TestClient(app, raise_server_exceptions=False)


# ══════════════════════════════════════════════════════════════
# Service level — real computations on tmp rows
# ══════════════════════════════════════════════════════════════


class TestAggregateCostsService:
    def test_aggregates_costs_and_revenues(self, lca_service):
        result = lca_service.aggregate_costs(_COST_ROWS)
        assert result["total"] == pytest.approx(80.0)
        assert result["net_cost"] == pytest.approx(80.0)
        assert result["gross_cost"] == pytest.approx(100.0)
        assert result["gross_revenue"] == pytest.approx(20.0)
        assert result["currency_id"] == "EUR"
        assert result["by_type"] == {"operating_cost": pytest.approx(80.0)}
        assert result["by_process"] == {"p1": pytest.approx(80.0)}
        assert result["warnings"] == []

    def test_process_scaling_and_discounting(self, lca_service):
        # Process scaling scales the per-process attribution (by_process /
        # process_contributions); the headline total is the plain discounted
        # signed sum (costs.aggregate_costs semantics).
        scaled = lca_service.aggregate_costs(_COST_ROWS, process_scaling={"p1": 2.0})
        assert scaled["total"] == pytest.approx(80.0)
        assert scaled["by_process"] == {"p1": pytest.approx(160.0)}

        discounted = lca_service.aggregate_costs(
            [{"amount": 121.0, "currency_id": "EUR", "process_id": "p1"}],
            discount_rate=0.1,
            discount_years=2.0,
        )
        assert discounted["total"] == pytest.approx(100.0)
        assert discounted["discounted"] is True

    def test_mixed_currency_is_typed_not_500(self, lca_service):
        with pytest.raises(LCAInvalidRequest) as excinfo:
            lca_service.aggregate_costs(
                [
                    {"amount": 1.0, "currency_id": "EUR", "process_id": "p1"},
                    {"amount": 1.0, "currency_id": "USD", "process_id": "p1"},
                ]
            )
        assert excinfo.value.code == "lca_invalid_request"

    def test_no_flag_gate_in_service(self, lca_service, monkeypatch):
        """The wrapper never gated on LCC; the pure engine still computes
        with the flag off (the route gates before calling)."""
        monkeypatch.setenv("LIFE_CYCLE_ASSESSMENT__LCC", "0")
        assert lca_service.aggregate_costs(_COST_ROWS)["total"] == pytest.approx(80.0)

    def test_wrapper_parity(self, lca_service):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.extension_nodes import (
            aggregate_costs as node_aggregate_costs,
        )

        assert node_aggregate_costs(_COST_ROWS) == lca_service.aggregate_costs(
            _COST_ROWS
        )


class TestAggregateSocialService:
    def test_quantitative_scaled_and_qualitative_tallied(self, lca_service):
        result = lca_service.aggregate_social(_SOCIAL_ROWS, process_scaling={"p1": 2.0})
        # Quantitative row scaled 10→20; qualitative "high" tallied, never summed.
        assert result["total"] == pytest.approx(20.0)
        assert result["quantitative"] == {"worker": pytest.approx(20.0)}
        assert result["qualitative_tally"] == {"worker": {"high": 1}}
        assert result["quantitative_count"] == 1
        assert result["qualitative_count"] == 1
        assert result["quantitative_coverage"] == pytest.approx(0.5)

    def test_non_numeric_value_is_typed(self, lca_service):
        with pytest.raises(LCAInvalidRequest):
            lca_service.aggregate_social([{"id": "s1", "name": "x", "value": "high"}])

    def test_wrapper_parity(self, lca_service):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.extension_nodes import (
            aggregate_social as node_aggregate_social,
        )

        assert node_aggregate_social(_SOCIAL_ROWS) == lca_service.aggregate_social(
            _SOCIAL_ROWS
        )


class TestBuildEpdReportService:
    def test_list_shaped_module_map(self, lca_service):
        """The route-annotated shape ``dict[str, list[str]]``."""
        result = lca_service.build_epd_report(
            {"climate_change": 10.0, "waste": 3.0},
            {"A1-A3": ["climate_change"], "C": ["waste"]},
            None,
            None,
        )
        assert result["modules"] == {
            "A1-A3": {"climate_change": pytest.approx(10.0)},
            "C": {"waste": pytest.approx(3.0)},
        }
        assert result["total"] == pytest.approx(13.0)
        assert result["unmatched"] == []

    def test_spec_shaped_module_map_gives_identical_result(self, lca_service):
        """The epd.py spec shape (wave-2 workflow) passes through unchanged."""
        by_list = lca_service.build_epd_report(
            {"climate_change": 10.0}, {"A1-A3": ["climate_change"]}, None, None
        )
        by_spec = lca_service.build_epd_report(
            {"climate_change": 10.0},
            {"A1-A3": {"flow_categories": ["climate_change"]}},
            None,
            None,
        )
        assert by_list == by_spec

    def test_default_module_map(self, lca_service):
        result = lca_service.build_epd_report({"climate_change": 10.0, "waste": 3.0})
        assert result["modules"]["A1-A3"] == {"climate_change": pytest.approx(10.0)}
        assert result["modules"]["C"] == {"waste": pytest.approx(3.0)}
        assert result["total"] == pytest.approx(13.0)

    def test_verification_metadata_when_epd_supplied(self, lca_service):
        result = lca_service.build_epd_report(
            {"climate_change": 1.0},
            {"A1-A3": ["climate_change"]},
            None,
            {"pcr_reference": "PCR-1", "verification_body": "Verifier"},
        )
        assert result["verification"]["pcr_reference"] == "PCR-1"
        assert result["verification"]["verification_body"] == "Verifier"

    def test_malformed_module_map_entry_is_typed(self, lca_service):
        with pytest.raises(LCAInvalidRequest) as excinfo:
            lca_service.build_epd_report(
                {"climate_change": 1.0}, {"A1-A3": 42}, None, None
            )
        assert excinfo.value.code == "lca_invalid_request"

    def test_non_numeric_result_value_is_typed(self, lca_service):
        with pytest.raises(LCAInvalidRequest):
            lca_service.build_epd_report({"climate_change": "ten"})

    def test_wrapper_parity(self, lca_service):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.extension_nodes import (
            build_epd_report as node_build_epd_report,
        )

        args = ({"climate_change": 10.0}, {"A1-A3": ["climate_change"]}, None, None)
        assert node_build_epd_report(*args) == lca_service.build_epd_report(*args)


class TestImportDatasetService:
    def test_tiny_csv_section_mapping(self, lca_service):
        """CSV adapter contract: {section: csv_text} (the wrapper/workflow shape)."""
        result = lca_service.import_dataset(
            "csv",
            {
                "flows": "name,flow_type,cas_number\n"
                "CO2,elementary,124-38-9\n"
                "Methane,elementary,74-82-8\n"
            },
            True,
        )
        assert result["format"] == "csv"
        assert result["ok"] is True
        assert result["dry_run"] is True
        assert result["counts"]["flows"] == 2
        assert result["findings"] == []

    def test_nexus_json_text(self, lca_service):
        result = lca_service.import_dataset(
            "nexus_json",
            '{"format": "nexus_json", "version": "1.0", '
            '"flows": [{"id": "f1", "name": "CO2"}]}',
        )
        assert result["ok"] is True
        assert result["counts"]["flows"] == 1

    def test_unknown_column_finding_is_json_safe_dict(self, lca_service):
        result = lca_service.import_dataset(
            "csv", {"flows": "name,flow_type,vendor\nCO2,elementary,x\n"}
        )
        assert result["ok"] is False
        assert result["findings"][0]["code"] == "csv_unknown_column"
        assert isinstance(result["findings"][0], dict)

    def test_unknown_format_is_typed(self, lca_service):
        with pytest.raises(LCAInvalidRequest) as excinfo:
            lca_service.import_dataset("ilcd", "x")
        assert excinfo.value.code == "lca_invalid_request"

    def test_wrapper_parity(self, lca_service):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.extension_nodes import (
            import_dataset as node_import_dataset,
        )

        payload = {"flows": "name,flow_type\nCO2,elementary\n"}
        assert node_import_dataset("csv", payload, True) == lca_service.import_dataset(
            "csv", payload, True
        )


class TestExportDatasetService:
    def test_nexus_export_artefact_shape(self, lca_service):
        result = lca_service.export_dataset(
            "nexus_json", {"flows": [{"id": "f1", "name": "CO2"}]}
        )
        assert result["format"] == "nexus_json"
        assert result["counts"] == {"flows": 1}
        assert isinstance(result["payload"], str)
        assert "f1" in result["payload"]

    def test_csv_export_artefact_shape(self, lca_service):
        result = lca_service.export_dataset(
            "csv",
            {"flows": [{"id": "f1", "name": "CO2", "flow_type": "elementary"}]},
        )
        assert result["format"] == "csv"
        assert result["counts"] == {"flows": 1}
        assert "CO2" in result["payload"]

    def test_empty_document_default(self, lca_service):
        result = lca_service.export_dataset("nexus_json")
        assert result["format"] == "nexus_json"
        assert result["counts"] == {}
        assert isinstance(result["payload"], str)

    def test_unknown_format_is_typed(self, lca_service):
        with pytest.raises(LCAInvalidRequest):
            lca_service.export_dataset("ilcd", {})

    def test_wrapper_parity(self, lca_service):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.extension_nodes import (
            export_dataset as node_export_dataset,
        )

        document = {"flows": [{"id": "f1"}]}
        assert node_export_dataset(
            "nexus_json", document
        ) == lca_service.export_dataset("nexus_json", document)


# ══════════════════════════════════════════════════════════════
# Routes — 200 shapes, guards (503), typed errors (400 not 500)
# ══════════════════════════════════════════════════════════════


def test_cost_route_200_shape(client):
    resp = client.post(_COST, json={"costs": _COST_ROWS[:1]})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == pytest.approx(100.0)
    assert body["currency_id"] == "EUR"
    assert body["by_type"] == {"operating_cost": pytest.approx(100.0)}


def test_cost_route_mixed_currency_typed_400(client):
    resp = client.post(
        _COST,
        json={
            "costs": [
                {"amount": 1.0, "currency_id": "EUR", "process_id": "p1"},
                {"amount": 1.0, "currency_id": "USD", "process_id": "p1"},
            ]
        },
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"]["code"] == "lca_invalid_request"


def test_cost_route_lcc_off_is_guarded(client, monkeypatch):
    monkeypatch.setenv("LIFE_CYCLE_ASSESSMENT__LCC", "0")
    resp = client.post(_COST, json={"costs": _COST_ROWS[:1]})
    assert resp.status_code == 503, resp.text
    assert "life_cycle_assessment.lcc" in resp.json()["detail"]


def test_social_route_200_shape(client):
    resp = client.post(
        _SOCIAL,
        json={"indicators": _SOCIAL_ROWS, "process_scaling": {"p1": 2.0}},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["total"] == pytest.approx(20.0)
    assert body["quantitative"] == {"worker": pytest.approx(20.0)}
    assert body["qualitative_tally"] == {"worker": {"high": 1}}


def test_social_route_non_numeric_typed_400(client):
    resp = client.post(
        _SOCIAL, json={"indicators": [{"id": "s1", "name": "x", "value": "high"}]}
    )
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"]["code"] == "lca_invalid_request"


def test_social_route_slca_off_is_guarded(client, monkeypatch):
    monkeypatch.setenv("LIFE_CYCLE_ASSESSMENT__SLCA", "0")
    resp = client.post(_SOCIAL, json={"indicators": _SOCIAL_ROWS})
    assert resp.status_code == 503, resp.text
    assert "life_cycle_assessment.slca" in resp.json()["detail"]


def test_epd_route_200_with_list_module_map(client):
    resp = client.post(
        _EPD,
        json={
            "result": {"climate_change": 10.0},
            "module_map": {"A1-A3": ["climate_change"]},
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["modules"] == {"A1-A3": {"climate_change": pytest.approx(10.0)}}
    assert body["total"] == pytest.approx(10.0)


def test_epd_route_200_with_default_module_map(client):
    resp = client.post(_EPD, json={"result": {"climate_change": 10.0, "waste": 3.0}})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["modules"]["A1-A3"] == {"climate_change": pytest.approx(10.0)}
    assert body["modules"]["C"] == {"waste": pytest.approx(3.0)}


def test_epd_route_non_numeric_typed_400(client):
    resp = client.post(_EPD, json={"result": {"climate_change": "ten"}})
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"]["code"] == "lca_invalid_request"


def test_epd_route_persistence_off_is_guarded(client, monkeypatch):
    monkeypatch.setenv("LIFE_CYCLE_ASSESSMENT__PERSISTENCE", "0")
    resp = client.post(_EPD, json={"result": {"climate_change": 1.0}})
    assert resp.status_code == 503, resp.text
    assert "life_cycle_assessment.persistence" in resp.json()["detail"]


def test_import_route_200_nexus_json(client):
    resp = client.post(
        _IMPORT,
        params={
            "format": "nexus_json",
            "payload": '{"format": "nexus_json", "version": "1.0", '
            '"flows": [{"id": "f1"}]}',
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["format"] == "nexus_json"
    assert body["ok"] is True
    assert body["counts"]["flows"] == 1


def test_import_route_unknown_format_typed_400(client):
    resp = client.post(_IMPORT, params={"format": "ilcd", "payload": "x"})
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"]["code"] == "lca_invalid_request"


def test_import_route_import_off_is_guarded(client, monkeypatch):
    monkeypatch.setenv("LIFE_CYCLE_ASSESSMENT__IMPORT", "0")
    resp = client.post(_IMPORT, params={"format": "nexus_json", "payload": "{}"})
    assert resp.status_code == 503, resp.text
    assert "life_cycle_assessment.import" in resp.json()["detail"]


def test_export_route_200_shape(client):
    resp = client.post(
        _EXPORT,
        params={"format": "nexus_json"},
        json={"flows": [{"id": "f1", "name": "CO2"}]},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["format"] == "nexus_json"
    assert body["counts"] == {"flows": 1}
    assert isinstance(body["payload"], str)
    assert "f1" in body["payload"]


def test_export_route_unknown_format_typed_400(client):
    resp = client.post(_EXPORT, params={"format": "ilcd"}, json={})
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"]["code"] == "lca_invalid_request"


def test_export_route_export_off_is_guarded(client, monkeypatch):
    monkeypatch.setenv("LIFE_CYCLE_ASSESSMENT__EXPORT", "0")
    resp = client.post(_EXPORT, params={"format": "nexus_json"}, json={})
    assert resp.status_code == 503, resp.text
    assert "life_cycle_assessment.export" in resp.json()["detail"]
