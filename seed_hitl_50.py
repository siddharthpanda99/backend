"""Idempotent seed script populating 50 records each for:
- GovernancePolicy (governance.governance_policies)
- GovernanceApprovalPolicy (governance.governance_approval_policies)
- RuleModel (rules) grouped across 5 RuleSetModel (rule_sets)
- GovernanceTriggerDB (governance.governance_triggers)
- GovernanceHookDB (governance.governance_hooks)

Usage (from Backend Monorepo/Backend):
    uv run python seed_hitl_50.py
"""

from __future__ import annotations

import json
import os
import sys
from datetime import datetime

sys.path.insert(0, os.path.abspath(os.path.dirname(__file__)))
sys.path.insert(
    0,
    os.path.abspath(
        os.path.join(os.path.dirname(__file__), "..", "Python Libs", "common_lib", "src")
    ),
)

from sqlmodel import Session, create_engine, select

from common_lib.modules.governance.db_models import (
    GovernanceApprovalPolicy,
    GovernanceHookDB,
    GovernancePolicy,
    GovernanceTriggerDB,
)
from common_lib.modules.governance.rules_engine.db_models import (
    RuleModel,
    RuleSetModel,
    RuleSetRuleLink,
)

DATABASE_URL = os.getenv(
    "DATABASE_URL",
    "postgresql+psycopg://nexus:nexus_password@localhost:5432/nexus_db",
)

COUNT = 50

DOMAINS = [
    "database",
    "model_deploy",
    "billing",
    "knowledge_base",
    "credentials",
    "network",
    "memory",
    "git",
    "audit_logs",
    "webhooks",
]

POLICY_TYPES = ["access_control", "data_privacy", "compliance", "rate_limit", "safety"]
SCOPES = ["global", "org", "workspace", "agent", "workflow"]
RULE_TYPES = [
    "conditional",
    "policy",
    "scoring",
    "transformation",
    "event_driven",
    "stateful",
    "workflow",
    "anomaly_detection",
    "rate_limiting",
]
ENVIRONMENTS = ["production", "staging", "sandbox"]
APPROVER_ROLES = [
    ["security_lead"],
    ["platform_admin", "sre_oncall"],
    ["finance_controller"],
    ["compliance_officer"],
    ["data_steward", "legal_counsel"],
]


def seed_50() -> None:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True)
    now = datetime.utcnow()

    with Session(engine) as session:
        # 1. Seed 50 GovernanceTriggers
        trigger_ids: list[str] = []
        for i in range(1, COUNT + 1):
            domain = DOMAINS[(i - 1) % len(DOMAINS)]
            env = ENVIRONMENTS[(i - 1) % len(ENVIRONMENTS)]
            tid = f"trg_{domain}_{i:02d}"
            trigger_ids.append(tid)
            if not session.get(GovernanceTriggerDB, tid):
                session.add(
                    GovernanceTriggerDB(
                        id=tid,
                        name=f"{domain.replace('_', ' ').title()} Guard Trigger #{i:02d}",
                        description=(
                            f"Matches governed {domain} operations in {env} "
                            f"with risk score >= {50 + (i % 45)}."
                        ),
                        conditions=json.dumps(
                            [
                                {"field": "action", "operator": "starts_with", "value": f"{domain}."},
                                {"field": "environment", "operator": "equals", "value": env},
                                {"field": "risk_score", "operator": "gte", "value": 50 + (i % 45)},
                            ]
                        ),
                        created_at=now,
                        updated_at=now,
                    )
                )

        # 2. Seed 50 GovernanceHooks
        hook_ids: list[str] = []
        for i in range(1, COUNT + 1):
            domain = DOMAINS[(i - 1) % len(DOMAINS)]
            hid = f"hook_{domain}_{i:02d}"
            hook_ids.append(hid)
            if not session.get(GovernanceHookDB, hid):
                roles = APPROVER_ROLES[(i - 1) % len(APPROVER_ROLES)]
                session.add(
                    GovernanceHookDB(
                        id=hid,
                        name=f"{domain.replace('_', ' ').title()} Approval Hook #{i:02d}",
                        description=(
                            f"Routes {domain} approval requests to {', '.join(roles)} "
                            f"with automatic escalation."
                        ),
                        approvers=json.dumps({"roles": roles, "min_approvals": 1 if i % 3 else 2}),
                        timeout=json.dumps({"seconds": 300 * (1 + (i % 6)), "on_timeout": "escalate"}),
                        escalation=json.dumps({"target_role": "platform_admin", "notify": ["slack", "email"]}),
                        created_at=now,
                        updated_at=now,
                    )
                )

        # 3. Seed 50 GovernancePolicies
        for i in range(1, COUNT + 1):
            domain = DOMAINS[(i - 1) % len(DOMAINS)]
            ptype = POLICY_TYPES[(i - 1) % len(POLICY_TYPES)]
            scope = SCOPES[(i - 1) % len(SCOPES)]
            name = f"{domain.replace('_', ' ').title()} {ptype.replace('_', ' ').title()} Policy #{i:02d}"
            existing = session.exec(
                select(GovernancePolicy).where(GovernancePolicy.name == name)
            ).first()
            if not existing:
                session.add(
                    GovernancePolicy(
                        name=name,
                        description=(
                            f"Enforces {ptype.replace('_', ' ')} controls for {domain} "
                            f"operations at {scope} scope."
                        ),
                        policy_type=ptype,
                        scope=scope,
                        rules_json=json.dumps(
                            [
                                {
                                    "effect": "require_approval" if i % 2 == 0 else "deny",
                                    "resource": f"{domain}:*",
                                    "condition": {"risk_score_gte": 60 + (i % 35)},
                                }
                            ]
                        ),
                        enabled=True,
                        version=1 + (i % 3),
                        created_at=now,
                        updated_at=now,
                    )
                )

        # 4. Seed 50 GovernanceApprovalPolicies (linked to triggers + hooks)
        for i in range(1, COUNT + 1):
            domain = DOMAINS[(i - 1) % len(DOMAINS)]
            apid = f"hitl_pol_{domain}_{i:02d}"
            existing = session.exec(
                select(GovernanceApprovalPolicy).where(
                    GovernanceApprovalPolicy.approval_policy_id == apid
                )
            ).first()
            if not existing:
                roles = APPROVER_ROLES[(i - 1) % len(APPROVER_ROLES)]
                session.add(
                    GovernanceApprovalPolicy(
                        approval_policy_id=apid,
                        name=f"HITL Approval Policy: {domain.replace('_', ' ').title()} #{i:02d}",
                        description=(
                            f"Requires human-in-the-loop sign-off before executing "
                            f"high-impact {domain} actions."
                        ),
                        trigger_conditions=json.dumps(
                            [{"field": "domain", "operator": "equals", "value": domain}]
                        ),
                        approvers=json.dumps({"roles": roles, "min_approvals": 1 if i % 4 else 2}),
                        timeout=json.dumps({"seconds": 900, "action": "auto_reject" if i % 5 == 0 else "escalate"}),
                        escalation=json.dumps({"level_2_role": "security_lead", "after_seconds": 600}),
                        trigger_ids=json.dumps([trigger_ids[i - 1]]),
                        hook_ids=json.dumps([hook_ids[i - 1]]),
                        created_at=now,
                        updated_at=now,
                    )
                )

        # 5. Seed 5 RuleSets + 50 Rules (10 rules per set)
        rule_set_ids: list[str] = []
        set_themes = [
            ("rs_access_security", "Access & Security Guardrails"),
            ("rs_data_privacy", "Data Privacy & PII Protection"),
            ("rs_finops_spend", "FinOps & Credit Spend Controls"),
            ("rs_agent_safety", "Agent Autonomy & Safety Rules"),
            ("rs_compliance_audit", "Compliance & Audit Enforcement"),
        ]
        for idx, (rs_id, rs_name) in enumerate(set_themes, start=1):
            rule_set_ids.append(rs_id)
            if not session.get(RuleSetModel, rs_id):
                session.add(
                    RuleSetModel(
                        id=rs_id,
                        name=rs_name,
                        description=f"Seeded rule set containing 10 reusable rules for {rs_name}.",
                        enabled=True,
                        priority=idx * 10,
                        conflict_strategy="priority_wins",
                        scope_type="global",
                        scope_target="*",
                        tags_json=json.dumps(["seeded", "governance"]),
                        version="1.0.0",
                        created_at=now,
                        updated_at=now,
                    )
                )

        for i in range(1, COUNT + 1):
            domain = DOMAINS[(i - 1) % len(DOMAINS)]
            rtype = RULE_TYPES[(i - 1) % len(RULE_TYPES)]
            rid = f"rule_{domain}_{i:02d}"
            rs_id = rule_set_ids[(i - 1) % len(rule_set_ids)]
            if not session.get(RuleModel, rid):
                session.add(
                    RuleModel(
                        id=rid,
                        name=f"{domain.replace('_', ' ').title()} {rtype.replace('_', ' ').title()} Rule #{i:02d}",
                        description=(
                            f"Evaluates {domain} requests under {rtype} strategy "
                            f"and emits governance actions."
                        ),
                        type=rtype,
                        enabled=True,
                        priority=100 + i,
                        version="1.0.0",
                        status="active",
                        owner="governance-team",
                        tags_json=json.dumps([domain, rtype, "seeded"]),
                        condition_group={
                            "id": f"cg_{i:02d}",
                            "logical_operator": "AND",
                            "children": [
                                {
                                    "id": f"c_{i:02d}_1",
                                    "field_path": "action.domain",
                                    "operator": "eq",
                                    "value": domain,
                                },
                                {
                                    "id": f"c_{i:02d}_2",
                                    "field_path": "context.risk_score",
                                    "operator": "gte",
                                    "value": 50 + (i % 45),
                                },
                            ],
                        },
                        actions=[
                            {
                                "id": f"act_{i:02d}",
                                "action_type": "require_approval" if i % 2 == 0 else "log",
                                "target": "hitl_queue" if i % 2 == 0 else "audit_log",
                                "payload": {"rule_id": rid, "domain": domain},
                            }
                        ],
                        metadata_json=json.dumps({"seeded": True, "index": i}),
                        created_at=now,
                        updated_at=now,
                    )
                )
            link_existing = session.exec(
                select(RuleSetRuleLink).where(
                    RuleSetRuleLink.rule_set_id == rs_id,
                    RuleSetRuleLink.rule_id == rid,
                )
            ).first()
            if not link_existing:
                session.add(RuleSetRuleLink(rule_set_id=rs_id, rule_id=rid))

        session.commit()

    print("Successfully seeded 50 datapoints each for:")
    print("  - governance.governance_triggers (50)")
    print("  - governance.governance_hooks (50)")
    print("  - governance.governance_policies (50)")
    print("  - governance.governance_approval_policies (50)")
    print("  - rule_sets (5) + rules (50)")


if __name__ == "__main__":
    seed_50()
