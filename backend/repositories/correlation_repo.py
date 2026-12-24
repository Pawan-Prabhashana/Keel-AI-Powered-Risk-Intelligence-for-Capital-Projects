"""Repository for correlation_group / correlation_member.

A correlation group ties findings from different shipments to one root cause -
the same port, route, supplier or country - so the portfolio view can say
"this one storm is threatening three deliveries", not three separate alerts.
"""

from typing import Any, Dict, Iterable, List, Optional

from repositories._base import BaseRepo

CAUSE_TYPES = ("shared_port", "shared_route", "shared_supplier", "shared_country")

_GROUP_COLUMNS = """
    id, monitor_run_id, cause_type, cause_label, shipment_count,
    max_severity, created_at
"""

_GROUP_COLUMNS_CG = """
    cg.id, cg.monitor_run_id, cg.cause_type, cg.cause_label, cg.shipment_count,
    cg.max_severity, cg.created_at
"""


class CorrelationRepo(BaseRepo):
    """Create / read cross-shipment correlation groups and their members."""

    # -- groups -------------------------------------------------------------

    def create_group(
        self,
        cause_type: str,
        cause_label: str,
        shipment_count: int = 0,
        max_severity: int = 0,
        monitor_run_id: Optional[int] = None,
        created_at: Optional[str] = None,
    ) -> int:
        """Creates a correlation group and returns its id.

        Args:
            cause_type: shared_port, shared_route, shared_supplier or
                shared_country.
            cause_label: Human-readable cause, e.g. "Port of Hamburg".
            shipment_count: Distinct shipments affected. `refresh_stats` can
                recompute this from the members.
            max_severity: Highest member severity, 0-100.
            created_at: ISO timestamp. Defaults to now (used when backfilling).
        """
        if cause_type not in CAUSE_TYPES:
            raise ValueError(f"cause_type must be one of {CAUSE_TYPES}, got {cause_type!r}")
        max_severity = int(max_severity)
        if not 0 <= max_severity <= 100:
            raise ValueError(f"max_severity must be between 0 and 100, got {max_severity}")

        return self._insert(
            """
            INSERT INTO correlation_group (
                cause_type, cause_label, shipment_count, max_severity,
                monitor_run_id, created_at
            )
            VALUES (?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))
            """,
            (cause_type, cause_label, int(shipment_count), max_severity,
             monitor_run_id, created_at),
        )

    def list_groups_for_run(self, monitor_run_id: int) -> List[Dict[str, Any]]:
        """Returns the groups a single pass detected, most severe first."""
        return self._fetch_all(
            f"""
            SELECT {_GROUP_COLUMNS} FROM correlation_group
             WHERE monitor_run_id = ?
             ORDER BY max_severity DESC, shipment_count DESC, id ASC
            """,
            (monitor_run_id,),
        )

    def latest_run_id(self) -> Optional[int]:
        """Returns the newest monitor run, whether or not it found groups."""
        return self._fetch_scalar("SELECT MAX(id) FROM monitor_run")

    def delete_groups_for_run(self, monitor_run_id: int) -> int:
        """Removes a run's groups so it can be re-analysed cleanly.

        Members cascade with the group. Groups from other runs, and the
        hand-authored ones with no run id, are left alone.
        """
        return self._execute(
            "DELETE FROM correlation_group WHERE monitor_run_id = ?", (monitor_run_id,)
        )

    def list_groups_for_shipment(
        self,
        shipment_id: str,
        limit: int = 20,
    ) -> List[Dict[str, Any]]:
        """Returns every group a shipment appears in, newest first."""
        return self._fetch_all(
            f"""
            SELECT DISTINCT {_GROUP_COLUMNS_CG}
              FROM correlation_group cg
              JOIN correlation_member cm ON cm.correlation_group_id = cg.id
              JOIN finding_history fh    ON fh.id = cm.finding_id
             WHERE fh.shipment_id = ?
             ORDER BY datetime(cg.created_at) DESC, cg.id DESC
             LIMIT ?
            """,
            (str(shipment_id), limit),
        )

    def get_group(self, group_id: int) -> Optional[Dict[str, Any]]:
        """Returns one correlation group by id, or None."""
        return self._fetch_one(
            f"SELECT {_GROUP_COLUMNS} FROM correlation_group WHERE id = ?", (group_id,)
        )

    def list_groups(
        self,
        cause_type: Optional[str] = None,
        min_severity: Optional[int] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Lists groups, most severe first then newest."""
        where: List[str] = []
        params: List[Any] = []

        if cause_type is not None:
            where.append("cause_type = ?")
            params.append(cause_type)
        if min_severity is not None:
            where.append("max_severity >= ?")
            params.append(int(min_severity))

        sql = f"SELECT {_GROUP_COLUMNS} FROM correlation_group"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY max_severity DESC, datetime(created_at) DESC, id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        return self._fetch_all(sql, params)

    # -- members ------------------------------------------------------------

    def add_member(
        self,
        correlation_group_id: int,
        finding_id: int,
        created_at: Optional[str] = None,
    ) -> int:
        """Adds one finding to a group and returns the member row id."""
        return self._insert(
            """
            INSERT INTO correlation_member (correlation_group_id, finding_id, created_at)
            VALUES (?, ?, COALESCE(?, CURRENT_TIMESTAMP))
            """,
            (correlation_group_id, finding_id, created_at),
        )

    def add_members(
        self,
        correlation_group_id: int,
        finding_ids: Iterable[int],
        created_at: Optional[str] = None,
    ) -> List[int]:
        """Adds several findings to a group; returns the member row ids."""
        return [
            self.add_member(correlation_group_id, fid, created_at) for fid in finding_ids
        ]

    def list_members(self, correlation_group_id: int) -> List[Dict[str, Any]]:
        """Returns the member findings of a group, most severe first.

        Each row carries the member id plus the finding's shipment, domain,
        severity and verdict, so callers do not need a second query.
        """
        return self._fetch_all(
            """
            SELECT cm.id            AS member_id,
                   cm.correlation_group_id,
                   cm.finding_id,
                   cm.created_at    AS member_created_at,
                   fh.shipment_id,
                   fh.risk_domain,
                   fh.severity,
                   fh.confidence,
                   fh.is_material,
                   fh.status,
                   fh.verdict_text,
                   fh.created_at    AS finding_created_at
              FROM correlation_member cm
              JOIN finding_history fh ON fh.id = cm.finding_id
             WHERE cm.correlation_group_id = ?
             ORDER BY fh.severity DESC, cm.id ASC
            """,
            (correlation_group_id,),
        )

    def list_groups_for_finding(self, finding_id: int) -> List[Dict[str, Any]]:
        """Returns every group a finding belongs to."""
        return self._fetch_all(
            f"""
            SELECT {_GROUP_COLUMNS_CG}
              FROM correlation_group cg
              JOIN correlation_member cm ON cm.correlation_group_id = cg.id
             WHERE cm.finding_id = ?
             ORDER BY cg.max_severity DESC, cg.id ASC
            """,
            (finding_id,),
        )

    def remove_member(self, correlation_group_id: int, finding_id: int) -> int:
        """Detaches a finding from a group. Returns rows deleted."""
        return self._execute(
            """
            DELETE FROM correlation_member
             WHERE correlation_group_id = ? AND finding_id = ?
            """,
            (correlation_group_id, finding_id),
        )

    # -- derived stats ------------------------------------------------------

    def refresh_stats(self, correlation_group_id: int) -> Dict[str, int]:
        """Recomputes shipment_count / max_severity from the group's members.

        Returns:
            The recomputed {"shipment_count": .., "max_severity": ..}.
        """
        stats = self._fetch_one(
            """
            SELECT COUNT(DISTINCT fh.shipment_id)  AS shipment_count,
                   COALESCE(MAX(fh.severity), 0)   AS max_severity
              FROM correlation_member cm
              JOIN finding_history fh ON fh.id = cm.finding_id
             WHERE cm.correlation_group_id = ?
            """,
            (correlation_group_id,),
        ) or {"shipment_count": 0, "max_severity": 0}

        self._execute(
            """
            UPDATE correlation_group
               SET shipment_count = ?, max_severity = ?
             WHERE id = ?
            """,
            (stats["shipment_count"], stats["max_severity"], correlation_group_id),
        )
        return {
            "shipment_count": stats["shipment_count"],
            "max_severity": stats["max_severity"],
        }

    def count_groups(self, cause_type: Optional[str] = None) -> int:
        """Counts correlation groups, optionally filtered by cause type."""
        if cause_type:
            return self._fetch_scalar(
                "SELECT COUNT(*) FROM correlation_group WHERE cause_type = ?", (cause_type,)
            )
        return self._fetch_scalar("SELECT COUNT(*) FROM correlation_group")

    def count_members(self, correlation_group_id: Optional[int] = None) -> int:
        """Counts member rows, optionally for a single group."""
        if correlation_group_id is not None:
            return self._fetch_scalar(
                "SELECT COUNT(*) FROM correlation_member WHERE correlation_group_id = ?",
                (correlation_group_id,),
            )
        return self._fetch_scalar("SELECT COUNT(*) FROM correlation_member")
