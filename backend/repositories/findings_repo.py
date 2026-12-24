"""Repository for finding_history - the risk findings agents produce."""

from typing import Any, Dict, List, Optional

from repositories._base import BaseRepo

# How long a judgment stands if no later pass revisits it.
CURRENT_MAX_AGE_DAYS = 21

RISK_DOMAINS = ("political", "tariff", "logistics", "schedule")
FINDING_STATUSES = ("informational", "escalated", "auto_resolved")

_COLUMNS = """
    id, shipment_id, monitor_run_id, risk_domain, severity, confidence,
    verdict_text, is_material, status, schedule_variance_days,
    escalation_reason, escalation_rationale, escalation_priority,
    correlation_boost, created_at
"""

# What the human's queue actually sorts on: the policy's priority plus the
# correlation bump. Kept as one expression so ordering and the reported
# effective priority can never drift apart.
_EFFECTIVE_PRIORITY = (
    "MIN(100, COALESCE(escalation_priority, 0) + COALESCE(correlation_boost, 0))"
)


def _clamp_score(name: str, value: int) -> int:
    """Validates a 0-100 score and returns it as an int."""
    value = int(value)
    if not 0 <= value <= 100:
        raise ValueError(f"{name} must be between 0 and 100, got {value}")
    return value


class FindingsRepo(BaseRepo):
    """Create / read risk findings for shipments."""

    def create(
        self,
        shipment_id: str,
        risk_domain: str,
        severity: int,
        confidence: int,
        verdict_text: Optional[str] = None,
        is_material: int = 0,
        status: str = "informational",
        monitor_run_id: Optional[int] = None,
        schedule_variance_days: Optional[int] = None,
        escalation_reason: Optional[str] = None,
        escalation_rationale: Optional[str] = None,
        escalation_priority: int = 0,
        created_at: Optional[str] = None,
    ) -> int:
        """Records a finding and returns its id.

        Args:
            shipment_id: Business key of the shipment (equipment_code today).
            risk_domain: political, tariff, logistics or schedule.
            severity: 0-100.
            confidence: 0-100.
            verdict_text: The agent's one-paragraph verdict.
            is_material: 1 when the event actually threatens this delivery.
            status: informational, escalated or auto_resolved.
            monitor_run_id: The monitor_run this finding came from.
            schedule_variance_days: Forecast-minus-planned days as observed at
                this check. Differencing this across runs is the only source
                of slip numbers.
            escalation_reason: Reason code from the escalation policy.
            escalation_rationale: One-sentence explanation of that decision.
            escalation_priority: 0-100 queue ordering score.
            created_at: ISO timestamp. Defaults to now (used when backfilling).
        """
        if risk_domain not in RISK_DOMAINS:
            raise ValueError(f"risk_domain must be one of {RISK_DOMAINS}, got {risk_domain!r}")
        if status not in FINDING_STATUSES:
            raise ValueError(f"status must be one of {FINDING_STATUSES}, got {status!r}")

        return self._insert(
            """
            INSERT INTO finding_history (
                shipment_id, monitor_run_id, risk_domain, severity, confidence,
                verdict_text, is_material, status, schedule_variance_days,
                escalation_reason, escalation_rationale, escalation_priority, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))
            """,
            (
                shipment_id,
                monitor_run_id,
                risk_domain,
                _clamp_score("severity", severity),
                _clamp_score("confidence", confidence),
                verdict_text,
                1 if is_material else 0,
                status,
                None if schedule_variance_days is None else int(schedule_variance_days),
                escalation_reason,
                escalation_rationale,
                int(escalation_priority or 0),
                created_at,
            ),
        )

    def get(self, finding_id: int) -> Optional[Dict[str, Any]]:
        """Returns one finding by id, or None."""
        return self._fetch_one(
            f"SELECT {_COLUMNS} FROM finding_history WHERE id = ?", (finding_id,)
        )

    def list(
        self,
        shipment_id: Optional[str] = None,
        monitor_run_id: Optional[int] = None,
        risk_domain: Optional[str] = None,
        status: Optional[str] = None,
        is_material: Optional[int] = None,
        min_severity: Optional[int] = None,
        since: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Lists findings newest first. Every filter is optional.

        Args:
            since: ISO timestamp; only findings created at or after it.
        """
        where: List[str] = []
        params: List[Any] = []

        if shipment_id is not None:
            where.append("shipment_id = ?")
            params.append(shipment_id)
        if monitor_run_id is not None:
            where.append("monitor_run_id = ?")
            params.append(monitor_run_id)
        if risk_domain is not None:
            where.append("risk_domain = ?")
            params.append(risk_domain)
        if status is not None:
            where.append("status = ?")
            params.append(status)
        if is_material is not None:
            where.append("is_material = ?")
            params.append(1 if is_material else 0)
        if min_severity is not None:
            where.append("severity >= ?")
            params.append(int(min_severity))
        if since is not None:
            where.append("datetime(created_at) >= datetime(?)")
            params.append(since)

        sql = f"SELECT {_COLUMNS} FROM finding_history"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY datetime(created_at) DESC, id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        return self._fetch_all(sql, params)

    def list_for_shipment(self, shipment_id: str, limit: int = 100) -> List[Dict[str, Any]]:
        """Convenience wrapper: the risk history of one shipment, newest first."""
        return self.list(shipment_id=shipment_id, limit=limit)

    def list_for_run(self, monitor_run_id: int, limit: int = 500) -> List[Dict[str, Any]]:
        """Convenience wrapper: everything one agent pass produced."""
        return self.list(monitor_run_id=monitor_run_id, limit=limit)

    def list_current(
        self,
        run_id: Optional[int] = None,
        shipment_id: Optional[str] = None,
        max_age_days: int = CURRENT_MAX_AGE_DAYS,
    ) -> List[Dict[str, Any]]:
        """The newest judgment per shipment and domain, as of a run.

        A pass does not always re-judge every domain (the web agents are
        optional), so "what do we believe now" spans runs. Judgments older than
        `max_age_days` relative to the newest finding have expired.
        """
        params: Dict[str, Any] = {"run_id": run_id, "shipment_id": shipment_id,
                                  "age": f"-{int(max_age_days)} days"}
        return self._fetch_all(
            f"""
            WITH seen AS (
                SELECT * FROM finding_history
                 WHERE (:run_id IS NULL OR monitor_run_id <= :run_id)
            ), ranked AS (
                SELECT *, ROW_NUMBER() OVER (
                           PARTITION BY shipment_id, risk_domain
                           ORDER BY datetime(created_at) DESC, id DESC) AS age_rank
                  FROM seen
                 WHERE datetime(created_at) >= datetime(
                           (SELECT MAX(created_at) FROM seen), :age)
            )
            SELECT {_COLUMNS} FROM ranked
             WHERE age_rank = 1 AND (:shipment_id IS NULL OR shipment_id = :shipment_id)
             ORDER BY severity DESC, id DESC
            """,
            params,
        )

    def latest_for_shipment(self, shipment_id: str) -> Optional[Dict[str, Any]]:
        """Returns the most recent finding for a shipment, or None."""
        rows = self.list(shipment_id=shipment_id, limit=1)
        return rows[0] if rows else None

    def list_escalations(self, limit: int = 50) -> List[Dict[str, Any]]:
        """The human queue: current, escalated and not yet decided.

        Most urgent first. A finding leaves the queue when a person decides on
        it or a later pass replaces it.
        """
        current = [f["id"] for f in self.list_current() if f["status"] == "escalated"]
        if not current:
            return []
        marks = ",".join("?" * len(current))
        return self._fetch_all(
            f"""
            SELECT {_COLUMNS}, {_EFFECTIVE_PRIORITY} AS effective_priority
              FROM finding_history
             WHERE id IN ({marks})
               AND NOT EXISTS (SELECT 1 FROM human_feedback h
                                WHERE h.finding_id = finding_history.id)
             ORDER BY {_EFFECTIVE_PRIORITY} DESC, severity DESC, id DESC
             LIMIT ?
            """,
            [*current, limit],
        )

    def set_correlation_boost(self, finding_id: int, boost: int) -> int:
        """Sets a finding's correlation visibility bump.

        Assignment, not accumulation, so re-running correlation for a pass
        cannot make priorities creep upward. Status is untouched.
        """
        return self._execute(
            "UPDATE finding_history SET correlation_boost = ? WHERE id = ?",
            (int(boost or 0), finding_id),
        )

    def clear_correlation_boosts(self, monitor_run_id: Optional[int] = None) -> int:
        """Resets boosts, for a run or everywhere."""
        if monitor_run_id is not None:
            return self._execute(
                "UPDATE finding_history SET correlation_boost = 0 WHERE monitor_run_id = ?",
                (monitor_run_id,),
            )
        return self._execute("UPDATE finding_history SET correlation_boost = 0")

    def apply_decision(
        self,
        finding_id: int,
        status: str,
        escalation_reason: Optional[str] = None,
        escalation_rationale: Optional[str] = None,
        escalation_priority: int = 0,
    ) -> int:
        """Writes an escalation decision onto an existing finding."""
        return self._execute(
            """
            UPDATE finding_history
               SET status = ?,
                   escalation_reason = ?,
                   escalation_rationale = ?,
                   escalation_priority = ?
             WHERE id = ?
            """,
            (status, escalation_reason, escalation_rationale,
             int(escalation_priority or 0), finding_id),
        )

    def update_status(self, finding_id: int, status: str) -> int:
        """Moves a finding between informational / escalated / auto_resolved."""
        if status not in FINDING_STATUSES:
            raise ValueError(f"status must be one of {FINDING_STATUSES}, got {status!r}")
        return self._execute(
            "UPDATE finding_history SET status = ? WHERE id = ?", (status, finding_id)
        )

    def count(self, shipment_id: Optional[str] = None, status: Optional[str] = None) -> int:
        """Counts findings, optionally filtered by shipment and/or status."""
        where: List[str] = []
        params: List[Any] = []
        if shipment_id is not None:
            where.append("shipment_id = ?")
            params.append(shipment_id)
        if status is not None:
            where.append("status = ?")
            params.append(status)

        sql = "SELECT COUNT(*) FROM finding_history"
        if where:
            sql += " WHERE " + " AND ".join(where)
        return self._fetch_scalar(sql, params)

    def distinct_shipments(self) -> List[str]:
        """Returns every shipment id that has at least one finding."""
        rows = self._fetch_all(
            "SELECT DISTINCT shipment_id FROM finding_history ORDER BY shipment_id"
        )
        return [r["shipment_id"] for r in rows]
