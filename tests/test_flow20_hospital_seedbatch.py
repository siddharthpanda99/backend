"""Hospital day-to-day seed batch — synthetic demo rule-pack install + KB curation.

Covers catalogue H-05/H-12/H-13/H-19 + the H-25 pattern (demo rule-pack
install path): one synthetic hospital dataset, exercised end to end with
**no real patient data and no clinical claims**:

1. **Demo rule-pack install** — ``demo_seed.install_demo_rule_pack`` signs
   the synthetic rule set (``0.3.0-synthetic``) into a tmp dir via
   ``ordering.signing``; the real loader, pointed at that dir + the returned
   public-key env value, loads the approved synthetic pack **with its
   allergy classes**; tampered pack bytes are rejected back to the
   fail-closed ``EMPTY_RULE_SET``. The production default is pinned
   unchanged: with no env configured the loader still fails closed.
2. **Seeded demo orders** — ``demo_seed.seed_demo_orders`` on a tmp
   in-memory entity substrate (H1 pilot pattern: explicit ``entity_db``
   engine, flags fail-closed then enabled per-fixture) seeds an active
   paracetamol order for HM-SYN-0001 and an active warfarin + ibuprofen
   pair. The penicillin-allergy patient (HM-SYN-0002) is seeded as a
   patient row only (the amoxicillin attempt is a runtime scenario, not a
   row). Through ``OrderingService`` with the **loaded demo pack** as the
   rule set: a second paracetamol order blocks ``duplicate_therapy``; the
   seeded ibuprofen order carries the ``int-warfarin-nsaid`` finding at
   ``warn`` severity as implemented (``major`` → warn; only
   ``contraindicated`` blocks), staying ``active``.
3. **KB curation** — the six synthetic documents under
   ``Knowledgebase/hospital_management/`` exist, carry YAML frontmatter
   tagged ``usecase:hospital_management``, and state only on-disk facts
   (workflow names, stage titles, gate order allergy→dose→interaction→
   duplicate, synthetic patients, rule-set version), each labelled
   synthetic / not clinical guidance.

No dev-DB writes: every engine here is a fresh in-memory SQLite substrate
and every pack lands in ``tmp_path``. No commits, no live LLM.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml
from common_lib.modules.app_builder.usecases.apps.hospital_management import demo_seed
from common_lib.modules.app_builder.usecases.apps.hospital_management.core import flags
from common_lib.modules.app_builder.usecases.apps.hospital_management.core.errors import HMInvalidRequest
from common_lib.modules.app_builder.usecases.apps.hospital_management.intake.service import IntakeService
from common_lib.modules.app_builder.usecases.apps.hospital_management.ordering import loader, rules, signing
from common_lib.modules.app_builder.usecases.apps.hospital_management.ordering.service import OrderingService
from common_lib.modules.app_builder.usecases.apps.hospital_management.tests.fixtures import synthetic_rule_set
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlmodel import SQLModel, create_engine

# ── fixtures (local: Backend/tests/conftest has no hospital entity_db) ─────


@pytest.fixture
def hm_on(monkeypatch: pytest.MonkeyPatch):
    """Enable the hospital flags (H1/H4 pattern); loader env starts unset."""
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


def _kb_dir() -> Path:
    """Locate ``Knowledgebase/hospital_management`` by walking up from this file."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "Knowledgebase" / "hospital_management"
        if candidate.is_dir():
            return candidate
    raise AssertionError("Knowledgebase/hospital_management not found above tests/")


def _load_pack(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[dict[str, Any], rules.RuleSet]:
    """Install the demo pack to tmp and load it back through the real loader."""
    installed = demo_seed.install_demo_rule_pack(tmp_path / "pack")
    monkeypatch.setenv(loader.RULE_SET_ENV, installed["directory"])
    monkeypatch.setenv(loader.PUBLIC_KEY_ENV, installed["public_key_env_value"])
    return installed, loader.load_rule_set()


# ── 1. demo rule-pack install ────────────────────────────────────────────────


class TestDemoRulePackInstall:
    def test_install_then_loader_loads_approved_synthetic_with_classes(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        installed, loaded = _load_pack(tmp_path, monkeypatch)

        assert installed["synthetic"] is True
        assert installed["version"] == "0.3.0-synthetic"
        assert "synthetic" in installed["approver"]
        assert Path(installed["rule_set_path"]).name == loader.PACK_FILE
        assert Path(installed["approval_path"]).name == loader.MANIFEST_FILE
        assert Path(installed["rule_set_path"]).is_file()
        assert Path(installed["approval_path"]).is_file()
        assert installed["public_key_env_value"]
        assert installed["pack_sha256"] == installed["manifest"]["pack_sha256"]

        assert loaded is not rules.EMPTY_RULE_SET
        assert loaded.approved is True
        assert loaded.version == "0.3.0-synthetic"
        assert loaded.approver == installed["manifest"]["approver"]
        assert loaded.content_hash == installed["pack_sha256"]
        assert len(loaded.dose_rules) == len(synthetic_rule_set.DOSE_RULES)
        assert len(loaded.interaction_rules) == len(
            synthetic_rule_set.INTERACTION_RULES
        )
        assert loaded.allergy_classes == synthetic_rule_set.ALLERGY_CLASSES

    def test_install_with_supplied_key_reuses_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        private = Ed25519PrivateKey.generate()
        pem = private.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )
        installed = demo_seed.install_demo_rule_pack(
            tmp_path / "pack", private_key_pem=pem
        )
        assert installed["public_key_env_value"] == signing.public_key_env_value(pem)

        monkeypatch.setenv(loader.RULE_SET_ENV, installed["directory"])
        monkeypatch.setenv(loader.PUBLIC_KEY_ENV, installed["public_key_env_value"])
        assert loader.load_rule_set().version == "0.3.0-synthetic"

    def test_tampered_pack_rejected_fail_closed(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        installed, loaded = _load_pack(tmp_path, monkeypatch)
        assert loaded.approved is True

        pack_path = Path(installed["rule_set_path"])
        pack_path.write_bytes(pack_path.read_bytes() + b"\n")

        assert loader.load_rule_set() is rules.EMPTY_RULE_SET

    def test_production_default_still_fail_closed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The demo install path changes nothing unless env is configured."""
        monkeypatch.delenv(loader.RULE_SET_ENV, raising=False)
        monkeypatch.delenv(loader.PUBLIC_KEY_ENV, raising=False)
        loaded = loader.load_rule_set()
        assert loaded is rules.EMPTY_RULE_SET
        assert loaded.approved is False
        assert loaded.version == "none"


# ── 2. seeded demo orders ────────────────────────────────────────────────────


class TestSeedDemoOrders:
    def test_seed_creates_active_orders_and_allergy_patient_only(
        self, entity_db, hm_on
    ) -> None:
        summary = demo_seed.seed_demo_orders(entity_db)
        orders = summary["orders"]

        # duplicate-therapy seed: paracetamol active, clean allow
        assert orders["paracetamol"]["drug_code"] == "paracetamol"
        assert orders["paracetamol"]["status"] == "active"
        assert orders["paracetamol"]["safety_action"] == "allow"
        assert orders["paracetamol"]["findings"] == []

        # interaction pair, both active as implemented (major -> warn)
        assert orders["warfarin"]["status"] == "active"
        assert orders["warfarin"]["safety_action"] == "warn"
        assert [f["code"] for f in orders["warfarin"]["findings"]] == [
            "dose_requires_review"
        ]
        assert orders["ibuprofen"]["status"] == "active"
        interaction = [
            f for f in orders["ibuprofen"]["findings"] if f["code"] == "interaction"
        ]
        assert len(interaction) == 1
        assert interaction[0]["rule_id"] == "int-warfarin-nsaid"
        assert interaction[0]["severity"] == "warn"
        assert interaction[0]["details"]["other_drug"] == "warfarin"
        assert summary["interaction_rule_id"] == "int-warfarin-nsaid"

        # allergy patient is a patient row only: penicillin allergy seeded,
        # and NO amoxicillin order row exists anywhere for that patient.
        intake = IntakeService(entity_db)
        patients = {row["data"]["mrn"]: row for row in intake.list_patients()}
        assert set(patients) == {"HM-SYN-0001", "HM-SYN-0002"}
        allergies = patients["HM-SYN-0002"]["data"].get("allergies") or []
        assert any(
            (a.get("substance") if isinstance(a, dict) else a) == "penicillin"
            for a in allergies
        )
        ordering = OrderingService(
            engine=entity_db, rule_set=synthetic_rule_set.SYNTHETIC_RULE_SET
        )
        allergy_orders = ordering.list_orders(
            patient_id=summary["patient_ids"]["HM-SYN-0002"]
        )
        assert allergy_orders == []

    def test_seeded_duplicate_blocks_second_paracetamol_via_loaded_pack(
        self, entity_db, hm_on, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _, loaded = _load_pack(tmp_path, monkeypatch)
        summary = demo_seed.seed_demo_orders(entity_db, rule_set=loaded)
        ordering = OrderingService(engine=entity_db, rule_set=loaded)

        created = ordering.create_order(
            {
                "patient_id": summary["patient_ids"]["HM-SYN-0001"],
                "encounter_id": summary["encounter_ids"]["HM-SYN-0001"],
                "drug_code": "paracetamol",
                "dose_amount": 500,
                "dose_unit": "mg",
                "route": "oral",
                "frequency": "four_times_daily",
                "prescriber_id": "hm-staff-synthetic",
            }
        )

        decision = created["decision"]
        assert decision["action"] == "block"
        assert decision["allowed"] is False
        assert decision["rules_checked"] == 4
        assert decision["rule_set_version"] == "0.3.0-synthetic"
        assert [f["code"] for f in decision["findings"]] == ["duplicate_therapy"]
        assert (
            decision["findings"][0]["details"]["existing_order_id"]
            == summary["paracetamol_order_id"]
        )
        assert created["order"]["data"]["status"] == "blocked"

    def test_warfarin_ibuprofen_interaction_warns_via_loaded_pack(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Runtime gate check with the installed pack: warn, not block."""
        _, loaded = _load_pack(tmp_path, monkeypatch)
        decision = rules.evaluate(
            {
                "drug_code": "ibuprofen",
                "dose_amount": 200,
                "dose_unit": "mg",
                "route": "oral",
                "frequency": "three_times_daily",
            },
            {},
            [{"drug_code": "warfarin", "status": "active"}],
            rule_set=loaded,
        )
        assert decision.action == "warn"
        assert decision.allowed is True
        finding = next(f for f in decision.findings if f.code == "interaction")
        assert finding.rule_id == "int-warfarin-nsaid"
        assert finding.severity == rules.FINDING_WARN

    def test_seed_requires_explicit_engine(self, hm_on) -> None:
        with pytest.raises(HMInvalidRequest):
            demo_seed.seed_demo_orders(None)  # type: ignore[arg-type]

    def test_seed_is_idempotent_on_same_engine(self, entity_db, hm_on) -> None:
        first = demo_seed.seed_demo_orders(entity_db)
        second = demo_seed.seed_demo_orders(entity_db)
        assert second["paracetamol_order_id"] == first["paracetamol_order_id"]
        assert second["warfarin_order_id"] == first["warfarin_order_id"]
        assert second["ibuprofen_order_id"] == first["ibuprofen_order_id"]
        assert second["patient_ids"] == first["patient_ids"]


# ── 3. KB curation ───────────────────────────────────────────────────────────

_KB_FILES = {
    "medication-order-safety-synthetic.md": [
        "Medication Order",
        "Medication Safety Checks",
        "allergy → dose → interaction → duplicate",
        "HM-SYN-0001",
        "no_approved_rule_set",
    ],
    "antibiotic-stewardship-synthetic.md": [
        "Antibiotic Stewardship",
        "Stewardship & Allergy Checks",
        "HM-SYN-0002",
        "penicillin",
        "amoxicillin",
    ],
    "anticoagulation-synthetic.md": [
        "Anticoagulation",
        "Bleed Risk & Dose Checks",
        "warfarin",
        "ibuprofen",
        "int-warfarin-nsaid",
    ],
    "discharge-reconciliation-synthetic.md": [
        "Discharge Medication",
        "Pharmacist Sign-off",
        "Discharge Medication List",
        "duplicate_therapy",
        "HM-SYN-0001",
    ],
    "allergy-cross-reactivity-synthetic-semantics.md": [
        "penicillin",
        "amoxicillin",
        "ALLERGY_CLASSES",
        "cross_reactivity",
        "exact-substance",
    ],
    "dataset-provenance.md": [
        "HM-SYN-0001",
        "HM-SYN-0002",
        "HM-SYN-0003",
        "0.3.0-synthetic",
        "catalog.py",
        "synthetic_rule_set.py",
        "install_demo_rule_pack",
        "seed_demo_orders",
    ],
}


class TestKnowledgeBaseDocs:
    def test_all_six_docs_exist_with_usecase_frontmatter(self) -> None:
        kb = _kb_dir()
        for name in _KB_FILES:
            path = kb / name
            assert path.is_file(), f"missing KB doc: {name}"
            text = path.read_text(encoding="utf-8")
            assert "usecase:hospital_management" in text, name
            assert "0.3.0-synthetic" in text, name
            assert "NOT CLINICAL GUIDANCE" in text.upper(), name
            # frontmatter block parses and carries the required tags
            assert text.startswith("---\n"), name
            frontmatter = yaml.safe_load(text.split("---\n", 2)[1])
            assert frontmatter["usecase"] == "hospital_management", name
            assert "usecase:hospital_management" in frontmatter["tags"], name
            assert frontmatter["synthetic"] is True, name

    @pytest.mark.parametrize("name", sorted(_KB_FILES))
    def test_doc_content_states_only_on_disk_facts(self, name: str) -> None:
        text = (_kb_dir() / name).read_text(encoding="utf-8")
        for needle in _KB_FILES[name]:
            assert needle in text, f"{name} missing fact: {needle}"

    def test_gate_order_documented_allergy_dose_interaction_duplicate(self) -> None:
        text = (_kb_dir() / "medication-order-safety-synthetic.md").read_text(
            encoding="utf-8"
        )
        positions = [
            text.index(step)
            for step in ("Allergy", "Dose", "Interaction", "Duplicate therapy")
        ]
        assert positions == sorted(positions)
