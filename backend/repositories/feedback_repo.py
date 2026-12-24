"""Repository for human_feedback - a reviewer's decision on a finding."""

from typing import Any, Dict, List, Optional

from repositories._base import BaseRepo

DECISIONS = ("approved", "overridden", "dismissed")

_COLUMNS = """
    id, finding_id, decision, reviewer_note, corrected_is_material, created_at
"""

_COLUMNS_HF = """
    hf.id, hf.finding_id, hf.decision, hf.reviewer_note,
    hf.corrected_is_material, hf.created_at
"""


class FeedbackRepo(BaseRepo):
    """Create / read human decisions on escalated findings."""

    def create(
        self,
        finding_id: int,
        decision: str,
        reviewer_note: Optional[str] = None,
        corrected_is_material: Optional[int] = None,
        created_at: Optional[str] = None,
    ) -> int:
        """Records a review decision and returns its id.

        Args:
            finding_id: The escalated finding being reviewed.
            decision: approved, overridden or dismissed.
            reviewer_note: Why the reviewer decided that way.
            corrected_is_material: 0/1 when the human disagrees with the
                agent's materiality call; None when they did not correct it.
            created_at: ISO timestamp. Defaults to now (used when backfilling).
        """
        if decision not in DECISIONS:
            raise ValueError(f"decision must be one of {DECISIONS}, got {decision!r}")
        if corrected_is_material is not None:
            corrected_is_material = 1 if corrected_is_material else 0

        return self._insert(
            """
            INSERT INTO human_feedback (
                finding_id, decision, reviewer_note, corrected_is_material, created_at
            )
            VALUES (?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))
            """,
            (finding_id, decision, reviewer_note, corrected_is_material, created_at),
        )

    def get(self, feedback_id: int) -> Optional[Dict[str, Any]]:
        """Returns one feedback row by id, or None."""
        return self._fetch_one(
            f"SELECT {_COLUMNS} FROM human_feedback WHERE id = ?", (feedback_id,)
        )

    def list(
        self,
        finding_id: Optional[int] = None,
        decision: Optional[str] = None,
        shipment_id: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Lists feedback newest first. Every filter is optional.

        Args:
            shipment_id: Filters via the finding the feedback points at.
        """
        where: List[str] = []
        params: List[Any] = []

        if finding_id is not None:
            where.append("hf.finding_id = ?")
            params.append(finding_id)
        if decision is not None:
            where.append("hf.decision = ?")
            params.append(decision)
        if shipment_id is not None:
            where.append(
                "hf.finding_id IN (SELECT id FROM finding_history WHERE shipment_id = ?)"
            )
            params.append(shipment_id)

        sql = f"SELECT {_COLUMNS_HF} FROM human_feedback hf"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY datetime(hf.created_at) DESC, hf.id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        return self._fetch_all(sql, params)

    def list_with_findings(
        self,
        shipment_id: Optional[str] = None,
        risk_domain: Optional[str] = None,
        limit: int = 200,
    ) -> List[Dict[str, Any]]:
        """Returns feedback joined to the finding it was left on, oldest first.

        Carries the finding's shipment, domain and severity, which is what the
        feedback learner needs to build a per-domain adjustment profile.
        """
        where: List[str] = []
        params: List[Any] = []

        if shipment_id is not None:
            where.append("fh.shipment_id = ?")
            params.append(str(shipment_id))
        if risk_domain is not None:
            where.append("fh.risk_domain = ?")
            params.append(risk_domain)

        sql = """
            SELECT hf.id            AS feedback_id,
                   hf.finding_id,
                   hf.decision,
                   hf.reviewer_note,
                   hf.corrected_is_material,
                   hf.created_at,
                   fh.shipment_id,
                   fh.risk_domain,
                   fh.severity,
                   fh.confidence,
                   fh.is_material,
                   fh.status,
                   fh.monitor_run_id
              FROM human_feedback hf
              JOIN finding_history fh ON fh.id = hf.finding_id
        """
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY datetime(hf.created_at) ASC, hf.id ASC LIMIT ?"
        params.append(limit)
        return self._fetch_all(sql, params)

    def list_for_finding(self, finding_id: int) -> List[Dict[str, Any]]:
        """Returns every review left on one finding, newest first."""
        return self.list(finding_id=finding_id)

    def latest_for_finding(self, finding_id: int) -> Optional[Dict[str, Any]]:
        """Returns the most recent review on a finding, or None."""
        rows = self.list(finding_id=finding_id, limit=1)
        return rows[0] if rows else None

    def count(self, decision: Optional[str] = None) -> int:
        """Counts feedback rows, optionally filtered by decision."""
        if decision:
            return self._fetch_scalar(
                "SELECT COUNT(*) FROM human_feedback WHERE decision = ?", (decision,)
            )
        return self._fetch_scalar("SELECT COUNT(*) FROM human_feedback")
