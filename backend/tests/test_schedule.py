"""The schedule simulator and the mitigation planner."""

from dataclasses import replace
from datetime import date
from itertools import product

import numpy as np
import pytest

from ml import mitigation, schedule
from ml.schedule import Activity, RiskEvent, ShipmentState

STRIKE = RiskEvent("cluster:strike", "logistics", "Logistics risk", 0.6, 20.0)


def state(**overrides):
    base = dict(
        shipment_id="T-1", supplier_code="A", as_of=date(2026, 1, 1),
        needed_on=date(2026, 4, 11), forecast_on=date(2026, 4, 1),
        delay_cost_per_day=10_000.0, mode="ocean", value_usd=1e6, weight_kg=20_000.0,
        activities=(
            Activity(2, "Manufacturing complete", "manufacturing", 50, 0.14),
            Activity(4, "Dispatched", "dispatch", 10, 0.25),
            Activity(5, "Arrived", "transit", 30, 0.12),
        ),
        p_slip=0.1, slip_mu=2.0, slip_sigma=0.8, events=(),
    )
    return ShipmentState(**{**base, **overrides})


def mean_late(s, **kwargs):
    return np.clip(schedule.simulate_days_late(s, **kwargs), 0, None).mean()


def test_without_uncertainty_the_simulation_is_the_plan():
    s = state(p_slip=0.0, activities=tuple(
        replace(a, sigma=0.0) for a in state().activities))
    assert set(schedule.simulate_days_late(s)) == {-10.0}


def test_simulation_is_reproducible():
    assert np.array_equal(schedule.simulate_days_late(state()),
                          schedule.simulate_days_late(state()))


def test_an_event_adds_its_expected_impact():
    quiet = schedule.simulate_days_late(state(), draws=40_000)
    struck = schedule.simulate_days_late(state(events=(STRIKE,)), draws=40_000)
    # Triangular(0.4, 0.9, 1.9) has mean 1.0667.
    assert (struck - quiet).mean() == pytest.approx(0.6 * 20 * 1.0667, rel=0.03)


def test_a_shared_event_hits_the_cluster_together():
    certain = dict(p_slip=0.0, activities=(Activity(5, "Arrived", "transit", 30, 0.0),))
    a = schedule.simulate_days_late(state(events=(STRIKE,), **certain))
    b = schedule.simulate_days_late(state(shipment_id="T-2", events=(STRIKE,), **certain))
    own = replace(STRIKE, key="finding:T-3:logistics")
    c = schedule.simulate_days_late(state(shipment_id="T-3", events=(own,), **certain))
    assert np.corrcoef(a, b)[0, 1] == pytest.approx(1.0)
    assert abs(np.corrcoef(a, c)[0, 1]) < 0.05


def test_one_supplier_ties_its_shipments_together():
    same = np.corrcoef(schedule.simulate_days_late(state(p_slip=0.0)),
                       schedule.simulate_days_late(state(shipment_id="T-2", p_slip=0.0)))[0, 1]
    other = np.corrcoef(
        schedule.simulate_days_late(state(p_slip=0.0)),
        schedule.simulate_days_late(state(shipment_id="T-2", supplier_code="B", p_slip=0.0)),
    )[0, 1]
    assert same > 0.25 and abs(other) < 0.05


def test_summary_and_histogram_agree():
    s = state(events=(STRIKE,))
    days_late = schedule.simulate_days_late(s)
    summary = schedule.summarise(s, days_late)
    bars = schedule.histogram(s, days_late)
    assert summary["p50_on"] <= summary["p80_on"] <= summary["p95_on"]
    assert summary["expected_cost"] == pytest.approx(
        summary["expected_days_late"] * 10_000, rel=0.01)
    assert sum(b["share"] for b in bars) == pytest.approx(1.0, abs=0.01)
    assert sum(b["share"] for b in bars if b["late"]) == pytest.approx(summary["p_miss"], abs=0.01)


def test_drivers_rank_the_real_cause_first():
    ranked = schedule.drivers(state(events=(replace(STRIKE, probability=0.95),)))
    assert ranked[0]["key"] == "cluster:strike"
    assert all(d["days"] > 0 for d in ranked)


def test_immaterial_findings_are_discounted():
    finding = {"shipment_id": "T-1", "risk_domain": "logistics", "severity": 50,
               "confidence": 80, "is_material": 1}
    material = schedule.event_from_finding(finding)
    minor = schedule.event_from_finding({**finding, "is_material": 0})
    assert material.probability == 0.8 and material.impact_days == 14.0
    assert minor.probability == pytest.approx(0.24)


# -- mitigation -------------------------------------------------------------


def test_only_applicable_actions_are_offered():
    keys = {o["key"] for o in mitigation.compare(state())["options"]}
    assert "reroute" not in keys                      # no port event to avoid
    assert "air_charter" in keys
    heavy = {o["key"] for o in mitigation.compare(state(weight_kg=90_000.0))["options"]}
    assert "air_charter" not in heavy
    shipped = state(activities=(Activity(6, "Delivered", "delivery", 5, 0.15),))
    assert {o["key"] for o in mitigation.compare(shipped)["options"]} == {"site_bridge"}


def test_rerouting_pays_when_a_strike_is_likely():
    result = mitigation.compare(state(events=(replace(STRIKE, probability=0.9),)))
    reroute = next(o for o in result["options"] if o["key"] == "reroute")
    assert reroute["p_miss"] < result["baseline"]["p_miss"]
    assert reroute["saving"] > 0
    assert reroute["net_benefit"] == pytest.approx(reroute["saving"] - reroute["cost"], abs=0.02)


def option(key, cost, saving):
    return {"key": key, "label": key, "cost": cost, "saving": saving,
            "net_benefit": saving - cost, "p_miss": 0.1, "expected_days_late": 1.0}


def test_the_plan_is_optimal():
    """Checked against brute force over every combination."""
    rng = np.random.default_rng(3)
    comparisons = [
        {"shipment_id": f"S{i}", "options": [
            option(f"o{j}", float(rng.integers(10, 60)), float(rng.integers(5, 120)))
            for j in range(3)]}
        for i in range(5)
    ]
    for budget in (0, 40, 90, 150, 400):
        plan = mitigation.optimise(comparisons, budget)
        best = max(
            sum(o["net_benefit"] for o in combo if o)
            for combo in product(*[[None, *c["options"]] for c in comparisons])
            if sum(o["cost"] for o in combo if o) <= budget
        )
        assert plan["net_benefit"] == pytest.approx(best)
        assert plan["cost"] <= budget
        assert len({a["shipment_id"] for a in plan["actions"]}) == len(plan["actions"])


def test_more_budget_never_hurts():
    comparisons = [mitigation.compare(state(shipment_id=f"T-{i}", events=(STRIKE,)))
                   for i in range(4)]
    benefits = [p["net_benefit"] for p in mitigation.frontier(comparisons)]
    assert benefits == sorted(benefits)
