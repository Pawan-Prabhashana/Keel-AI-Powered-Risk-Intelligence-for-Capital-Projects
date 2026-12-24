"""Turns a shipment's finding history into trend intelligence.

Answers the questions an agent actually needs before judging: has this been
seen before, is it getting worse, and has the delivery date actually moved?

Every number here comes from stored numeric columns - severity, confidence and
schedule_variance_days. Nothing is parsed out of verdict prose, which is what
made the old summary report cumulative slips as if they were incremental.

The two rules, in one sentence each:

  DIRECTION      A domain is "rising" when its latest severity is more than
                 FLAT_BAND points above the mean of its earlier severities,
                 "falling" when it is more than FLAT_BAND points below, and
                 "flat" otherwise.

  ACCELERATING   A shipment is accelerating when at least one domain is both
                 rising AND sitting at the highest severity ever recorded for
                 that domain - i.e. it is not merely elevated, it is at a new
                 peak and still climbing.
"""

from typing import Any, Dict, List, Optional

from repositories import FeedbackRepo, FindingsRepo

# Severity points either side of the prior mean that still count as "flat".
# Wide enough that ordinary check-to-check wobble (a 20 that becomes a 28)
# does not read as a trend; narrow enough to catch a real climb.
FLAT_BAND = 10

# Monitor runs a shipment must appear in before it is called chronic.
CHRONIC_RUN_COUNT = 4

# Slips needed for the repeated_slip headline flag.
REPEATED_SLIP_COUNT = 2

# How many findings to pull per shipment.
DEFAULT_HISTORY_LIMIT = 200

DIRECTION_RISING = "rising"
DIRECTION_FALLING = "falling"
DIRECTION_FLAT = "flat"

RECURRENCE_NEW = "new"
RECURRENCE_RECURRING = "recurring"


def _direction(severities: List[int]) -> str:
    """Applies the DIRECTION rule to one domain's severity series."""
    if len(severities) < 2:
        return DIRECTION_FLAT

    latest = severities[-1]
    prior_mean = sum(severities[:-1]) / len(severities[:-1])

    if latest > prior_mean + FLAT_BAND:
        return DIRECTION_RISING
    if latest < prior_mean - FLAT_BAND:
        return DIRECTION_FALLING
    return DIRECTION_FLAT


class TrendAnalyzer:
    """Computes severity trajectory, slip history and recurrence."""

    def __init__(self, connection_string: str = None):
        """Args:
            connection_string: SQLite path handed to the repositories.
        """
        self.connection_string = connection_string
        self.findings = FindingsRepo(connection_string)
        self.feedback = FeedbackRepo(connection_string)

    # -- public API ---------------------------------------------------------

    def analyze(self, shipment_id: str, limit: int = DEFAULT_HISTORY_LIMIT) -> Dict[str, Any]:
        """Returns the trend picture for one shipment.

        Args:
            shipment_id: The equipment/shipment code.
            limit: Maximum findings to consider (most recent first).

        Returns:
            A dict with run_count, first_seen, last_seen, per-domain severity
            trajectories, slip_events, and the headline flags. Thin or absent
            history degrades to zeros and empty collections - never raises.
        """
        shipment_id = str(shipment_id)
        rows = self.findings.list_for_shipment(shipment_id, limit=limit)
        oldest_first = list(reversed(rows))

        if not oldest_first:
            return self._empty(shipment_id)

        run_ids = []
        for row in oldest_first:
            run_id = row.get("monitor_run_id")
            if run_id is not None and run_id not in run_ids:
                run_ids.append(run_id)

        domains = self._domain_trends(oldest_first)
        variance_series = self._variance_series(oldest_first)
        slips = self._slip_events(variance_series)
        reviews = self._human_reviews(rows)

        run_count = len(run_ids) if run_ids else len(oldest_first)
        accelerating_domains = [
            name for name, d in domains.items()
            if d["direction"] == DIRECTION_RISING and d["latest_severity"] == d["peak_severity"]
        ]

        return {
            "shipment_id": shipment_id,
            "run_count": run_count,
            "finding_count": len(oldest_first),
            "first_seen": oldest_first[0]["created_at"],
            "last_seen": oldest_first[-1]["created_at"],
            "domains": domains,
            "domains_seen": sorted(domains.keys()),
            "baseline_variance_days": variance_series[0]["variance_days"] if variance_series else None,
            "latest_variance_days": variance_series[-1]["variance_days"] if variance_series else None,
            "variance_observations": len(variance_series),
            "slip_events": slips,
            "slip_count": len(slips),
            "total_slip_days": sum(s["incremental_slip_days"] for s in slips),
            "cumulative_slip_days": slips[-1]["cumulative_slip_days"] if slips else 0,
            "accelerating_domains": accelerating_domains,
            "human_reviews": reviews,
            "flags": {
                "repeated_slip": len(slips) >= REPEATED_SLIP_COUNT,
                "risk_accelerating": bool(accelerating_domains),
                "chronic": run_count >= CHRONIC_RUN_COUNT,
            },
        }

    def recurrence_for_domain(self, shipment_id: str, risk_domain: str) -> str:
        """Returns "new" or "recurring" for one shipment/domain pair."""
        trends = self.analyze(shipment_id)
        domain = trends["domains"].get(risk_domain)
        return domain["recurrence"] if domain else RECURRENCE_NEW

    # -- internals ----------------------------------------------------------

    def _empty(self, shipment_id: str) -> Dict[str, Any]:
        """The shape returned when a shipment has no history at all."""
        return {
            "shipment_id": shipment_id,
            "run_count": 0,
            "finding_count": 0,
            "first_seen": None,
            "last_seen": None,
            "domains": {},
            "domains_seen": [],
            "baseline_variance_days": None,
            "latest_variance_days": None,
            "variance_observations": 0,
            "slip_events": [],
            "slip_count": 0,
            "total_slip_days": 0,
            "cumulative_slip_days": 0,
            "accelerating_domains": [],
            "human_reviews": [],
            "flags": {
                "repeated_slip": False,
                "risk_accelerating": False,
                "chronic": False,
            },
        }

    def _domain_trends(self, oldest_first: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
        """Builds the per-domain severity trajectory and recurrence."""
        grouped: Dict[str, List[Dict[str, Any]]] = {}
        for row in oldest_first:
            grouped.setdefault(row["risk_domain"], []).append(row)

        domains = {}
        for name, rows in grouped.items():
            severities = [int(r["severity"]) for r in rows]
            confidences = [int(r["confidence"]) for r in rows]
            run_ids = {r["monitor_run_id"] for r in rows if r["monitor_run_id"] is not None}
            checks = len(run_ids) if run_ids else len(rows)

            domains[name] = {
                "checks": checks,
                "severities": severities,
                "confidences": confidences,
                "dates": [r["created_at"] for r in rows],
                "direction": _direction(severities),
                "latest_severity": severities[-1],
                "peak_severity": max(severities),
                "latest_confidence": confidences[-1],
                "prior_mean_severity": (
                    round(sum(severities[:-1]) / len(severities[:-1]), 1)
                    if len(severities) > 1 else None
                ),
                "recurrence": RECURRENCE_RECURRING if checks > 1 else RECURRENCE_NEW,
                "material_count": sum(1 for r in rows if r["is_material"]),
                "latest_status": rows[-1]["status"],
            }
        return domains

    def _variance_series(self, oldest_first: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """One schedule-variance observation per monitor run, oldest first.

        A run can produce several findings; they all describe the same
        shipment at the same moment, so the last non-null variance recorded in
        that run is taken as the run's observation.
        """
        by_run: Dict[Any, Dict[str, Any]] = {}
        order: List[Any] = []

        for row in oldest_first:
            variance = row.get("schedule_variance_days")
            if variance is None:
                continue

            # Findings with no run still get their own slot, keyed by id, so
            # ad-hoc checks are not silently merged together.
            key = row["monitor_run_id"] if row["monitor_run_id"] is not None else f"f{row['id']}"
            if key not in by_run:
                order.append(key)
            by_run[key] = {
                "run_id": row["monitor_run_id"],
                "date": row["created_at"],
                "variance_days": int(variance),
            }

        return [by_run[k] for k in order]

    def _slip_events(self, variance_series: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Differences the variance series into incremental slip events.

        The first observation is the baseline - a slip is something we watched
        move, so nothing is emitted for it. Only positive changes count;
        recovered variance is reflected in cumulative_slip_days instead.
        """
        if len(variance_series) < 2:
            return []

        baseline = variance_series[0]["variance_days"]
        previous = baseline
        events = []

        for observation in variance_series[1:]:
            current = observation["variance_days"]
            incremental = current - previous
            previous = current

            if incremental <= 0:
                continue

            events.append({
                "run_id": observation["run_id"],
                "date": observation["date"],
                "variance_days": current,
                "incremental_slip_days": incremental,
                "cumulative_slip_days": current - baseline,
            })

        return events

    def _human_reviews(self, rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """Collects human decisions recorded against these findings."""
        reviews = []
        for row in rows:
            review = self.feedback.latest_for_finding(row["id"])
            if not review:
                continue
            reviews.append({
                "finding_id": row["id"],
                "risk_domain": row["risk_domain"],
                "severity": row["severity"],
                "decision": review["decision"],
                "corrected_is_material": review["corrected_is_material"],
                "reviewer_note": review["reviewer_note"],
                "created_at": review["created_at"],
            })
        return reviews
