"""FLOWVERIF Wave-2 — LCA production demo seed + the two pinned service
defects, re-verified end to end on a tmp engine.

Wave-1 (``test_flow20_lca_wave1.py``) pinned two defects in-band:

1. **Loader walk** — ``repository.product_system`` walked links
   ``from → to`` from the reference process, contradicting the documented
   supplier → consumer semantics, so the upstream process never loaded
   (scale 0.0, total 10.0 vs the golden 13.0, orphan/disconnected
   warnings). **Fixed in Wave-2:** the walk now goes upstream
   (``to → from``). The golden 2-process chain yields scale 2.0/2.0 and
   total 13.0 with no orphan warnings (L2 + walk-regression tests below);
   Wave-1's truncated-total expectations were updated accordingly.

2. **Monte Carlo never sampled** — ``LCAService.run_monte_carlo``'s
   ``evaluate()`` re-ran the deterministic inventory and ignored the
   ``lca_uncertainty`` rows it loaded (identical samples, stdev 0.0).
   Distribution metadata **does** exist (``LCAUncertainty`` rows:
   ``owner_type`` ∈ {exchange, parameter, characterization_factor},
   ``distribution``, ``parameters`` — see ``models.py``/``uncertainty.py``),
   so Wave-2 implements real sampling: a sampled value replaces the owner's
   exchange amount / resolved parameter value / factor value per iteration,
   drawn from one run-seeded RNG in deterministic owner order.
   **Pinned semantics:** with no applicable valid uncertainty rows the
   result stays deterministic (stdev 0.0) — that is the absence of declared
   metadata, not a sampling failure. Declaring uncertainty is therefore an
   authoring act (insert an ``lca_uncertainty`` row), and the per-row
   ``seed`` field is intentionally not honoured: the run seed governs the
   stream (SSOT §51). Dependent parameters are not re-resolved per
   iteration (only exchange formulas re-evaluate under sampled inputs);
   sample input parameters.

3. **No production demo system** — Wave-1 built its demo in-test because
   there was no seeded one. ``ensure_seed_data`` now also seeds the golden
   chain on deterministic ids (``sys_demo``, FU 10 MJ, ``method_demo`` +
   one characterization factor + one exchange uncertainty), idempotently,
   flag-gated on ``enabled`` + ``persistence``, with an additive ``force``
   keyword that updates existing demo rows back to the golden values.

Also fixed in passing (same file, probe-verified): ``calculate()`` /
``_impact_once`` passed raw characterization-factor row dicts to
``impact.assess_impact``, whose accepted shapes are float /
``{location: value}`` / row-form — the row dicts iterated their string
fields as locations and raised ``ValueError`` on the first factor. LCIA via
the service now builds the row form (``_characterization_factors``).

Also fixed (found by the L5 workflow run): the workflow engine merges its
``ExecutionContext`` into ``lca.calculate`` kwargs, and ``calculate()``
persisted the whole request as the JSON ``configuration`` column — a
``TypeError`` on insert that failed the workflow. The persisted
configuration is now JSON-sanitised (``_json_safe``, dropped keys logged).

L5 workflow: ``templates/workflows/executable/lca/lca_sankey_epd.workflow.yaml``
composes calculate → generate_sankey → build_epd_report. It supplies the
EPD ``module_map`` explicitly in ``epd.py`` spec shape because the
``lca.build_epd_report`` node's built-in default map is list-shaped
(``{"A1-A3": ["climate_change"]}``) and ``epd.decompose_detailed`` rejects
it ("must be configured with a mapping, got list") — a node-wrapper defect
outside this wave's edit scope, pinned by the L5 test design (explicit map)
and reported as a finding.

Safety: tmp engines only, DB ports monkeypatched to the tmp engine, LCA
flags env-enabled per-test, no live LLM, no dev-DB writes, no commits.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, Session, create_engine, select

from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core import models as M
from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.service import (
    DEMO_METHOD_ID,
    DEMO_SYSTEM_ID,
    LCAService,
    ensure_seed_data,
)

_LCA_ENV = {
    "LIFE_CYCLE_ASSESSMENT__ENABLED": "1",
    "LIFE_CYCLE_ASSESSMENT__SCHEMA": "1",
    "LIFE_CYCLE_ASSESSMENT__PERSISTENCE": "1",
    "LIFE_CYCLE_ASSESSMENT__INVENTORY": "1",
    "LIFE_CYCLE_ASSESSMENT__IMPACT_ASSESSMENT": "1",
    "LIFE_CYCLE_ASSESSMENT__MONTE_CARLO": "1",
    "LIFE_CYCLE_ASSESSMENT__SENSITIVITY": "1",
}


def _make_engine(monkeypatch: pytest.MonkeyPatch):
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(bind=engine, tables=list(M.lca_table_objects()))
    return engine


@pytest.fixture()
def lca_tmp_engine(monkeypatch: pytest.MonkeyPatch):
    """Tmp engine + production seed (incl. demo system); ports pointed at it."""
    for key, value in _LCA_ENV.items():
        monkeypatch.setenv(key, value)

    engine = _make_engine(monkeypatch)
    seed_counts = ensure_seed_data(engine)
    assert seed_counts["impact_categories"] > 0, seed_counts
    assert seed_counts["units"] > 0, seed_counts
    assert seed_counts["demo_product_systems"] == 1, seed_counts

    import common_lib.modules.integration.adapters.database_adapter as adapter
    import common_lib.modules.integration.ports.data_storage.data_storage_port as dsp

    class _FakePort:
        def get_engine(self) -> Any:
            return engine

    monkeypatch.setattr(adapter, "get_db_port", lambda: _FakePort())
    monkeypatch.setattr(dsp, "get_data_storage_engine", lambda: engine)
    return engine


def _unit_ids(engine: Any) -> dict[str, str]:
    with Session(engine) as session:
        return {
            u.symbol: u.id
            for u in session.exec(select(M.LCAUnit)).all()
            if u.symbol in {"kg", "MJ"}
        }


def _climate_category_id(engine: Any) -> str:
    with Session(engine) as session:
        row = session.exec(
            select(M.LCAImpactCategory).where(
                M.LCAImpactCategory.code == "climate_change"
            )
        ).one()
        return row.id


# ──────────────────────────────────────────────────────────────────
# (3) Demo seed: idempotency, force, flag gate
# ──────────────────────────────────────────────────────────────────


class TestDemoSeed:
    def test_seed_replay_is_idempotent(self, lca_tmp_engine):
        counts = ensure_seed_data(lca_tmp_engine)
        for key in (
            "demo_flows",
            "demo_processes",
            "demo_exchanges",
            "demo_product_systems",
            "demo_links",
            "demo_impact_methods",
            "demo_characterization_factors",
            "demo_uncertainties",
        ):
            assert counts[key] == 0, (key, counts)

    def test_force_restores_tampered_demo_rows(self, lca_tmp_engine):
        with Session(lca_tmp_engine) as session:
            row = session.get(M.LCAExchange, "ex_demo_elec_co2")
            row.amount = 99.0
            session.add(row)
            session.commit()

        ensure_seed_data(lca_tmp_engine)  # no force: tamper stands
        with Session(lca_tmp_engine) as session:
            assert session.get(M.LCAExchange, "ex_demo_elec_co2").amount == 99.0

        ensure_seed_data(lca_tmp_engine, force=True)  # force: golden restored
        with Session(lca_tmp_engine) as session:
            assert session.get(M.LCAExchange, "ex_demo_elec_co2").amount == 4.0

    def test_demo_skipped_when_module_disabled(self, monkeypatch):
        """enabled=0 (persistence on): reference data seeds, demo does not."""
        for key, value in _LCA_ENV.items():
            monkeypatch.setenv(key, value)
        monkeypatch.setenv("LIFE_CYCLE_ASSESSMENT__ENABLED", "0")

        engine = _make_engine(monkeypatch)
        counts = ensure_seed_data(engine)
        assert counts["impact_categories"] > 0, counts
        assert counts["demo_product_systems"] == 0, counts
        assert counts["demo_flows"] == 0, counts
        with Session(engine) as session:
            assert session.get(M.LCAProductSystem, DEMO_SYSTEM_ID) is None


# ──────────────────────────────────────────────────────────────────
# (1)+(3) L2: calculate / contributions / LCIA on the demo seed,
#         incl. the walk-direction regression (upstream scale != 0)
# ──────────────────────────────────────────────────────────────────


class TestL2DemoCalculate:
    def test_calculate_golden_chain(self, lca_tmp_engine):
        result = LCAService().calculate({"product_system_id": DEMO_SYSTEM_ID})
        assert "error" not in result or result.get("calculation"), result
        inventory = result["inventory"]
        # Walk-direction regression: upstream supplier is loaded and scaled.
        assert inventory["process_scaling"] == {
            "proc_demo_elec": pytest.approx(2.0),
            "proc_demo_metal": pytest.approx(2.0),
        }
        assert inventory["process_scaling"]["proc_demo_metal"] != 0.0
        assert inventory["elementary_flows"] == {
            "flow_demo_co2": pytest.approx(10.0),
            "flow_demo_so2": pytest.approx(3.0),
        }
        assert inventory["product_flows"] == {"flow_demo_elec": pytest.approx(10.0)}
        assert inventory["total"] == pytest.approx(13.0)
        codes = {w["code"] for w in inventory["warnings"]}
        assert not ({"orphan_reference", "graph_disconnected"} & codes)

    def test_calculate_with_demo_impact_method(self, lca_tmp_engine):
        """LCIA via the service (row-form factors): climate = CO2 10.0 × 1.0."""
        result = LCAService().calculate(
            {"product_system_id": DEMO_SYSTEM_ID, "impact_method_id": DEMO_METHOD_ID}
        )
        impact = result["impact"]
        assert impact is not None, result
        climate_id = _climate_category_id(lca_tmp_engine)
        category = impact["categories"][climate_id]
        assert category["value"] == pytest.approx(10.0)
        assert category["covered_ratio"] == pytest.approx(10.0 / 13.0)

    def test_contributions_on_demo_seed(self, lca_tmp_engine):
        from common_lib.modules.app_builder.usecases.apps.life_cycle_assessment.core.nodes.analysis_nodes import (
            analyze_contributions,
        )

        result = analyze_contributions(DEMO_SYSTEM_ID)
        assert "error" not in result, result
        assert result["total"] == pytest.approx(13.0)
        by_key = {row["key"]: row for row in result["children"]}
        assert by_key["proc_demo_elec"]["value"] == pytest.approx(10.0)
        assert by_key["proc_demo_metal"]["value"] == pytest.approx(3.0)
        assert sum(row["share"] for row in result["children"]) == pytest.approx(1.0)


# ──────────────────────────────────────────────────────────────────
# (2) Monte Carlo: real sampling per owner type + stdev-0 pin
# ──────────────────────────────────────────────────────────────────


def _minimal_formula_system(engine: Any, *, with_uncertainty: bool) -> dict[str, str]:
    """One process; its CO2 exchange amount is a parameter formula.

    scale = 10/5 = 2.0, so total = 2*param + 2*SO2(1.0) = 2*param + 2.0.
    At param=4.0 the deterministic total is 10.0.
    """
    units = _unit_ids(engine)
    kg, mj = units["kg"], units["MJ"]
    svc = LCAService()

    param = svc.set_parameter(
        {
            "name": "wave2_co2_per_unit",
            "value": 4.0,
            "scope": "global",
            "is_input_parameter": True,
        }
    )
    assert param.get("id"), param

    f_out = svc.create_flow({"name": "wave2 f_out", "flow_type": "product"})
    co2 = svc.create_flow({"name": "wave2 CO2", "flow_type": "elementary"})
    so2 = svc.create_flow({"name": "wave2 SO2", "flow_type": "elementary"})
    proc = svc.create_process(
        {
            "name": "wave2 p_only",
            "reference_amount": 5.0,
            "product_flow_id": f_out["id"],
        }
    )
    for payload in (
        {
            "process_id": proc["id"],
            "flow_id": f_out["id"],
            "direction": "output",
            "amount": 5.0,
            "unit_id": mj,
            "is_reference": True,
        },
        {
            "process_id": proc["id"],
            "flow_id": co2["id"],
            "direction": "output",
            "amount": 4.0,
            "unit_id": kg,
            "amount_formula": "wave2_co2_per_unit",
            "parameter_refs": ["wave2_co2_per_unit"],
        },
        {
            "process_id": proc["id"],
            "flow_id": so2["id"],
            "direction": "output",
            "amount": 1.0,
            "unit_id": kg,
        },
    ):
        created = svc.create_exchange(payload)
        assert created.get("id"), created
    system = svc.create_product_system(
        {
            "name": "wave2 minimal system",
            "reference_process_id": proc["id"],
            "reference_flow_id": f_out["id"],
            "target_flow_id": f_out["id"],
            "target_amount": 10.0,
            "functional_unit_amount": 10.0,
            "functional_unit_id": mj,
        }
    )
    assert system.get("id"), system

    if with_uncertainty:
        with Session(engine) as session:
            session.add(
                M.LCAUncertainty(
                    id="unc_wave2_param",
                    distribution="normal",
                    parameters=[4.0, 1.0],
                    owner_type="parameter",
                    owner_id=param["id"],
                )
            )
            session.commit()
    return {"product_system_id": system["id"], "parameter_id": param["id"]}


class TestMonteCarloSampling:
    def test_exchange_owner_sampling_on_demo_seed(self, lca_tmp_engine):
        """Seeded unc_demo_elec_co2 normal(4,1) on the p_elec CO2 exchange."""
        svc = LCAService()
        first = svc.run_monte_carlo(DEMO_SYSTEM_ID, n_iterations=200, seed=42)
        second = svc.run_monte_carlo(DEMO_SYSTEM_ID, n_iterations=200, seed=42)
        other_seed = svc.run_monte_carlo(DEMO_SYSTEM_ID, n_iterations=200, seed=7)

        assert first == second  # same seed -> identical samples (SSOT §51)
        assert first["samples"] != other_seed["samples"]
        total = first["statistics"]["total"]
        assert total["stdev"] > 0.5  # real sampling: scale 2.0 x sd 1.0 ~ 2
        assert total["mean"] == pytest.approx(13.0, abs=0.75)

    def test_parameter_owner_sampling(self, lca_tmp_engine):
        ids = _minimal_formula_system(lca_tmp_engine, with_uncertainty=True)
        svc = LCAService()
        result = svc.run_monte_carlo(
            ids["product_system_id"], n_iterations=100, seed=42
        )
        total = result["statistics"]["total"]
        assert total["stdev"] > 0.5
        assert total["mean"] == pytest.approx(10.0, abs=1.0)

        again = svc.run_monte_carlo(ids["product_system_id"], n_iterations=100, seed=42)
        assert result == again

    def test_characterization_factor_owner_sampling(self, lca_tmp_engine):
        with Session(lca_tmp_engine) as session:
            session.add(
                M.LCAUncertainty(
                    id="unc_wave2_cf",
                    distribution="normal",
                    parameters=[1.0, 0.2],
                    owner_type="characterization_factor",
                    owner_id="cf_demo_co2_climate",
                )
            )
            session.commit()
        result = LCAService().run_monte_carlo(
            DEMO_SYSTEM_ID, n_iterations=100, seed=42, impact_method_id=DEMO_METHOD_ID
        )
        climate_id = _climate_category_id(lca_tmp_engine)
        category_stats = result["statistics"][f"category:{climate_id}"]
        assert category_stats["stdev"] > 0.05
        assert result["statistics"]["total"]["stdev"] > 0.5

    def test_no_distribution_rows_stays_deterministic(self, lca_tmp_engine):
        """Pin: no applicable uncertainty rows -> deterministic stdev 0.0.

        This is the documented absence-of-metadata behaviour (authoring an
        ``lca_uncertainty`` row is what declares sampling intent); it is not
        a ticket that sampling is unimplemented — the three tests above
        prove sampling is real when rows exist.
        """
        ids = _minimal_formula_system(lca_tmp_engine, with_uncertainty=False)
        result = LCAService().run_monte_carlo(
            ids["product_system_id"], n_iterations=10, seed=42
        )
        total = result["statistics"]["total"]
        assert total["mean"] == pytest.approx(10.0)
        assert total["stdev"] == 0.0
        assert all(
            sample["total"] == pytest.approx(10.0) for sample in result["samples"]
        )


# ──────────────────────────────────────────────────────────────────
# (4) L5: lca_sankey_epd workflow — sankey mass balance + EPD artefact
# ──────────────────────────────────────────────────────────────────


class TestL5SankeyEpdWorkflow:
    def test_workflow_composes_calculate_sankey_epd(self, lca_tmp_engine):
        from common_lib.modules.workflows.service import WorkflowService
        from common_lib.modules.workflows.standard.registry.workflow_registry import (
            WorkflowRegistry,
        )

        workflow = WorkflowRegistry().get_workflow("lca_sankey_epd")
        assert workflow is not None, "lca_sankey_epd not discovered by WorkflowRegistry"
        assert workflow.get("category") == "LCA"
        node_types = [n.get("type") for n in workflow.get("nodes", [])]
        assert "lca.calculate" in node_types
        assert "lca.generate_sankey" in node_types
        assert "lca.build_epd_report" in node_types
        edge_pairs = {(e.get("from"), e.get("to")) for e in workflow.get("edges", [])}
        assert ("calculate", "generate_sankey") in edge_pairs
        assert ("generate_sankey", "build_epd_report") in edge_pairs

        # EPD input derived from a real LCIA run on the demo seed:
        # climate_change category code -> characterized value (10.0).
        calculated = LCAService().calculate(
            {"product_system_id": DEMO_SYSTEM_ID, "impact_method_id": DEMO_METHOD_ID}
        )
        climate_id = _climate_category_id(lca_tmp_engine)
        impact_value = calculated["impact"]["categories"][climate_id]["value"]
        assert impact_value == pytest.approx(10.0)

        exec_nodes = [
            n
            for n in workflow["nodes"]
            if n.get("type") not in ("workflow.input", "workflow.output")
        ]
        exec_edges = [
            e
            for e in workflow.get("edges", [])
            if not str(e.get("from", "")).startswith("wf_in_")
            and not str(e.get("to", "")).startswith("wf_out_")
        ]

        async def _collect() -> list[dict[str, Any]]:
            service = WorkflowService()
            stream = await service.run_workflow_stream(
                nodes=exec_nodes,
                edges=exec_edges,
                inputs={
                    "product_system_id": DEMO_SYSTEM_ID,
                    "impact_method_id": DEMO_METHOD_ID,
                    "calculate_request": {
                        "product_system_id": DEMO_SYSTEM_ID,
                        "impact_method_id": DEMO_METHOD_ID,
                    },
                    "impact_result": {"climate_change": impact_value},
                    "epd_module_map": {
                        "A1-A3": {"flow_categories": ["climate_change"]}
                    },
                },
                workflow_id="wave2_lca_sankey_epd",
                name="Wave2 LCA Sankey+EPD",
            )
            return [event async for event in stream]

        events = asyncio.run(_collect())
        event_types = [e.get("event_type") for e in events]
        assert "workflow.completed" in event_types, event_types
        assert "workflow.failed" not in event_types, event_types

        outputs = [
            e.get("tool_outputs") or (e.get("metadata") or {}).get("tool_outputs")
            for e in events
            if e.get("event_type") == "tool.execution.completed"
        ]
        outputs = [o for o in outputs if isinstance(o, dict)]

        calc_out = next(o for o in outputs if "inventory" in o)
        assert calc_out["inventory"]["total"] == pytest.approx(13.0)

        sankey = next(o for o in outputs if "mass_balance" in o)
        assert "error" not in sankey, sankey
        assert sankey["mass_balance"]["conserved"] is True
        assert sankey["mass_balance"]["edge_abs_total"] == pytest.approx(13.0)
        # nodes == edges mass: each side's node values reconcile to the
        # elementary total, and edge values sum (abs) to the same mass.
        assert sum(abs(e["value"]) for e in sankey["edges"]) == pytest.approx(13.0)
        flow_side = sum(
            n["value"] for n in sankey["nodes"] if n["id"].startswith("flow:")
        )
        agg_side = sum(
            n["value"] for n in sankey["nodes"] if n["id"].startswith("agg:")
        )
        assert flow_side == pytest.approx(13.0)
        assert agg_side == pytest.approx(13.0)
        assert sankey["mass_balance"]["elementary_flows_abs_total"] == pytest.approx(
            13.0
        )

        epd = next(o for o in outputs if "modules" in o)
        assert "error" not in epd, epd
        assert epd["modules"]["A1-A3"]["climate_change"] == pytest.approx(10.0)
        assert epd["total"] == pytest.approx(10.0)
        assert epd["unmatched"] == []
