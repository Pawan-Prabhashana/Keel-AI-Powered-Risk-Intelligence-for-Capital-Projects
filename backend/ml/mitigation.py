"""Mitigation options, their simulated effect, and the best use of a budget."""

from dataclasses import dataclass, replace
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

import numpy as np
from scipy.optimize import LinearConstraint, milp

from ml.schedule import DEFAULT_DRAWS, ShipmentState, simulate_days_late

CHARTER_MAX_KG = 60_000

# Costs and effects are planning assumptions, stated here in one place so they
# can be challenged and replaced with quotes.
ASSUMPTIONS = {
    "air_charter": "Transit in 15% of the time (at least 3 days), 80% less exposure to port "
                   "events. USD 6.50 per kg plus USD 40,000. Up to 60 tonnes.",
    "reroute": "4 extra days at sea, 85% less exposure to port events. USD 18,000 plus 1% of "
               "order value.",
    "expedite_factory": "Second shift takes 20% off the remaining manufacturing and testing. "
                        "3.5% of order value.",
    "resident_inspector": "An expeditor on the factory floor: 40% less variation in "
                          "manufacturing and testing, 25% lower chance of a late handover. "
                          "USD 1,800 per day for up to 60 days.",
    "site_bridge": "Rented temporary equipment covers 55% of the cost of each late day. "
                   "USD 12,000 plus five days of delay cost.",
}


@dataclass(frozen=True)
class Option:
    key: str
    label: str
    cost: float
    state: ShipmentState


def _scale(state: ShipmentState, kinds: Sequence[str], days: float = 1.0,
           sigma: float = 1.0) -> Tuple:
    return tuple(
        replace(a, days=a.days * days, sigma=a.sigma * sigma) if a.kind in kinds else a
        for a in state.activities
    )


def _damp_logistics(state: ShipmentState, factor: float) -> Tuple:
    # Changing the probability but keeping the key keeps the same random draw.
    return tuple(
        replace(e, probability=e.probability * factor) if e.domain == "logistics" else e
        for e in state.events
    )


def _remaining(state: ShipmentState, *kinds: str) -> float:
    return sum(a.days for a in state.activities if a.kind in kinds)


def _air_charter(s: ShipmentState) -> Optional[Option]:
    transit = _remaining(s, "transit")
    if s.mode not in ("ocean", "road") or s.weight_kg > CHARTER_MAX_KG or transit < 8:
        return None
    factor = max(3.0, 0.15 * transit) / transit
    return Option("air_charter", "Switch to air charter", 6.5 * s.weight_kg + 40_000, replace(
        s, mode="air_charter", activities=_scale(s, ["transit"], days=factor),
        events=_damp_logistics(s, 0.2)))


def _reroute(s: ShipmentState) -> Optional[Option]:
    exposed = any(e.domain == "logistics" for e in s.events)
    if s.mode != "ocean" or not exposed or not _remaining(s, "dispatch"):
        return None
    activities = tuple(
        replace(a, days=a.days + 4) if a.kind == "transit" else a for a in s.activities)
    return Option("reroute", "Reroute through another port", 18_000 + 0.01 * s.value_usd, replace(
        s, activities=activities, events=_damp_logistics(s, 0.15)))


def _expedite_factory(s: ShipmentState) -> Optional[Option]:
    if _remaining(s, "manufacturing", "testing") < 14:
        return None
    return Option("expedite_factory", "Pay for a second factory shift", 0.035 * s.value_usd,
                  replace(s, activities=_scale(s, ["manufacturing", "testing"], days=0.8)))


def _resident_inspector(s: ShipmentState) -> Optional[Option]:
    days = _remaining(s, "manufacturing", "testing")
    if days < 14:
        return None
    return Option("resident_inspector", "Place an expeditor at the supplier",
                  1_800 * min(days, 60), replace(
                      s, activities=_scale(s, ["manufacturing", "testing"], sigma=0.6),
                      p_slip=s.p_slip * 0.75))


def _site_bridge(s: ShipmentState) -> Optional[Option]:
    return Option("site_bridge", "Rent temporary equipment on site",
                  12_000 + 5 * s.delay_cost_per_day,
                  replace(s, delay_cost_per_day=s.delay_cost_per_day * 0.45))


BUILDERS: List[Callable[[ShipmentState], Optional[Option]]] = [
    _air_charter, _reroute, _expedite_factory, _resident_inspector, _site_bridge,
]


def _outcome(state: ShipmentState, draws: int) -> Dict[str, float]:
    days_late = simulate_days_late(state, draws)
    lateness = np.clip(days_late, 0, None)
    return {
        "p_miss": round(float((days_late > 0).mean()), 4),
        "expected_days_late": round(float(lateness.mean()), 2),
        "expected_cost": round(float(lateness.mean() * state.delay_cost_per_day), 2),
    }


def compare(state: ShipmentState, draws: int = DEFAULT_DRAWS) -> Dict[str, Any]:
    """Every applicable action for one shipment, best net benefit first."""
    baseline = _outcome(state, draws)
    options = []
    for build in BUILDERS:
        option = build(state)
        if option is None:
            continue
        outcome = _outcome(option.state, draws)
        saving = baseline["expected_cost"] - outcome["expected_cost"]
        options.append({
            "key": option.key,
            "label": option.label,
            "assumption": ASSUMPTIONS[option.key],
            "cost": round(option.cost, 2),
            "saving": round(saving, 2),
            "net_benefit": round(saving - option.cost, 2),
            **outcome,
        })
    options.sort(key=lambda o: -o["net_benefit"])
    return {"shipment_id": state.shipment_id, "baseline": baseline, "options": options}


def optimise(comparisons: Sequence[Dict[str, Any]], budget: float) -> Dict[str, Any]:
    """Picks at most one action per shipment to maximise net benefit in budget.

    A multiple-choice knapsack, solved exactly as a mixed-integer programme.
    """
    candidates = [
        (c["shipment_id"], option)
        for c in comparisons for option in c["options"] if option["net_benefit"] > 0
    ]
    chosen: List[Tuple[str, Dict[str, Any]]] = []
    if candidates and budget > 0:
        shipments = list(dict.fromkeys(shipment for shipment, _ in candidates))
        one_each = np.array([
            [1.0 if owner == shipment else 0.0 for owner, _ in candidates]
            for shipment in shipments
        ])
        costs = np.array([option["cost"] for _, option in candidates])
        result = milp(
            c=-np.array([option["net_benefit"] for _, option in candidates]),
            integrality=np.ones(len(candidates)),
            bounds=(0, 1),
            constraints=[
                LinearConstraint(one_each, ub=np.ones(len(shipments))),
                LinearConstraint(costs[None, :], ub=[budget]),
            ],
        )
        if result.success:
            chosen = [c for c, pick in zip(candidates, result.x, strict=True) if pick > 0.5]

    actions = [
        {"shipment_id": shipment, **{k: option[k] for k in (
            "key", "label", "cost", "saving", "net_benefit", "p_miss", "expected_days_late")}}
        for shipment, option in chosen
    ]
    return {
        "budget": round(budget, 2),
        "cost": round(sum(a["cost"] for a in actions), 2),
        "expected_saving": round(sum(a["saving"] for a in actions), 2),
        "net_benefit": round(sum(a["net_benefit"] for a in actions), 2),
        "actions": sorted(actions, key=lambda a: -a["net_benefit"]),
    }


def frontier(comparisons: Sequence[Dict[str, Any]], points: int = 14) -> List[Dict[str, float]]:
    """Best achievable saving at increasing budgets."""
    unlimited = optimise(comparisons, float("1e12"))
    top = unlimited["cost"] * 1.1
    if top <= 0:
        return []
    out = []
    for budget in np.linspace(0, top, points):
        plan = optimise(comparisons, float(budget))
        out.append({"budget": round(float(budget), 2), "cost": plan["cost"],
                    "expected_saving": plan["expected_saving"],
                    "net_benefit": plan["net_benefit"]})
    return out
