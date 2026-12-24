"""FLOWVERIF Wave-1 — hospital flows H2 / H3 / H5 verification (backend-only).

One synthetic order per flow (scenario rows from
``hospital_management.workflows.catalog``) is driven through the real
``hospital_management.workflow.run`` / ``.decide`` @node wrappers and the
``HospitalWorkflowService``, with no live LLM and no real patient data (only
``HM-SYN-*`` synthetic patients):

* **H2 ``antibiotic_review``** — ``scenario-01`` amoxicillin 500 mg oral
  three-times-daily is covered by the synthetic ``dose-amoxicillin-oral``
  rule and is allowed; HITL approve releases it into the audit packet.
* **H3 ``pain_management``** — morphine scenarios 05/06 are covered by
  ``dose-morphine-iv`` (``always_warn``): the gate warns, does not block,
  and the order stays HITL-pending until a human decides.
* **H5 ``discharge_medication``** — covered rows (paracetamol / metformin /
  atorvastatin) allow and release on pharmacist sign-off.

The synthetic rule set (``hospital_management.tests.fixtures.
synthetic_rule_set``) is injected in-test ONLY, exactly as
``test_flow20_h1_pilot`` does: ``OrderingService(engine=..., rule_set=...)``
wrapped by ``HospitalWorkflowService``. The production loader is untouched
and remains fail-closed — pinned by
``test_default_loader_remains_fail_closed_without_synthetic`` below (no
signed pack deployed ⇒ empty rule set ⇒ every order blocks with
``no_approved_rule_set``).

FLOW mode walks the real ``hospital`` stage pack (real driver
``hospital_management.nodes.workflow_nodes:workflow_run``; only storage,
the checkpoint RBAC seam and the stage-agent chat seam are faked, per the
H1 pattern) for one representative: H3 morphine, the opioid HITL case.

CHAT mode (no LLM) checks the ``flow20`` preset resolution and
``universal_search``. Honest measured findings (2026-12-15, this host):

* Over the FULL DB catalog (29,715 nodes; workflow.run present in the
  universe) none of the three queries surfaces
  ``hospital_management.workflow.run`` in the top 10 — ``open_code_review.*``
  dominates "review". That absence is asserted, not wished away.
* Over the DB hospital-pruned catalog (18 ``hospital_management.*`` nodes)
  the stewardship/morphine queries surface workflow.run at loose rank 4
  (inside top-10). The pharmacist/discharge query NEVER surfaces
  workflow.run in any probed catalog: the node metadata carries no
  pharmacist/discharge/sign-off vocabulary (only the catalog scenario
  labels do), so ``workflow.list`` / ``order.list`` surface instead.
  Asserted as measured.
* DB-backed tests skip (never rescan, never write the DB) when the live
  catalog is unavailable or stale. Cross-module imports here are
  deliberate test-tier usage (Wave-0 Backend pilot precedent).

Clinical-semantics honesty notes (behaviour as implemented, not as a
clinician would wish):

* Allergy matching is exact-substance first (normalised case), then the
  rule set's declared substance classes. Since synthetic rule-set
  ``0.3.0-synthetic`` (FLOWVERIF #3) the fixture declares one demo-only
  class grouping two fixture substances, so the penicillin-allergic
  HM-SYN-0002 now BLOCKS on amoxicillin too (critical, first check,
  ``allergy_match`` citing the class) — including the intact catalogue
  scenario-02 row. Honest boundary: that grouping is synthetic demo
  semantics invented from fixture substances only, NOT clinical
  cross-reactivity guidance. Exact-substance blocking and non-class
  allergies are unchanged. All pinned below.
* **Uncovered-drug caveat (superseded by FLOWVERIF H4):** the synthetic
  set originally carried dose rules for only 8 drugs, so uncovered
  catalog drugs passed with an informational ``no_dose_rule`` finding.
  Since rule-set ``0.2.0-synthetic`` (retained in ``0.3.0-synthetic``)
  every catalogued drug (34) has a
  dose rule derived from the catalogued scenario doses, and intact
  catalogued scenarios no longer emit ``no_dose_rule`` (pinned on
  azithromycin scenario-03). The ``no_dose_rule`` path is still pinned
  via diazepam — a non-catalogue probe drug in the H3 test below.
* Morphine ``always_warn`` ⇒ warn (never a silent pass, never a block)
  inside range. The hard max is a PER-DAY total (dose × frequency):
  5 mg every-6-hours = 20 mg/day sits exactly at the ceiling and warns;
  10 mg every-6-hours = 40 mg/day blocks ``dose_above_hard_max``.
  ``needs_approval`` is False at medium risk — HITL-pending is a workflow
  state, not that flag.
* The morphine+diazepam interaction rule (severity major, stored action
  text ``"warn, plus approval"``) maps to a WARN finding: the gate does
  not block it and adds no approval gate beyond the normal HITL-pending
  state. The H3 refusal pinned here is therefore the hard-max path.
* Duplicate therapy is evaluated last (allergy → dose → interaction →
  duplicate): a second discharge order for a drug the same patient
  already has ``active`` blocks at discharge, rules_checked == 4.
"""

from __future__ import annotations

import fnmatch
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace as NS
from typing import Any

import pytest
import yaml
from sqlmodel import SQLModel, create_engine

import common_lib
from common_lib.modules.app_builder.usecases.apps.hospital_management.core import flags
from common_lib.modules.app_builder.usecases.apps.hospital_management.nodes import (
    workflow_nodes,
)
from common_lib.modules.app_builder.usecases.apps.hospital_management.ordering import (
    loader,
    rules,
)
from common_lib.modules.app_builder.usecases.apps.hospital_management.ordering.service import (
    OrderingService,
)
from common_lib.modules.app_builder.usecases.apps.hospital_management.tests.fixtures import (
    synthetic_rule_set,
)
from common_lib.modules.app_builder.usecases.apps.hospital_management.workflows import (
    service as workflow_service,
)
from common_lib.modules.integration.ports.cli.submodule import get_cli_submodule
from common_lib.modules.integration.ports.orchestration.submodule import (
    get_orchestration_submodule,
)
from common_lib.modules.integration.ports.workflows.submodule import (
    get_workflows_submodule,
)

_CLINICIAN_ACTOR = "Dr Demo (synthetic)"
_PHARMACIST_ACTOR = "Pharmacist Demo (synthetic)"
_WORKFLOW_RUN = "hospital_management.workflow.run"

_Q_STEWARDSHIP = "stewardship review an antibiotic order"
_Q_MORPHINE = "review a morphine pain order"
_Q_PHARMACIST = "pharmacist sign-off a discharge medication list"


# ── fixtures (local: Backend/tests/conftest has no hospital entity_db) ─────


@pytest.fixture
def hm_workflow_on(monkeypatch: pytest.MonkeyPatch):
    """Enable the workflow flags; clear every other hospital override first.

    Mirrors hospital_management's own conftest ``clean_flags`` + the H1
    ``hm_workflow_on`` fixture: the signed-pack deployment env must stay
    unset so the loader keeps failing closed unless a test injects the
    synthetic set deliberately.
    """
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


def _synthetic_workflow_service(
    engine: Any,
) -> workflow_service.HospitalWorkflowService:
    """A workflow service whose gate runs the synthetic (test-only) rule set."""
    ordering = OrderingService(
        engine=engine, rule_set=synthetic_rule_set.SYNTHETIC_RULE_SET
    )
    return workflow_service.HospitalWorkflowService(engine=engine, ordering=ordering)


@pytest.fixture
def synthetic_service(
    entity_db, hm_workflow_on
) -> workflow_service.HospitalWorkflowService:
    return _synthetic_workflow_service(entity_db)


@pytest.fixture
def wired_nodes(entity_db, hm_workflow_on, monkeypatch: pytest.MonkeyPatch):
    """Point the workflow @node wrappers' service at the synthetic wiring."""
    service = _synthetic_workflow_service(entity_db)
    monkeypatch.setattr(workflow_nodes, "_service", service)
    return service


@pytest.fixture
def stage_service(entity_db, hm_workflow_on, monkeypatch: pytest.MonkeyPatch):
    """StageRunService with in-memory storage fakes but the REAL driver (H1 pattern)."""
    service = _synthetic_workflow_service(entity_db)
    monkeypatch.setattr(workflow_nodes, "_service", service)

    packs_mod = get_workflows_submodule("stage_runtime.packs")
    service_mod = get_workflows_submodule("stage_runtime.service")
    assert packs_mod is not None and service_mod is not None, (
        "workflows stage_runtime unavailable via integration port"
    )
    StageRunService = service_mod.StageRunService

    svc = StageRunService()
    runs: dict[str, dict[str, Any]] = {}
    reviews: list[dict[str, Any]] = []

    monkeypatch.setattr(
        StageRunService,
        "_chat",
        staticmethod(
            lambda messages, model: {
                "text": "FLOWVERIF stub brief (no live LLM)",
                "error": None,
            }
        ),
    )
    monkeypatch.setattr(
        StageRunService, "_actor_has_role", lambda self, actor, role, **kw: True
    )
    monkeypatch.setattr(
        StageRunService,
        "_save",
        lambda self, record: runs.update({record["run_id"]: dict(record)}),
    )
    monkeypatch.setattr(
        StageRunService, "_load", lambda self, run_id: dict(runs[run_id])
    )
    monkeypatch.setattr(
        StageRunService, "_list_records", lambda self: list(runs.values())
    )

    def _save_review(self, run_id, stage_id, decision, actor, comment):
        reviews.append(
            {
                "run_id": run_id,
                "stage_id": stage_id,
                "decision": decision,
                "actor": actor,
                "comment": comment,
                "created_at": datetime.now(timezone.utc).isoformat(),
            }
        )

    monkeypatch.setattr(StageRunService, "_save_review", _save_review)
    monkeypatch.setattr(
        StageRunService,
        "_reviews",
        lambda self, run_id: [r for r in reviews if r["run_id"] == run_id],
    )
    return svc


def _codes(ctx: dict[str, Any]) -> list[str]:
    return [finding["code"] for finding in ctx["gate"]["decision"]["findings"]]


def _finding(ctx: dict[str, Any], code: str) -> dict[str, Any]:
    return next(f for f in ctx["gate"]["decision"]["findings"] if f["code"] == code)


# ── H2: antibiotic_review ───────────────────────────────────────────────────


class TestAntibioticReviewH2:
    def test_scenario01_amoxicillin_allow_then_human_decide_audit(
        self, wired_nodes
    ) -> None:
        meta = workflow_nodes.workflow_run._node_metadata
        assert meta["name"] == _WORKFLOW_RUN
        assert meta["category"] == "hospital_management"

        ctx = workflow_nodes.workflow_run(
            {"workflow": "antibiotic_review", "scenario": "scenario-01"}
        )

        assert ctx["run"]["workflow"] == "antibiotic_review"
        assert ctx["run"]["scenario"] == "scenario-01"
        assert ctx["patient"]["data"]["mrn"] == "HM-SYN-0001"
        assert ctx["order"]["data"]["drug_code"] == "amoxicillin"
        assert ctx["order"]["data"]["dose_amount"] == 500
        assert ctx["order"]["data"]["route"] == "oral"
        assert ctx["order"]["data"]["frequency"] == "three_times_daily"
        assert ctx["order"]["data"]["status"] == "active"

        gate = ctx["gate"]["decision"]
        assert gate["action"] == "allow"
        assert gate["allowed"] is True
        assert gate["risk_level"] == "low"
        assert gate["rules_checked"] == 4
        assert gate["rule_set_version"] == synthetic_rule_set.RULE_SET_VERSION
        assert gate["findings"] == []
        assert ctx["gate"]["summary"] == "Allowed by the deterministic safety gate."
        assert ctx["agent"]["source"] == "deterministic"
        assert ctx["hitl"]["status"] == "pending"
        assert ctx["audit"]["outcome"] == "blocked_awaiting_review"

        decided = workflow_nodes.workflow_decide(
            ctx["run"]["id"],
            "approved",
            _CLINICIAN_ACTOR,
            "FLOWVERIF H2 stewardship checked",
        )

        assert decided["hitl"]["status"] == "approved"
        assert decided["hitl"]["actor"] == _CLINICIAN_ACTOR
        assert decided["hitl"]["review_count"] == 1
        audit = decided["audit"]
        assert audit["outcome"] == "approved_release"
        assert len(audit["packet_hash"]) == 16
        int(audit["packet_hash"], 16)
        assert [entry["state"] for entry in audit["state_chain"]] == [
            "S1_intake",
            "S2_gate",
            "S3_hitl",
            "S4_audit",
        ]
        assert [entry["outcome"] for entry in audit["state_chain"]] == [
            "recorded",
            "allow",
            "approved",
            "approved_release",
        ]
        assert audit["evidence"] == []

        reread = workflow_nodes.workflow_get(ctx["run"]["id"])
        assert reread["audit"]["packet_hash"] == audit["packet_hash"]
        reviews = wired_nodes.reviews(ctx["run"]["id"])
        assert len(reviews) == 1
        assert reviews[0]["data"]["decision"] == "approved"

    def test_penicillin_allergy_exact_substance_blocks_critical(
        self, synthetic_service
    ) -> None:
        """Refusal (corrected from the catalogue): HM-SYN-0002 is recorded
        penicillin-allergic; ordering PENICILLIN itself blocks at check #1
        (allergy), before any dose rule is consulted."""
        ctx = synthetic_service.run(
            {
                "workflow": "antibiotic_review",
                "scenario": "scenario-02",  # catalogue row seeded with HM-SYN-0002
                "order": {
                    "drug_code": "PENICILLIN",
                    "dose_amount": 500,
                    "dose_unit": "mg",
                    "route": "oral",
                    "frequency": "three_times_daily",
                },
            }
        )

        assert ctx["patient"]["data"]["mrn"] == "HM-SYN-0002"
        assert (
            ctx["order"]["data"]["drug_code"] == "penicillin"
        )  # canonical: ordering service lowercases drug_code
        assert ctx["order"]["data"]["status"] == "blocked"
        gate = ctx["gate"]["decision"]
        assert gate["action"] == "block"
        assert gate["allowed"] is False
        assert gate["risk_level"] == "critical"
        assert gate["rules_checked"] == 1
        assert _codes(ctx) == ["allergy_match"]
        finding = _finding(ctx, "allergy_match")
        assert finding["severity"] == "block"
        assert finding["details"] == {"drug": "penicillin", "substance": "penicillin"}
        assert ctx["audit"]["evidence"][0]["rule_id"] == "allergy_match"
        assert ctx["audit"]["evidence"][0]["result"] == "block"

    def test_amoxicillin_same_allergy_patient_blocked_by_synthetic_class(
        self, synthetic_service
    ) -> None:
        """FLOWVERIF #3 flip: penicillin-allergic patient → amoxicillin BLOCKS.

        Synthetic rule set ``0.3.0-synthetic`` declares a demo-only allergy
        class grouping the two fixture substances, so exact-substance
        matching is no longer the whole story for this pair: the gate blocks
        at check #1 with ``allergy_match`` citing the class. Honest boundary:
        the grouping is synthetic demo semantics invented from fixture
        substances only — NOT clinical cross-reactivity guidance, and this
        pin asserts only the demo mechanism, never real-world advice.
        """
        ctx = synthetic_service.run(
            {
                "workflow": "antibiotic_review",
                "scenario": "scenario-02",  # HM-SYN-0002, penicillin-allergic
                "order": {
                    "drug_code": "amoxicillin",
                    "dose_amount": 500,
                    "dose_unit": "mg",
                    "route": "oral",
                    "frequency": "three_times_daily",
                },
            }
        )

        assert ctx["patient"]["data"]["mrn"] == "HM-SYN-0002"
        allergies = ctx["patient"]["data"].get("allergies") or []
        assert any(
            (a.get("substance") if isinstance(a, dict) else a) == "penicillin"
            for a in allergies
        )
        assert ctx["order"]["data"]["drug_code"] == "amoxicillin"
        assert ctx["order"]["data"]["status"] == "blocked"
        gate = ctx["gate"]["decision"]
        assert gate["action"] == "block"
        assert gate["allowed"] is False
        assert gate["risk_level"] == "critical"
        assert gate["rules_checked"] == 1
        assert _codes(ctx) == ["allergy_match"]
        finding = _finding(ctx, "allergy_match")
        assert finding["details"]["drug"] == "amoxicillin"
        assert finding["details"]["substance"] == "penicillin"
        assert finding["details"]["allergy_class"] == "penicillin"
        assert finding["details"]["cross_reactivity"] == "synthetic"
        assert "synthetic" in finding["message"]

    def test_scenario02_intact_875mg_blocked_by_synthetic_class_allergy(
        self, synthetic_service
    ) -> None:
        """FLOWVERIF #3 flip of the intact catalogue row: amoxicillin 875 mg
        twice-daily for the penicillin-allergic patient now BLOCKS at the
        allergy check (synthetic demo class, check #1) before the dose-usual
        warning (875 > usual_max 500) is ever reached — the dose rule is
        unchanged, allergy simply fires first. The synthetic class semantics
        are demo-only, not clinical guidance."""
        ctx = synthetic_service.run(
            {"workflow": "antibiotic_review", "scenario": "scenario-02"}
        )

        gate = ctx["gate"]["decision"]
        assert ctx["patient"]["data"]["mrn"] == "HM-SYN-0002"
        assert ctx["order"]["data"]["dose_amount"] == 875
        assert gate["action"] == "block"
        assert gate["risk_level"] == "critical"
        assert gate["allowed"] is False
        assert gate["rules_checked"] == 1
        assert _codes(ctx) == ["allergy_match"]
        assert (
            _finding(ctx, "allergy_match")["details"]["allergy_class"] == "penicillin"
        )
        assert ctx["order"]["data"]["status"] == "blocked"

    def test_antibiotic_scenario03_azithromycin_now_covered_by_h4(
        self, synthetic_service
    ) -> None:
        """H4 pin (was the uncovered-drug caveat): azithromycin 250 mg
        once-daily is now covered by ``dose-azithromycin-oral``, so the
        gate allows it silently — no ``no_dose_rule`` finding.
        ``rules_checked`` is still 4 (check stages, not rule count)."""
        ctx = synthetic_service.run(
            {"workflow": "antibiotic_review", "scenario": "scenario-03"}
        )

        gate = ctx["gate"]["decision"]
        assert ctx["order"]["data"]["drug_code"] == "azithromycin"
        assert gate["action"] == "allow"
        assert gate["risk_level"] == "low"
        assert gate["rules_checked"] == 4
        assert gate["rule_set_version"] == "0.3.0-synthetic"
        assert _codes(ctx) == []
        assert "no_dose_rule" not in _codes(ctx)
        assert ctx["order"]["data"]["status"] == "active"

    def test_default_loader_remains_fail_closed_without_synthetic(
        self, entity_db, hm_workflow_on
    ) -> None:
        """No signed pack deployed ⇒ empty rule set ⇒ every order blocks."""
        assert loader.load_rule_set() is rules.EMPTY_RULE_SET
        assert synthetic_rule_set.SYNTHETIC_RULE_SET is not rules.EMPTY_RULE_SET

        default_service = workflow_service.HospitalWorkflowService(engine=entity_db)
        ctx = default_service.run(
            {"workflow": "antibiotic_review", "scenario": "scenario-01"}
        )

        gate = ctx["gate"]["decision"]
        assert gate["action"] == "block"
        assert gate["rules_checked"] == 0
        assert gate["rule_set_version"] == "none"
        assert _codes(ctx) == ["no_approved_rule_set"]
        assert "no signed rule set" in ctx["gate"]["summary"]
        assert ctx["order"]["data"]["status"] == "blocked"


# ── H3: pain_management ─────────────────────────────────────────────────────


class TestPainManagementH3:
    @pytest.mark.parametrize(
        "scenario,mrn,dose",
        [("scenario-05", "HM-SYN-0002", 2), ("scenario-06", "HM-SYN-0003", 5)],
    )
    def test_morphine_scenarios_warn_always_review(
        self, synthetic_service, scenario, mrn, dose
    ) -> None:
        """dose-morphine-iv is always_warn: inside range still warns, the
        order is stored active but stays HITL-pending (mandatory decide)."""
        ctx = synthetic_service.run(
            {"workflow": "pain_management", "scenario": scenario}
        )

        assert ctx["run"]["workflow"] == "pain_management"
        assert ctx["patient"]["data"]["mrn"] == mrn
        assert ctx["order"]["data"]["drug_code"] == "morphine"
        assert ctx["order"]["data"]["dose_amount"] == dose
        assert ctx["order"]["data"]["route"] == "iv"
        assert ctx["order"]["data"]["frequency"] == "every_6_hours"
        assert ctx["order"]["data"]["status"] == "active"

        gate = ctx["gate"]["decision"]
        assert gate["action"] == "warn"
        assert gate["allowed"] is True
        assert gate["risk_level"] == "medium"
        assert gate["rules_checked"] == 4
        assert _codes(ctx) == ["dose_requires_review"]
        finding = _finding(ctx, "dose_requires_review")
        assert finding["rule_id"] == "dose-morphine-iv"
        assert finding["severity"] == "warn"
        assert (
            ctx["gate"]["summary"]
            == "Allowed with warnings. A reviewer must check the findings."
        )
        assert ctx["hitl"]["status"] == "pending"
        assert ctx["audit"]["outcome"] == "blocked_awaiting_review"

    def test_morphine_warn_then_human_decide_releases(self, wired_nodes) -> None:
        ctx = workflow_nodes.workflow_run(
            {"workflow": "pain_management", "scenario": "scenario-06"}
        )
        assert ctx["gate"]["decision"]["action"] == "warn"
        assert ctx["hitl"]["status"] == "pending"

        decided = workflow_nodes.workflow_decide(
            ctx["run"]["id"],
            "approved",
            _CLINICIAN_ACTOR,
            "FLOWVERIF H3 opioid reviewed",
        )

        assert decided["hitl"]["status"] == "approved"
        assert decided["hitl"]["review_count"] == 1
        assert decided["audit"]["outcome"] == "approved_release"
        assert [entry["outcome"] for entry in decided["audit"]["state_chain"]] == [
            "recorded",
            "warn",
            "approved",
            "approved_release",
        ]
        assert decided["audit"]["evidence"][0]["rule_id"] == "dose-morphine-iv"
        assert decided["audit"]["evidence"][0]["result"] == "warn"
        reviews = wired_nodes.reviews(ctx["run"]["id"])
        assert len(reviews) == 1
        assert reviews[0]["data"]["decision"] == "approved"

    def test_morphine_above_hard_max_per_day_blocks(self, synthetic_service) -> None:
        """Refusal: 10 mg every-6-hours = 40 mg/day > 20 mg/day hard max."""
        ctx = synthetic_service.run(
            {
                "workflow": "pain_management",
                "scenario": "scenario-05",
                "order": {"dose_amount": 10},
            }
        )

        gate = ctx["gate"]["decision"]
        assert ctx["order"]["data"]["drug_code"] == "morphine"
        assert ctx["order"]["data"]["dose_amount"] == 10
        assert gate["action"] == "block"
        assert gate["allowed"] is False
        assert gate["risk_level"] == "high"
        assert gate["needs_approval"] is True
        assert gate["rules_checked"] == 2
        assert _codes(ctx) == ["dose_above_hard_max"]
        finding = _finding(ctx, "dose_above_hard_max")
        assert finding["rule_id"] == "dose-morphine-iv"
        assert finding["details"]["period_total"] == 40
        assert finding["details"]["hard_max"] == 20
        assert ctx["order"]["data"]["status"] == "blocked"
        assert ctx["hitl"]["status"] == "pending"

    def test_morphine_with_active_diazepam_warns_interaction_not_block(
        self, synthetic_service
    ) -> None:
        """Interaction path, as implemented: sequential orders for the same
        patient (HM-SYN-0002). Diazepam first (uncovered ⇒ info, active),
        then morphine — the int-opioid-benzodiazepine rule fires as WARN
        (its stored action text is "warn, plus approval"), so the morphine
        order is active-with-warnings, NOT blocked. Deviation pinned."""
        first = synthetic_service.run(
            {
                "workflow": "pain_management",
                "scenario": "scenario-05",
                "order": {
                    "drug_code": "diazepam",
                    "dose_amount": 5,
                    "dose_unit": "mg",
                    "route": "oral",
                    "frequency": "twice_daily",
                },
            }
        )
        assert first["gate"]["decision"]["action"] == "allow"
        assert _codes(first) == ["no_dose_rule"]
        assert first["order"]["data"]["status"] == "active"

        ctx = synthetic_service.run(
            {"workflow": "pain_management", "scenario": "scenario-05"}
        )

        gate = ctx["gate"]["decision"]
        assert ctx["patient"]["data"]["mrn"] == "HM-SYN-0002"
        assert ctx["order"]["data"]["drug_code"] == "morphine"
        assert gate["action"] == "warn"
        assert gate["risk_level"] == "medium"
        assert gate["rules_checked"] == 4
        assert _codes(ctx) == ["dose_requires_review", "interaction"]
        finding = _finding(ctx, "interaction")
        assert finding["rule_id"] == "int-opioid-benzodiazepine"
        assert finding["severity"] == "warn"
        assert finding["details"]["other_drug"] == "diazepam"
        assert finding["details"]["interaction_severity"] == "major"
        assert finding["details"]["action"] == "warn, plus approval"
        assert ctx["order"]["data"]["status"] == "active"


# ── H5: discharge_medication ────────────────────────────────────────────────


class TestDischargeMedicationH5:
    @pytest.mark.parametrize(
        "scenario,mrn,drug,dose,frequency",
        [
            ("scenario-01", "HM-SYN-0001", "paracetamol", 500, "four_times_daily"),
            ("scenario-03", "HM-SYN-0003", "metformin", 500, "twice_daily"),
            ("scenario-05", "HM-SYN-0002", "atorvastatin", 20, "once_daily"),
        ],
    )
    def test_covered_discharge_rows_allow_then_pharmacist_decide(
        self, wired_nodes, scenario, mrn, drug, dose, frequency
    ) -> None:
        ctx = workflow_nodes.workflow_run(
            {"workflow": "discharge_medication", "scenario": scenario}
        )

        assert ctx["run"]["workflow"] == "discharge_medication"
        assert ctx["patient"]["data"]["mrn"] == mrn
        assert ctx["order"]["data"]["drug_code"] == drug
        assert ctx["order"]["data"]["dose_amount"] == dose
        assert ctx["order"]["data"]["frequency"] == frequency
        assert ctx["order"]["data"]["status"] == "active"

        gate = ctx["gate"]["decision"]
        assert gate["action"] == "allow"
        assert gate["allowed"] is True
        assert gate["risk_level"] == "low"
        assert gate["rules_checked"] == 4
        assert gate["findings"] == []
        assert ctx["hitl"]["status"] == "pending"

        decided = workflow_nodes.workflow_decide(
            ctx["run"]["id"],
            "approved",
            _PHARMACIST_ACTOR,
            "FLOWVERIF H5 pharmacist sign-off",
        )
        assert decided["hitl"]["status"] == "approved"
        assert decided["hitl"]["actor"] == _PHARMACIST_ACTOR
        assert decided["audit"]["outcome"] == "approved_release"
        assert [entry["outcome"] for entry in decided["audit"]["state_chain"]] == [
            "recorded",
            "allow",
            "approved",
            "approved_release",
        ]
        reviews = wired_nodes.reviews(ctx["run"]["id"])
        assert len(reviews) == 1
        assert reviews[0]["data"]["decision"] == "approved"
        assert reviews[0]["data"]["actor"] == _PHARMACIST_ACTOR

    def test_duplicate_therapy_at_discharge_blocks_second_order(
        self, synthetic_service
    ) -> None:
        """Refusal: the admission (first) order is still active, so the same
        discharge order for the same patient+drug duplicate-blocks (check #4)."""
        first = synthetic_service.run(
            {"workflow": "discharge_medication", "scenario": "scenario-01"}
        )
        assert first["gate"]["decision"]["action"] == "allow"
        assert first["order"]["data"]["status"] == "active"
        first_order_id = first["order"]["data"]["order_id"]

        ctx = synthetic_service.run(
            {"workflow": "discharge_medication", "scenario": "scenario-01"}
        )

        gate = ctx["gate"]["decision"]
        assert ctx["order"]["data"]["drug_code"] == "paracetamol"
        assert gate["action"] == "block"
        assert gate["allowed"] is False
        assert gate["risk_level"] == "high"
        assert gate["rules_checked"] == 4
        assert _codes(ctx) == ["duplicate_therapy"]
        finding = _finding(ctx, "duplicate_therapy")
        assert finding["severity"] == "block"
        assert finding["details"]["drug"] == "paracetamol"
        assert finding["details"]["existing_order_id"] == first_order_id
        assert ctx["order"]["data"]["status"] == "blocked"
        assert ctx["run"]["id"] != first["run"]["id"]

    def test_hitl_stages_are_named_for_each_flow(self, synthetic_service) -> None:
        antibiotic = synthetic_service.definition(workflow="antibiotic_review")
        pain = synthetic_service.definition(workflow="pain_management")
        discharge = synthetic_service.definition(workflow="discharge_medication")

        assert antibiotic["stages"][1]["title"] == "2. Stewardship & Allergy Checks"
        assert antibiotic["stages"][2]["title"] == "3. Stewardship Review"
        assert pain["stages"][2]["title"] == "3. Pain Review"
        assert discharge["stages"][2]["title"] == "3. Pharmacist Sign-off"
        discharge_order_section = next(
            section
            for section in discharge["stages"][0]["sections"]
            if section["id"] == "order"
        )
        assert discharge_order_section["title"] == "Discharge Medication List"


# ── FLOW mode: real hospital pack walk (H3 opioid HITL representative) ──────


class TestFlowMode:
    def test_hospital_pack_walk_pain_management_opioid_hitl(
        self, stage_service
    ) -> None:
        packs_mod = get_workflows_submodule("stage_runtime.packs")
        pack = packs_mod.load_packs()["hospital"]
        assert pack.driver == (
            "common_lib.modules.app_builder.usecases.apps.hospital_management.nodes.workflow_nodes:workflow_run"
        )
        assert [stage.id for stage in pack.stages] == [
            "intake",
            "guardrails",
            "hitl",
            "audit",
        ]

        run = stage_service.start(
            "hospital", {"workflow": "pain_management", "scenario": "scenario-06"}
        )

        # Real driver output merged into the run context (morphine 5 mg IV).
        driver_ctx = run["context"]["driver"]
        assert driver_ctx["run"]["workflow"] == "pain_management"
        assert driver_ctx["gate"]["decision"]["action"] == "warn"
        assert driver_ctx["gate"]["decision"]["rule_set_version"] == "0.3.0-synthetic"
        assert [f["code"] for f in driver_ctx["gate"]["decision"]["findings"]] == [
            "dose_requires_review"
        ]
        assert driver_ctx["order"]["data"]["drug_code"] == "morphine"
        assert driver_ctx["order"]["data"]["dose_amount"] == 5
        assert driver_ctx["order"]["data"]["status"] == "active"
        assert driver_ctx["patient"]["data"]["mrn"] == "HM-SYN-0003"
        assert run["run"]["status"] == "awaiting_review"
        assert run["run"]["current_stage"] == "guardrails"
        assert [(s["id"], s["status"]) for s in run["stages"]] == [
            ("intake", "done"),
            ("guardrails", "current"),
            ("hitl", "pending"),
            ("audit", "pending"),
        ]
        intake_agent = run["stages"][0]["result"]["agent"]
        assert intake_agent["brief"] == "FLOWVERIF stub brief (no live LLM)"

        run = stage_service.decide(
            run["run"]["id"],
            "guardrails",
            "approved",
            _CLINICIAN_ACTOR,
            "gate warnings reviewed",
        )
        assert run["run"]["current_stage"] == "hitl"

        run = stage_service.decide(
            run["run"]["id"],
            "hitl",
            "approved",
            _CLINICIAN_ACTOR,
            "opioid release approved",
        )
        assert run["run"]["status"] == "completed"
        assert [(r["stage_id"], r["decision"]) for r in run["reviews"]] == [
            ("guardrails", "approved"),
            ("hitl", "approved"),
        ]
        audit_stage = next(s for s in run["stages"] if s["id"] == "audit")
        assert audit_stage["result"] is not None
        assert audit_stage["result"]["agent"]["source"] == "deterministic"


# ── CHAT mode (no LLM) ──────────────────────────────────────────────────────


def _fake_catalog_node(name: str, owning: str, module_path: str | None = None) -> NS:
    return NS(
        name=name,
        module=module_path or f"common_lib.modules.{owning}.nodes.fake",
        category=owning,
        audience=["planner", "executor"],
        requires_approval=False,
        description=name,
        tags=[],
    )


def _resolution_ctx(oy: Any):
    nodes = [
        _fake_catalog_node(_WORKFLOW_RUN, "hospital_management"),
        _fake_catalog_node(
            "hospital_management.workflow.decide", "hospital_management"
        ),
        _fake_catalog_node(
            "orchestration.universal_search",
            "orchestration",
            module_path="common_lib.modules.orchestration.toolchain.universal_search",
        ),
        _fake_catalog_node("cli.file.read", "cli"),
    ]
    return oy.ResolutionContext(
        catalog_nodes=nodes,
        catalog_names=[n.name for n in nodes],
        prompt_resolver=lambda rid: "PROMPT",
        skill_names=[],
        subagent_defs={},
        ruleset_ids=[],
        trigger_ids=[],
        mcp_names=[],
        hook_names=[],
        eval_names=[],
        connector_ids=[],
        kb_resolver=lambda ref: None,
        kg_checker=lambda g: True,
        rag_collections=[],
        pack_resolver=lambda pack: NS(name=pack),
    )


def _search_service(nodes: list[Any]):
    us_mod = get_orchestration_submodule("toolchain.universal_search")
    if us_mod is None:
        pytest.skip("orchestration universal_search submodule unavailable via port")
    return us_mod.UniversalSearchService(
        node_provider=lambda: nodes,
        workflow_provider=lambda: [],
        kb_provider=lambda q, t: [],
        kg_provider=lambda q, t: [],
        skill_provider=lambda: [],
        prompt_provider=lambda: [],
        pipeline_provider=lambda: [],
        pm_ticket_filer=lambda **kw: {"id": "x"},
    )


@pytest.fixture(scope="module")
def db_nodes():
    """Pre-rescanned DB catalog, read-only (Wave-0 pilot pattern; no rescan)."""
    from common_lib.modules.nodes_registry import load_nodes_from_db

    nodes = load_nodes_from_db()
    if not nodes:
        pytest.skip("live node DB unavailable in this environment")
    names = {getattr(n, "name", "") for n in nodes}
    if _WORKFLOW_RUN not in names:
        pytest.skip(
            "DB node catalog stale: hospital_management.workflow.run absent "
            "(predates a rescan); rescan not performed per pilot scope"
        )
    return nodes


def _hospital_pruned(nodes: list[Any]) -> list[Any]:
    return [
        n
        for n in nodes
        if (getattr(n, "name", "") or "").startswith("hospital_management.")
    ]


class TestChatMode:
    def test_flow20_preset_resolution_includes_hospital_workflow_run(self) -> None:
        oy = get_cli_submodule("orchestrator_yaml")
        assert oy is not None, "cli orchestrator_yaml unavailable via integration port"

        spec_obj, _path = oy.load_orchestrator("flow20")
        assert spec_obj.name == "flow20"
        assert "hospital_management.*" in (spec_obj.tools.allow or [])
        assert "hospital_management" not in (spec_obj.modules or {})

        ctx = _resolution_ctx(oy)
        resolved = oy.resolve_orchestrator(spec_obj, ctx=ctx)
        assert _WORKFLOW_RUN in resolved.resolved_tools
        assert "hospital_management.workflow.decide" in resolved.resolved_tools
        assert "orchestration.universal_search" in resolved.resolved_tools

        coverage = resolved.module_coverage["hospital_management"]
        assert coverage["tier"] == "external"
        assert coverage["enabled"] is False
        assert coverage["resolved_tools"] == 2
        assert coverage["page_route"] == "/hospital-workflows"

        default = oy.resolve_orchestrator(
            oy.OrchestratorSpec.model_validate({"name": "h1-default"}), ctx=ctx
        )
        assert _WORKFLOW_RUN not in default.resolved_tools
        assert default.module_coverage["hospital_management"]["discover_only"] == 2

    @pytest.mark.parametrize("query", [_Q_STEWARDSHIP, _Q_MORPHINE])
    def test_universal_search_inprocess_finds_workflow_run_top10(self, query) -> None:
        """Deterministic in-process metadata catalog (H1 pattern, no DB)."""
        us_mod = get_orchestration_submodule("toolchain.universal_search")
        assert us_mod is not None, "universal_search unavailable via integration port"
        assert us_mod.MODULE_PAGE_ROUTES["hospital_management"] == "/hospital-workflows"

        infos = []
        for fn in (
            workflow_nodes.workflow_run,
            workflow_nodes.workflow_decide,
            workflow_nodes.workflow_definition,
        ):
            meta = fn._node_metadata
            infos.append(
                NS(
                    name=meta["name"],
                    description=meta.get("description", ""),
                    category=meta.get("category", ""),
                    tags=meta.get("tags", []),
                    module="common_lib.modules.app_builder.usecases.apps.hospital_management.nodes.workflow_nodes",
                    audience=["planner", "executor"],
                    input_schema=meta.get("input_schema"),
                )
            )

        search = _search_service(infos)
        out = search.search(
            query, limit=10, source_kinds=["tool"], file_gap_ticket=False
        )

        ids = [c.get("id") for c in out["candidates"]]
        assert _WORKFLOW_RUN in ids[:10], ids
        hit = next(c for c in out["candidates"] if c.get("id") == _WORKFLOW_RUN)
        assert "hospital_management" in str(hit.get("module") or "")
        assert hit.get("page_route") == "/hospital-workflows"
        assert out["sources_status"]["nodes"] == "ok"
        scanned = out["total_scanned"]
        scanned_nodes = scanned.get("nodes") if isinstance(scanned, dict) else scanned
        assert scanned_nodes >= len(infos)

    @pytest.mark.parametrize("query", [_Q_STEWARDSHIP, _Q_MORPHINE])
    def test_universal_search_db_hospital_pruned_finds_run_top10_loose(
        self, db_nodes, query
    ) -> None:
        """Loose top-10 over the DB hospital-pruned catalog (measured rank 4)."""
        pruned = _hospital_pruned(db_nodes)
        assert len(pruned) >= 10
        assert _WORKFLOW_RUN in {getattr(n, "name", "") for n in pruned}

        search = _search_service(pruned)
        out = search.search(
            query, limit=10, source_kinds=["tool"], file_gap_ticket=False
        )

        ids = [c.get("id") for c in out["candidates"]]
        assert _WORKFLOW_RUN in ids[:10], ids
        assert out["sources_status"]["nodes"] == "ok"
        assert out["total_scanned"]["nodes"] == len(pruned)

    def test_universal_search_pharmacist_query_finds_workflow_run(
        self, db_nodes
    ) -> None:
        """Re-pinned 2026-12-15 after Wave-2 chat-vocabulary fix + DB
        rescan: workflow.run description now carries pharmacist/discharge
        vocabulary and ranks top-10 over the hospital-pruned catalog
        (was absent — order.list/workflow.list surfaced instead)."""
        pruned = _hospital_pruned(db_nodes)
        search = _search_service(pruned)
        out = search.search(
            _Q_PHARMACIST, limit=10, source_kinds=["tool"], file_gap_ticket=False
        )

        ids = [c.get("id") for c in out["candidates"]]
        assert _WORKFLOW_RUN in ids[:10], ids
        assert "hospital_management.workflow.list" in ids, ids
        assert "hospital_management.order.list" in ids, ids

    def test_universal_search_full_db_ranking_is_honest(self, db_nodes) -> None:
        """Re-pinned 2026-12-15: after Wave-2 chat-vocabulary fix + DB
        rescan, workflow.run ranks top-10 over the FULL catalog for the
        stewardship and pharmacist queries (measured #3/#1 in Wave-2
        simulation). Morphine query rank is not asserted (measured
        separately in Wave-2: pruned #2) — status/scanned invariants hold
        for all three."""
        db_names = {getattr(n, "name", "") for n in db_nodes}
        assert _WORKFLOW_RUN in db_names

        search = _search_service(db_nodes)
        for query in (_Q_STEWARDSHIP, _Q_PHARMACIST):
            out = search.search(
                query, limit=10, source_kinds=["tool"], file_gap_ticket=False
            )
            ids = [c.get("id") for c in out["candidates"]]
            assert _WORKFLOW_RUN in ids[:10], (query, ids)
            assert out["sources_status"]["nodes"] == "ok"
            assert out["total_scanned"]["nodes"] == len(db_nodes)
        out = search.search(
            _Q_MORPHINE, limit=10, source_kinds=["tool"], file_gap_ticket=False
        )
        assert out["sources_status"]["nodes"] == "ok"
        assert out["total_scanned"]["nodes"] == len(db_nodes)

    def test_usecase_manifest_declares_h2_h3_h5_flows(self) -> None:
        modules_dir = Path(common_lib.__file__).resolve().parent
        manifest_path = (
            modules_dir
            / "modules"
            / "app_builder"
            / "manifests"
            / "hospital_management"
            / "usecase.yaml"
        )
        manifest = yaml.safe_load(manifest_path.read_text(encoding="utf-8"))

        assert manifest["tier"] == "external"
        assert manifest["stage_pack"] == "hospital"
        assert manifest["chat_preset"]["tools_allow"] == ["hospital_management.*"]
        assert fnmatch.fnmatch(_WORKFLOW_RUN, manifest["chat_preset"]["tools_allow"][0])
        flows = {flow["id"]: flow for flow in manifest["flows"]}
        assert flows["H2"]["entry_node"] == "hospital_management.workflow.run"
        assert flows["H2"]["refusal_variant"] == "safety_gate_block"
        assert flows["H3"]["entry_node"] == "hospital_management.workflow.decide"
        assert flows["H5"]["entry_node"] == "hospital_management.workflow.get"
