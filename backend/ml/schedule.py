"""Monte Carlo simulation of what is left of a shipment's schedule.

A shipment's delivery date is the sum of the activities still to be finished,
the risk events that may hit it, and the final delivery slip learned by the
delay model. Each is drawn thousands of times to get a distribution instead of
a single date.

Two kinds of dependence matter for a portfolio and are modelled explicitly:

  * Activities at the same supplier share a common factor, so a factory having
    a bad quarter is late on everything, not on one item.
  * Findings Keel has clustered to one root cause share a single draw, so a
    port strike either happens to every shipment in the cluster or to none.

Random numbers are drawn from named streams. The same shipment sees the same
luck with and without a mitigation, so differences between two simulations are
caused by the change and not by sampling noise.
"""

import zlib
from dataclasses import dataclass, field, replace
from datetime import date, timedelta
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

import numpy as np

DEFAULT_DRAWS = 10_000
SEED = 20260101

# Standard deviation of log(actual / remaining) per activity. Judgement-based:
# there is no public dataset of milestone overruns for engineered equipment.
ACTIVITY_SIGMA = {
    "engineering": 0.18,
    "manufacturing": 0.14,
    "testing": 0.22,
    "dispatch": 0.25,
    "transit": 0.12,
    "delivery": 0.15,
}
# Remaining work overruns slightly more often than it underruns.
OVERRUN_BIAS = 0.02
# Share of overrun variance explained by the supplier's common factor.
SUPPLIER_CORRELATION = 0.35

# Days lost when an event of severity 100 materialises.
EVENT_IMPACT_DAYS = {"logistics": 28.0, "political": 30.0, "tariff": 10.0}
# A finding judged immaterial is still allowed a small chance of biting.
IMMATERIAL_DISCOUNT = 0.3

ACTIVITY_LABELS = {
    "engineering": "Engineering overrun",
    "manufacturing": "Manufacturing overrun",
    "testing": "Factory test overrun",
    "dispatch": "Packing and dispatch overrun",
    "transit": "Transit time variation",
    "delivery": "Site delivery variation",
}


@dataclass(frozen=True)
class Activity:
    seq: int
    name: str
    kind: str
    days: float
    sigma: float


@dataclass(frozen=True)
class RiskEvent:
    key: str            # shared by every shipment in the same cluster
    domain: str
    label: str
    probability: float
    impact_days: float


@dataclass(frozen=True)
class ShipmentState:
    shipment_id: str
    supplier_code: str
    as_of: date
    needed_on: date
    forecast_on: date
    delay_cost_per_day: float
    mode: str
    value_usd: float
    weight_kg: float
    activities: Tuple[Activity, ...]
    p_slip: float
    slip_mu: float
    slip_sigma: float
    events: Tuple[RiskEvent, ...] = field(default_factory=tuple)

    @property
    def days_to_need(self) -> int:
        return (self.needed_on - self.as_of).days


def event_from_finding(finding: Dict[str, Any], cluster: Optional[str] = None) -> RiskEvent:
    """Reads a finding as a possible future event."""
    probability = finding["confidence"] / 100.0
    if not finding["is_material"]:
        probability *= IMMATERIAL_DISCOUNT
    return RiskEvent(
        key=cluster or f"finding:{finding['shipment_id']}:{finding['risk_domain']}",
        domain=finding["risk_domain"],
        label=f"{finding['risk_domain'].capitalize()} risk",
        probability=round(probability, 4),
        impact_days=round(
            EVENT_IMPACT_DAYS[finding["risk_domain"]] * finding["severity"] / 100.0, 2),
    )


def _stream(name: str) -> np.random.Generator:
    return np.random.default_rng([SEED, zlib.crc32(name.encode())])


def simulate_days_late(
    state: ShipmentState,
    draws: int = DEFAULT_DRAWS,
    without: FrozenSet[str] = frozenset(),
) -> np.ndarray:
    """Signed days between simulated delivery and the need date.

    Args:
        without: Sources of delay to switch off: activity kinds, event keys, or
            "slip". Used to attribute risk to its causes.
    """
    total = np.zeros(draws)
    supplier_factor = _stream(f"supplier:{state.supplier_code}").standard_normal(draws)
    shared = np.sqrt(SUPPLIER_CORRELATION)
    own = np.sqrt(1 - SUPPLIER_CORRELATION)

    for activity in state.activities:
        if activity.kind in without or activity.sigma == 0:
            total += activity.days
            continue
        noise = _stream(f"{state.shipment_id}:{activity.seq}").standard_normal(draws)
        z = shared * supplier_factor + own * noise
        total += activity.days * np.exp(OVERRUN_BIAS + activity.sigma * z)

    for event in state.events:
        if event.key in without:
            continue
        rng = _stream(event.key)
        happens = rng.random(draws) < event.probability
        # Triangular around the expected impact, skewed to the long side.
        size = rng.triangular(0.4, 0.9, 1.9, draws)
        total += happens * size * event.impact_days

    if "slip" not in without and state.p_slip > 0:
        rng = _stream(f"{state.shipment_id}:slip")
        slips = rng.random(draws) < state.p_slip
        days = np.expm1(state.slip_mu + state.slip_sigma * rng.standard_normal(draws))
        # Cap the log-normal tail at the longest delay in the training data.
        total += slips * np.clip(days, 0, 192)

    return total - state.days_to_need


def summarise(state: ShipmentState, days_late: np.ndarray) -> Dict[str, Any]:
    """The numbers a planner needs from one simulation."""
    lateness = np.clip(days_late, 0, None)
    cost = lateness * state.delay_cost_per_day
    p50, p80, p95 = np.percentile(days_late, [50, 80, 95])
    tail = cost[cost >= np.percentile(cost, 95)]

    def on(offset: float) -> str:
        return (state.needed_on + timedelta(days=int(np.ceil(offset)))).isoformat()

    return {
        "shipment_id": state.shipment_id,
        "as_of": state.as_of.isoformat(),
        "needed_on": state.needed_on.isoformat(),
        "forecast_on": state.forecast_on.isoformat(),
        "variance_days": (state.forecast_on - state.needed_on).days,
        "p_miss": round(float((days_late > 0).mean()), 4),
        "p_slip": round(float(state.p_slip), 4),
        "p50_on": on(p50),
        "p80_on": on(p80),
        "p95_on": on(p95),
        "expected_days_late": round(float(lateness.mean()), 2),
        "expected_cost": round(float(cost.mean()), 2),
        "tail_cost": round(float(tail.mean()), 2),
        "delay_cost_per_day": state.delay_cost_per_day,
    }


def histogram(state: ShipmentState, days_late: np.ndarray, bins: int = 28) -> List[Dict[str, Any]]:
    """Share of simulated deliveries per window of whole days."""
    low, high = np.floor(np.percentile(days_late, [0.5, 99.5]))
    width = max(1, int(np.ceil((high - low + 1) / bins)))
    # Align bins to the need date so no bin mixes on-time and late outcomes.
    start = int(np.floor(low / width) * width)
    edges = np.arange(start, high + width + 1, width) + 1e-9
    counts, _ = np.histogram(np.clip(days_late, edges[0], edges[-1] - 1e-6), edges)
    return [
        {
            "from": (state.needed_on + timedelta(days=int(round(edge)))).isoformat(),
            "offset": int(round(edge)),
            "days": width,
            "share": round(float(count / len(days_late)), 4),
            "late": bool(round(edge) >= 0),
        }
        for edge, count in zip(edges[:-1], counts, strict=True)
    ]


def drivers(state: ShipmentState, draws: int = DEFAULT_DRAWS) -> List[Dict[str, Any]]:
    """How many expected days late each cause is responsible for.

    Each cause is switched off in turn, holding all other luck fixed. Causes
    interact, so the parts do not have to add up to the whole.
    """
    def expected(without: FrozenSet[str]) -> float:
        return float(np.clip(simulate_days_late(state, draws, without), 0, None).mean())

    full = expected(frozenset())
    sources = [(k, ACTIVITY_LABELS[k]) for k in dict.fromkeys(a.kind for a in state.activities)]
    sources += [(e.key, e.label) for e in state.events]
    sources.append(("slip", "Late delivery pattern learned from history"))

    out = [
        {"key": key, "label": label, "days": round(full - expected(frozenset([key])), 2)}
        for key, label in sources
    ]
    gap = max((state.forecast_on - state.needed_on).days, 0)
    if gap:
        out.append({"key": "plan", "label": "Already forecast past the need date", "days": gap})
    return sorted((d for d in out if d["days"] >= 0.05), key=lambda d: -d["days"])


def with_changes(state: ShipmentState, **changes: Any) -> ShipmentState:
    return replace(state, **changes)
