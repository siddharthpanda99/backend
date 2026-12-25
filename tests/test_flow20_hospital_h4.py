"""FLOWVERIF Wave-2 H4 — synthetic hospital rule set covers the catalog.

The synthetic fixture (``hospital_management.tests.fixtures.
synthetic_rule_set``) was extended from 8 to 35 dose rules (rule-set
``0.3.0-synthetic``; the dose coverage landed in ``0.2.0-synthetic`` and
``0.3.0-synthetic`` adds the synthetic demo allergy classes of FLOWVERIF
#3 — demo semantics only, not clinical guidance) so that **every** drug in
``hospital_management.workflows.catalog`` now has a dose rule. The 27 new
values are derived from the catalogued scenario doses on disk only:

* multi-dose drugs: usual range = min..max catalogued dose;
* single-dose drugs: usual range = dose..2*dose (the fixture's existing
  metformin shape);
* ``hard_max`` (per day) = 2 * largest catalogued daily total;
* ``max_doses`` = highest catalogued frequency-per-day.

No clinical values were invented from outside knowledge, and no new
interaction rules were added: catalogued scenarios are single-drug orders
with no modifiers/co-orders, so the catalog encodes no specific pair
beyond the pre-existing ``int-warfarin-nsaid`` exemplar (pinned below,
including the honest absence of an apixaban+NSAID rule).

Production behaviour is unchanged: the loader default is still the
fail-closed ``EMPTY_RULE_SET`` (pinned below). The synthetic set is
injected in-test only, exactly as the H1 pilot / Wave-1 tests do.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import SQLModel, create_engine

from common_lib.modules.app_builder.usecases.apps.hospital_management.core import flags
from common_lib.modules.app_builder.usecases.apps.hospital_management.core.constants import FREQUENCY_PER_DAY
from common_lib.modules.app_builder.usecases.apps.hospital_management.ordering import loader, rules
from common_lib.modules.app_builder.usecases.apps.hospital_management.ordering.service import OrderingService
from common_lib.modules.app_builder.usecases.apps.hospital_management.tests.fixtures import synthetic_rule_set
from common_lib.modules.app_builder.usecases.apps.hospital_management.workflows import service as workflow_service
from common_lib.modules.app_builder.usecases.apps.hospital_management.workflows.catalog import WORKFLOWS

# Drugs whose dose rules predate H4 (catalogued subset). The H4 derivation
# formula is asserted only for the 27 additions below, not retro-fit onto
# these (e.g. amoxicillin's usual_max deliberately excludes the 875 mg row).
_PRE_EXISTING_CATALOG_DRUGS = {
    "paracetamol",
    "ibuprofen",
    "amoxicillin",
    "metformin",
    "atorvastatin",
    "morphine",
    "warfarin",
}

_EXPECTED_NEW_DRUGS = {
    "amlodipine",
    "apixaban",
    "aspirin",
    "azithromycin",
    "bisoprolol",
    "ceftriaxone",
    "ciprofloxacin",
    "clarithromycin",
    "codeine",
    "dabigatran",
    "doxycycline",
    "enoxaparin",
    "furosemide",
    "gabapentin",
    "heparin",
    "ketorolac",
    "levothyroxine",
    "metronidazole",
    "naproxen",
    "omeprazole",
    "oxycodone",
    "ramipril",
    "rivaroxaban",
    "salbutamol",
    "sertraline",
    "tramadol",
    "vancomycin",
}


# ── fixtures (local: Backend/tests/conftest has no hospital entity_db) ─────


@pytest.fixture
def hm_workflow_on(monkeypatch: pytest.MonkeyPatch):
    """Enable the workflow flags; keep the signed-pack env unset (H1 pattern)."""
    for dotted in flags.FLAGS:
        monkeypatch.delenv(flags._env_name(dotted), raising=False)
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENABLED", "1")
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__PERSISTENCE", "1")
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ENCOUNTERS", "1")
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__ORDERS", "1")
    monkeypatch.setenv("HOSPITAL_MANAGEMENT__WORKFLOWS", "1")
    monkeypatch.delenv(loader.RULE_SET_ENV, raising=False)
    monkeypatch.delenv(loader.PUBLIC_KEY_ENV, raising=False)
    flags.reset_cache()
    yield
    flags.reset_cache()


@pytest.fixture
def entity_db():
    """Fresh in-memory SQLite with only the entity-registry tables (H1 pattern)."""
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
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False})
    SQLModel.metadata.create_all(bind=engine, tables=[c.__table__ for c in classes])
    return engine


@pytest.fixture
def synthetic_service(
    entity_db, hm_workflow_on
) -> workflow_service.HospitalWorkflowService:
    ordering = OrderingService(
        engine=entity_db, rule_set=synthetic_rule_set.SYNTHETIC_RULE_SET
    )
    return workflow_service.HospitalWorkflowService(engine=entity_db, ordering=ordering)


def _catalog_orders() -> list[tuple[str, str, dict[str, Any]]]:
    rows: list[tuple[str, str, dict[str, Any]]] = []
    for workflow, spec in WORKFLOWS.items():
        for scenario_id, scenario in spec["scenarios"].items():
            rows.append((workflow, scenario_id, dict(scenario["order"])))
    return rows


def _codes_from_decision(decision: Any) -> list[str]:
    return [finding.code for finding in decision.findings]


# ── completeness: every catalog drug has a dose rule ────────────────────────


class TestCatalogCompleteness:
    def test_catalog_enumeration_is_34_drugs_50_scenarios(self) -> None:
        rows = _catalog_orders()
        assert len(WORKFLOWS) == 5
        assert len(rows) == 50
        drugs = {order["drug_code"] for _, _, order in rows}
        assert len(drugs) == 34
        # lidocaine is not a catalogued drug (checked on disk); it must not
        # be invented into the fixture by this completeness claim.
        assert "lidocaine" not in drugs

    def test_every_catalog_drug_route_has_a_dose_rule_with_matching_unit(self) -> None:
        keys = {
            (order["drug_code"], order["route"], order["dose_unit"])
            for _, _, order in _catalog_orders()
        }
        assert len(keys) == 34  # one (route, unit) per catalogued drug
        missing = [
            key
            for key in sorted(keys)
            if (
                rule := synthetic_rule_set.SYNTHETIC_RULE_SET.dose_rule_for(
                    key[0], key[1]
                )
            )
            is None
            or rule.unit != key[2]
        ]
        assert missing == []

    def test_new_drug_set_is_exactly_the_27_previously_uncovered(self) -> None:
        catalog_drugs = {order["drug_code"] for _, _, order in _catalog_orders()}
        assert catalog_drugs - _PRE_EXISTING_CATALOG_DRUGS == _EXPECTED_NEW_DRUGS
        assert len(_EXPECTED_NEW_DRUGS) == 27
        for drug in _EXPECTED_NEW_DRUGS:
            route = next(
                order["route"]
                for _, _, order in _catalog_orders()
                if order["drug_code"] == drug
            )
            assert (
                synthetic_rule_set.SYNTHETIC_RULE_SET.dose_rule_for(drug, route)
                is not None
            )

    def test_new_rules_match_the_catalog_derivation_formula(self) -> None:
        """Recompute each new rule from catalog.py rows and compare.

        usual = min..max catalogued dose (single dose: dose..2*dose);
        hard_max/day = 2 * max catalogued daily total;
        max_doses = max catalogued frequency-per-day.
        """
        by_drug: dict[str, list[dict[str, Any]]] = {}
        for _, _, order in _catalog_orders():
            by_drug.setdefault(order["drug_code"], []).append(order)

        for drug in sorted(_EXPECTED_NEW_DRUGS):
            orders = by_drug[drug]
            doses = sorted({float(order["dose_amount"]) for order in orders})
            if len(doses) == 1:
                usual_min, usual_max = doses[0], 2 * doses[0]
            else:
                usual_min, usual_max = doses[0], doses[-1]
            max_daily = max(
                float(order["dose_amount"]) * FREQUENCY_PER_DAY[order["frequency"]]
                for order in orders
            )
            max_doses = max(FREQUENCY_PER_DAY[order["frequency"]] for order in orders)

            rule = synthetic_rule_set.SYNTHETIC_RULE_SET.dose_rule_for(
                drug, orders[0]["route"]
            )
            assert rule is not None, drug
            assert rule.unit == orders[0]["dose_unit"], drug
            assert float(rule.usual_min) == usual_min, drug
            assert float(rule.usual_max) == usual_max, drug
            assert float(rule.hard_max) == 2 * max_daily, drug
            assert rule.period_days == 1, drug
            assert rule.max_doses == int(max_doses), drug
            assert rule.always_warn is False, drug
            assert rule.warn_at is None, drug

    def test_rule_counts_and_unique_ids(self) -> None:
        assert len(synthetic_rule_set.DOSE_RULES) == 35  # 34 catalog + methotrexate
        assert len(synthetic_rule_set.INTERACTION_RULES) == 9
        dose_ids = [rule.rule_id for rule in synthetic_rule_set.DOSE_RULES]
        assert len(set(dose_ids)) == len(dose_ids)

    def test_intact_catalog_scenarios_never_block_or_say_no_dose_rule(self) -> None:
        for workflow, scenario_id, order in _catalog_orders():
            decision = synthetic_rule_set.evaluate(order, {})
            codes = _codes_from_decision(decision)
            assert decision.action in ("allow", "warn"), (workflow, scenario_id, codes)
            assert "no_dose_rule" not in codes, (workflow, scenario_id)
            assert "dose_above_hard_max" not in codes, (workflow, scenario_id)
            assert decision.rules_checked == 4, (workflow, scenario_id)


# ── H4 anticoagulation: heparin / apixaban through the workflow service ────


class TestAnticoagulationH4:
    @pytest.mark.parametrize(
        "scenario,mrn,dose",
        [("scenario-01", "HM-SYN-0001", 5000), ("scenario-02", "HM-SYN-0002", 7500)],
    )
    def test_heparin_intact_scenarios_allow(
        self, synthetic_service, scenario, mrn, dose
    ) -> None:
        ctx = synthetic_service.run(
            {"workflow": "anticoagulation", "scenario": scenario}
        )
        assert ctx["patient"]["data"]["mrn"] == mrn
        assert ctx["order"]["data"]["drug_code"] == "heparin"
        assert ctx["order"]["data"]["dose_amount"] == dose
        assert ctx["order"]["data"]["dose_unit"] == "units"
        assert ctx["order"]["data"]["route"] == "iv"
        gate = ctx["gate"]["decision"]
        assert gate["action"] == "allow"
        assert gate["risk_level"] == "low"
        assert gate["rules_checked"] == 4
        assert gate["rule_set_version"] == "0.3.0-synthetic"
        assert gate["findings"] == []
        assert ctx["order"]["data"]["status"] == "active"

    def test_apixaban_intact_scenario_allows(self, synthetic_service) -> None:
        ctx = synthetic_service.run(
            {"workflow": "anticoagulation", "scenario": "scenario-07"}
        )
        assert ctx["order"]["data"]["drug_code"] == "apixaban"
        assert ctx["order"]["data"]["dose_amount"] == 5
        assert ctx["order"]["data"]["frequency"] == "twice_daily"
        gate = ctx["gate"]["decision"]
        assert gate["action"] == "allow"
        assert gate["findings"] == []
        assert gate["rules_checked"] == 4
        assert ctx["order"]["data"]["status"] == "active"

    def test_apixaban_above_hard_max_blocks_through_workflow(
        self, synthetic_service
    ) -> None:
        """Probe: 15 mg twice-daily = 30 mg/day > synthetic hard max 20."""
        ctx = synthetic_service.run(
            {
                "workflow": "anticoagulation",
                "scenario": "scenario-07",
                "order": {"dose_amount": 15},
            }
        )
        gate = ctx["gate"]["decision"]
        assert gate["action"] == "block"
        assert gate["allowed"] is False
        assert gate["risk_level"] == "high"
        assert gate["rules_checked"] == 2
        assert [f["code"] for f in gate["findings"]] == ["dose_above_hard_max"]
        assert gate["findings"][0]["rule_id"] == "dose-apixaban-oral"
        assert gate["findings"][0]["details"]["period_total"] == 30
        assert gate["findings"][0]["details"]["hard_max"] == 20
        assert ctx["order"]["data"]["status"] == "blocked"

    def test_heparin_above_usual_warns_but_allows(self) -> None:
        """Probe: 10000 units q12h — single dose > usual_max 7500, but the
        daily total (20000) is under the hard max (30000): warn, not block."""
        decision = synthetic_rule_set.evaluate(
            {
                "drug_code": "heparin",
                "dose_amount": 10000,
                "dose_unit": "units",
                "route": "iv",
                "frequency": "every_12_hours",
            },
            {},
        )
        assert decision.action == "warn"
        assert decision.risk_level == "medium"
        assert decision.allowed is True
        assert _codes_from_decision(decision) == ["dose_above_usual"]
        assert decision.findings[0].rule_id == "dose-heparin-iv"

    def test_heparin_above_hard_max_blocks(self) -> None:
        """Probe: 20000 units q12h = 40000/day > hard max 30000: block."""
        decision = synthetic_rule_set.evaluate(
            {
                "drug_code": "heparin",
                "dose_amount": 20000,
                "dose_unit": "units",
                "route": "iv",
                "frequency": "every_12_hours",
            },
            {},
        )
        assert decision.action == "block"
        assert decision.risk_level == "high"
        assert decision.rules_checked == 2
        assert _codes_from_decision(decision) == ["dose_above_hard_max"]
        assert decision.findings[0].rule_id == "dose-heparin-iv"
        assert decision.findings[0].details["period_total"] == 40000
        assert decision.findings[0].details["hard_max"] == 30000

    def test_apixaban_above_usual_warns_but_allows(self) -> None:
        """Probe: 15 mg once-daily — single dose > usual_max 10, daily
        total (15) under hard max (20): warn, not block."""
        decision = synthetic_rule_set.evaluate(
            {
                "drug_code": "apixaban",
                "dose_amount": 15,
                "dose_unit": "mg",
                "route": "oral",
                "frequency": "once_daily",
            },
            {},
        )
        assert decision.action == "warn"
        assert decision.allowed is True
        assert _codes_from_decision(decision) == ["dose_above_usual"]
        assert decision.findings[0].rule_id == "dose-apixaban-oral"


# ── synthetic honesty + production loader still fail-closed ─────────────────


class TestSyntheticHonestyAndLoader:
    def test_fixture_is_test_only_synthetic_0_3(self) -> None:
        assert synthetic_rule_set.RULE_SET_VERSION == "0.3.0-synthetic"
        assert synthetic_rule_set.SYNTHETIC_RULE_SET.version == "0.3.0-synthetic"
        assert synthetic_rule_set.SYNTHETIC_RULE_SET.approved is True
        assert synthetic_rule_set.SYNTHETIC_RULE_SET is not rules.EMPTY_RULE_SET
        assert synthetic_rule_set.SOURCE.startswith(
            "HOSPITAL_MANAGEMENT_S2_RULE_REVIEW.md"
        )
        # 0.3.0-synthetic (FLOWVERIF #3): one synthetic demo class grouping
        # two fixture substances only — demo semantics, not clinical guidance.
        assert synthetic_rule_set.ALLERGY_CLASSES == {
            "penicillin": ("penicillin", "amoxicillin")
        }
        members = {
            member
            for members in synthetic_rule_set.ALLERGY_CLASSES.values()
            for member in members
        }
        assert members <= {rule.drug for rule in synthetic_rule_set.DOSE_RULES} | {
            "penicillin"
        }

    def test_loader_default_still_empty_fail_closed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.delenv(loader.RULE_SET_ENV, raising=False)
        monkeypatch.delenv(loader.PUBLIC_KEY_ENV, raising=False)
        loaded = loader.load_rule_set()
        assert loaded is rules.EMPTY_RULE_SET
        assert loaded.approved is False
        assert loaded.version == "none"
        assert loaded.dose_rules == ()
        assert loaded.interaction_rules == ()
        assert loaded.allergy_classes == {}

    def test_no_new_interaction_rules_catalog_encodes_no_pair(self) -> None:
        """The catalog encodes no specific interaction pair (single-drug
        scenarios, no modifiers), so H4 adds none. The pre-existing
        warfarin+NSAID exemplar still fires; apixaban+ibuprofen has no
        rule and must not gain one by invention."""
        assert [r.rule_id for r in synthetic_rule_set.INTERACTION_RULES] == [
            "int-warfarin-nsaid",
            "int-maoi-ssri",
            "int-methotrexate-trimethoprim",
            "int-simvastatin-clarithromycin",
            "int-acei-potassium",
            "int-opioid-benzodiazepine",
            "int-lithium-nsaid",
            "int-digoxin-amiodarone",
            "int-amoxicillin-methotrexate",
        ]

        exemplar = synthetic_rule_set.evaluate(
            {
                "drug_code": "ibuprofen",
                "dose_amount": 200,
                "dose_unit": "mg",
                "route": "oral",
                "frequency": "three_times_daily",
            },
            {},
            [{"drug_code": "warfarin", "status": "active"}],
        )
        assert "interaction" in _codes_from_decision(exemplar)

        not_invented = synthetic_rule_set.evaluate(
            {
                "drug_code": "apixaban",
                "dose_amount": 5,
                "dose_unit": "mg",
                "route": "oral",
                "frequency": "twice_daily",
            },
            {},
            [{"drug_code": "ibuprofen", "status": "active"}],
        )
        assert "interaction" not in _codes_from_decision(not_invented)
        assert not_invented.action == "allow"
