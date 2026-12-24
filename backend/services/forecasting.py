"""Builds each shipment's current state and simulates its delivery."""

import threading
from collections import defaultdict
from datetime import UTC, date, datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

from ml import mitigation, predictor, schedule
from ml.features import LABELS
from repositories import CorrelationRepo, FindingsRepo, ForecastRepo, PortfolioRepo
from repositories.feedback_repo import FeedbackRepo

Row = Dict[str, Any]


def today() -> str:
    return datetime.now(UTC).date().isoformat()


def _set_aside(review: Optional[Row]) -> bool:
    """True when a human said the finding does not threaten the delivery."""
    return bool(review) and (
        review["decision"] == "dismissed"
        or (review["decision"] == "overridden" and review["corrected_is_material"] == 0)
    )


class ForecastService:
    """Answers "when will it arrive, what is driving that, what can we do"."""

    # Simulating the portfolio takes about a second, so results are reused
    # until the day or the underlying data changes.
    _cache: Dict[Tuple, Any] = {}
    _lock = threading.Lock()

    def __init__(self, db_path: str):
        self.db_path = str(db_path)
        self.portfolio = PortfolioRepo(self.db_path)
        self.findings = FindingsRepo(self.db_path)
        self.feedback = FeedbackRepo(self.db_path)
        self.correlations = CorrelationRepo(self.db_path)
        self.forecasts = ForecastRepo(self.db_path)

    # -- state --------------------------------------------------------------

    def _events(self, run_id: Optional[int]) -> Dict[str, List[schedule.RiskEvent]]:
        """Open web findings per shipment, read as possible future events."""
        clusters: Dict[int, str] = {}
        latest = run_id or self.correlations.latest_run_id()
        if latest:
            # Most shipments first, so a finding in two groups follows the larger.
            groups = sorted(self.correlations.list_groups_for_run(latest),
                            key=lambda g: -g["shipment_count"])
            for group in groups:
                for member in self.correlations.list_members(group["id"]):
                    clusters.setdefault(
                        member["finding_id"], f"cluster:{group['cause_type']}:"
                                              f"{group['cause_label']}")

        events: Dict[str, List[schedule.RiskEvent]] = defaultdict(list)
        for finding in self.findings.list_current(run_id=run_id):
            if finding["risk_domain"] not in schedule.EVENT_IMPACT_DAYS:
                continue
            if finding["status"] == "auto_resolved":
                continue
            if _set_aside(self.feedback.latest_for_finding(finding["id"])):
                continue
            events[finding["shipment_id"]].append(
                schedule.event_from_finding(finding, clusters.get(finding["id"])))
        return events

    def _build_states(self, as_of: str, run_id: Optional[int]) -> Dict[str, Dict[str, Any]]:
        moment = date.fromisoformat(as_of)
        milestones: Dict[str, List[Row]] = defaultdict(list)
        for milestone in self.portfolio.milestones(as_of=as_of):
            milestones[milestone["shipment_id"]].append(milestone)

        rows = [
            row for row in self.portfolio.shipments()
            if row["ordered_on"] <= as_of
            and milestones[row["id"]] and not milestones[row["id"]][-1]["actual_on"]
        ]
        predictions = predictor.predict(rows, self.portfolio.delivery_history(), as_of)
        events = self._events(run_id)

        out = {}
        for row, prediction in zip(rows, predictions, strict=True):
            steps = milestones[row["id"]]
            activities, previous = [], moment
            for step in steps:
                if step["actual_on"]:
                    continue
                finish = date.fromisoformat(step["forecast_on"])
                # An overdue step is not done, so it needs at least one more day.
                floor = 1 if finish <= moment else 0
                days = max((finish - previous).days, floor)
                activities.append(schedule.Activity(
                    step["seq"], step["name"], step["kind"], float(days),
                    schedule.ACTIVITY_SIGMA[step["kind"]]))
                previous = max(finish, previous)
            state = schedule.ShipmentState(
                shipment_id=row["id"],
                supplier_code=row["supplier_code"],
                as_of=moment,
                needed_on=date.fromisoformat(row["needed_on"]),
                forecast_on=max(date.fromisoformat(steps[-1]["forecast_on"]), moment),
                delay_cost_per_day=row["delay_cost_per_day"],
                mode=row["mode"],
                value_usd=row["value_usd"],
                weight_kg=row["weight_kg"],
                activities=tuple(activities),
                p_slip=prediction["p_late"],
                slip_mu=prediction["slip_mu"],
                slip_sigma=prediction["slip_sigma"],
                events=tuple(events.get(row["id"], ())),
            )
            out[row["id"]] = {
                "shipment": row, "milestones": steps, "prediction": prediction, "state": state,
            }
        return out

    # -- caching ------------------------------------------------------------

    def _fingerprint(self) -> Tuple:
        return tuple(self.findings._fetch_one("""
            SELECT (SELECT COALESCE(MAX(id), 0) FROM finding_history) AS findings,
                   (SELECT COALESCE(MAX(id), 0) FROM human_feedback) AS feedback,
                   (SELECT COALESCE(MAX(id), 0) FROM correlation_group) AS groups,
                   (SELECT COALESCE(MAX(id), 0) FROM milestone_forecast) AS forecasts,
                   (SELECT COUNT(*) FROM shipment_milestone WHERE actual_on IS NOT NULL) AS done,
                   (SELECT COUNT(*) FROM shipment) AS shipments,
                   (SELECT COUNT(*) FROM supplier_delivery) AS deliveries
        """).values())

    def _cached(self, name: str, build, *args) -> Any:
        key = (self.db_path, today(), self._fingerprint(), name, args)
        with self._lock:
            if key in self._cache:
                return self._cache[key]
        value = build()
        with self._lock:
            # Anything built for an older state of this database is stale.
            for old in [k for k in self._cache if k[0] == key[0] and k[1:3] != key[1:3]]:
                del self._cache[old]
            self._cache[key] = value
        return value

    # -- reads --------------------------------------------------------------

    def states(self, as_of: Optional[str] = None,
               run_id: Optional[int] = None) -> Dict[str, Dict[str, Any]]:
        as_of = as_of or today()
        return self._cached("states", lambda: self._build_states(as_of, run_id), as_of, run_id)

    def summaries(self, as_of: Optional[str] = None,
                  run_id: Optional[int] = None) -> Dict[str, Dict[str, Any]]:
        """Forecast headline per active shipment."""
        as_of = as_of or today()

        def build():
            return {
                shipment_id: schedule.summarise(
                    item["state"], schedule.simulate_days_late(item["state"]))
                for shipment_id, item in self.states(as_of, run_id).items()
            }
        return self._cached("summaries", build, as_of, run_id)

    def detail(self, shipment_id: str) -> Optional[Dict[str, Any]]:
        """Everything behind one shipment's forecast."""
        item = self.states().get(shipment_id)
        if item is None:
            return None

        def build():
            state = item["state"]
            days_late = schedule.simulate_days_late(state)
            return {
                **schedule.summarise(state, days_late),
                "histogram": schedule.histogram(state, days_late),
                "drivers": schedule.drivers(state),
                "events": [
                    {"domain": e.domain, "probability": e.probability,
                     "impact_days": e.impact_days, "shared": e.key.startswith("cluster:")}
                    for e in state.events
                ],
                "model": {
                    "p_late": item["prediction"]["p_late"],
                    "upper90_days": item["prediction"]["upper90_days"],
                    "contributions": item["prediction"]["contributions"],
                    "out_of_range": [
                        LABELS[name].lower() for name in item["prediction"]["out_of_range"]],
                },
                "history": self.forecasts.history(shipment_id),
            }
        return self._cached("detail", build, shipment_id)

    def mitigations(self, shipment_id: str) -> Optional[Dict[str, Any]]:
        item = self.states().get(shipment_id)
        if item is None:
            return None
        return self._cached(
            "mitigations", lambda: mitigation.compare(item["state"]), shipment_id)

    def _comparisons(self) -> List[Dict[str, Any]]:
        return [self.mitigations(shipment_id) for shipment_id in self.states()]

    def plan(self, budget: float) -> Dict[str, Any]:
        return mitigation.optimise(self._comparisons(), budget)

    def frontier(self) -> List[Dict[str, float]]:
        return self._cached("frontier", lambda: mitigation.frontier(self._comparisons()))

    def portfolio_risk(self) -> Dict[str, Any]:
        """Total delay cost across the portfolio, with shared causes kept shared."""
        def build():
            states = [item["state"] for item in self.states().values()]
            if not states:
                return {"expected_cost": 0, "p80_cost": 0, "p95_cost": 0, "expected_late": 0}
            late = np.stack([schedule.simulate_days_late(s) for s in states])
            cost = (np.clip(late, 0, None)
                    * np.array([s.delay_cost_per_day for s in states])[:, None]).sum(axis=0)
            return {
                "expected_cost": round(float(cost.mean()), 2),
                "p80_cost": round(float(np.percentile(cost, 80)), 2),
                "p95_cost": round(float(np.percentile(cost, 95)), 2),
                "expected_late": round(float((late > 0).sum(axis=0).mean()), 2),
            }
        return self._cached("risk", build)
