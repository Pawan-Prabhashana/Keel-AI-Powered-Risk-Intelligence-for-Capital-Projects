"""Repository for monitor_run - one row per full agent pass."""

from typing import Any, Dict, List, Optional

from repositories._base import BaseRepo

RUN_STATUSES = ("running", "complete", "failed")

_COLUMNS = """
    id, started_at, finished_at, shipments_checked, items_promoted,
    status, notes, created_at
"""


class RunsRepo(BaseRepo):
    """Create / read monitor runs."""

    def create(
        self,
        shipments_checked: int = 0,
        items_promoted: int = 0,
        status: str = "running",
        notes: Optional[str] = None,
        started_at: Optional[str] = None,
        finished_at: Optional[str] = None,
        created_at: Optional[str] = None,
    ) -> int:
        """Starts a monitor run and returns its id.

        Args:
            shipments_checked: How many shipments the pass covered.
            items_promoted: How many findings were promoted / escalated.
            status: running, complete or failed.
            notes: Free-text summary of the pass.
            started_at: ISO timestamp. Defaults to now (used when backfilling).
            finished_at: ISO timestamp, or None while the run is in flight.
            created_at: ISO timestamp. Defaults to now.
        """
        if status not in RUN_STATUSES:
            raise ValueError(f"status must be one of {RUN_STATUSES}, got {status!r}")

        return self._insert(
            """
            INSERT INTO monitor_run (
                started_at, finished_at, shipments_checked, items_promoted,
                status, notes, created_at
            )
            VALUES (
                COALESCE(?, CURRENT_TIMESTAMP), ?, ?, ?, ?, ?,
                COALESCE(?, CURRENT_TIMESTAMP)
            )
            """,
            (started_at, finished_at, shipments_checked, items_promoted,
             status, notes, created_at),
        )

    def get(self, run_id: int) -> Optional[Dict[str, Any]]:
        """Returns one run by id, or None."""
        return self._fetch_one(f"SELECT {_COLUMNS} FROM monitor_run WHERE id = ?", (run_id,))

    def list(
        self,
        status: Optional[str] = None,
        limit: int = 100,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Lists runs newest first, optionally filtered by status."""
        sql = f"SELECT {_COLUMNS} FROM monitor_run"
        params: List[Any] = []
        if status:
            sql += " WHERE status = ?"
            params.append(status)
        sql += " ORDER BY datetime(started_at) DESC, id DESC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        return self._fetch_all(sql, params)

    def latest(self) -> Optional[Dict[str, Any]]:
        """Returns the most recently started run, or None."""
        rows = self.list(limit=1)
        return rows[0] if rows else None

    def finish(
        self,
        run_id: int,
        status: str = "complete",
        shipments_checked: Optional[int] = None,
        items_promoted: Optional[int] = None,
        notes: Optional[str] = None,
        finished_at: Optional[str] = None,
    ) -> int:
        """Closes out a run. Only the fields passed in are overwritten.

        Returns:
            The number of rows updated (0 if the run id is unknown).
        """
        if status not in RUN_STATUSES:
            raise ValueError(f"status must be one of {RUN_STATUSES}, got {status!r}")

        return self._execute(
            """
            UPDATE monitor_run
               SET status            = ?,
                   finished_at       = COALESCE(?, CURRENT_TIMESTAMP),
                   shipments_checked = COALESCE(?, shipments_checked),
                   items_promoted    = COALESCE(?, items_promoted),
                   notes             = COALESCE(?, notes)
             WHERE id = ?
            """,
            (status, finished_at, shipments_checked, items_promoted, notes, run_id),
        )

    def count(self, status: Optional[str] = None) -> int:
        """Counts runs, optionally filtered by status."""
        if status:
            return self._fetch_scalar(
                "SELECT COUNT(*) FROM monitor_run WHERE status = ?", (status,)
            )
        return self._fetch_scalar("SELECT COUNT(*) FROM monitor_run")
