"""Repository for reasoning_trace - the step-by-step "why" behind a finding."""

from typing import Any, Dict, Iterable, List, Optional

from repositories._base import BaseRepo

_COLUMNS = """
    id, finding_id, step_index, stage, content, tool_used,
    confidence_at_step, origin, created_at
"""

ORIGINS = ("agent", "system")


def _validate_confidence(value: Optional[int]) -> Optional[int]:
    """Checks a 0-100 step confidence, allowing None."""
    if value is None:
        return None
    value = int(value)
    if not 0 <= value <= 100:
        raise ValueError(f"confidence_at_step must be between 0 and 100, got {value}")
    return value


def _validate_origin(origin: str) -> str:
    """Checks the origin label."""
    if origin not in ORIGINS:
        raise ValueError(f"origin must be one of {ORIGINS}, got {origin!r}")
    return origin


class ReasoningRepo(BaseRepo):
    """Create / read the reasoning steps attached to a finding."""

    def create(
        self,
        finding_id: int,
        step_index: int,
        stage: str,
        content: Optional[str] = None,
        tool_used: Optional[str] = None,
        confidence_at_step: Optional[int] = None,
        origin: str = "system",
        created_at: Optional[str] = None,
    ) -> int:
        """Records one reasoning step and returns its id.

        Args:
            finding_id: The finding_history row this step explains.
            step_index: 0-based position within the trace.
            stage: e.g. tool_selected, evidence_found, materiality_judged.
            content: What the agent thought or observed at this step.
            tool_used: Name of the plugin / tool invoked, if any.
            confidence_at_step: 0-100 confidence at this point in the trace.
            origin: "agent" if the model reported this step, "system" if Keel
                derived it from stored data.
            created_at: ISO timestamp. Defaults to now (used when backfilling).
        """
        confidence_at_step = _validate_confidence(confidence_at_step)
        origin = _validate_origin(origin)

        return self._insert(
            """
            INSERT INTO reasoning_trace (
                finding_id, step_index, stage, content, tool_used,
                confidence_at_step, origin, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))
            """,
            (finding_id, int(step_index), stage, content, tool_used,
             confidence_at_step, origin, created_at),
        )

    def upsert(
        self,
        finding_id: int,
        step_index: int,
        stage: str,
        content: Optional[str] = None,
        tool_used: Optional[str] = None,
        confidence_at_step: Optional[int] = None,
        origin: str = "system",
        created_at: Optional[str] = None,
    ) -> None:
        """Writes a step, replacing any step already at that index.

        Keyed on the UNIQUE(finding_id, step_index) constraint, so re-running
        a pass rewrites its trace in place instead of duplicating it.
        """
        confidence_at_step = _validate_confidence(confidence_at_step)
        origin = _validate_origin(origin)

        self._execute(
            """
            INSERT INTO reasoning_trace (
                finding_id, step_index, stage, content, tool_used,
                confidence_at_step, origin, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))
            ON CONFLICT (finding_id, step_index) DO UPDATE SET
                stage              = excluded.stage,
                content            = excluded.content,
                tool_used          = excluded.tool_used,
                confidence_at_step = excluded.confidence_at_step,
                origin             = excluded.origin
            """,
            (finding_id, int(step_index), stage, content, tool_used,
             confidence_at_step, origin, created_at),
        )

    def delete_for_finding(self, finding_id: int) -> int:
        """Removes a finding's whole trace. Returns rows deleted."""
        return self._execute(
            "DELETE FROM reasoning_trace WHERE finding_id = ?", (finding_id,)
        )

    def create_many(
        self,
        finding_id: int,
        steps: Iterable[Dict[str, Any]],
        created_at: Optional[str] = None,
    ) -> List[int]:
        """Records a whole trace at once.

        Args:
            finding_id: The finding the trace belongs to.
            steps: Dicts with keys stage, content, tool_used,
                confidence_at_step and optionally step_index. When step_index
                is missing, steps are numbered in the order supplied, carrying
                on from any steps the finding already has.
            created_at: Fallback timestamp for steps that do not carry one.

        Returns:
            The new reasoning_trace ids, in order.
        """
        next_index = self.next_step_index(finding_id)
        ids: List[int] = []
        for i, step in enumerate(steps):
            ids.append(
                self.create(
                    finding_id=finding_id,
                    step_index=step.get("step_index", next_index + i),
                    stage=step["stage"],
                    content=step.get("content"),
                    tool_used=step.get("tool_used"),
                    confidence_at_step=step.get("confidence_at_step"),
                    origin=step.get("origin", "system"),
                    created_at=step.get("created_at", created_at),
                )
            )
        return ids

    def next_step_index(self, finding_id: int) -> int:
        """Returns the next free step_index for a finding (0 when empty)."""
        highest = self._fetch_scalar(
            "SELECT MAX(step_index) FROM reasoning_trace WHERE finding_id = ?",
            (finding_id,),
        )
        return 0 if highest is None else int(highest) + 1

    def get(self, trace_id: int) -> Optional[Dict[str, Any]]:
        """Returns one reasoning step by id, or None."""
        return self._fetch_one(
            f"SELECT {_COLUMNS} FROM reasoning_trace WHERE id = ?", (trace_id,)
        )

    def list(
        self,
        finding_id: Optional[int] = None,
        stage: Optional[str] = None,
        tool_used: Optional[str] = None,
        limit: int = 500,
        offset: int = 0,
    ) -> List[Dict[str, Any]]:
        """Lists reasoning steps in trace order (finding, then step_index)."""
        where: List[str] = []
        params: List[Any] = []

        if finding_id is not None:
            where.append("finding_id = ?")
            params.append(finding_id)
        if stage is not None:
            where.append("stage = ?")
            params.append(stage)
        if tool_used is not None:
            where.append("tool_used = ?")
            params.append(tool_used)

        sql = f"SELECT {_COLUMNS} FROM reasoning_trace"
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += " ORDER BY finding_id ASC, step_index ASC LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        return self._fetch_all(sql, params)

    def list_for_finding(self, finding_id: int) -> List[Dict[str, Any]]:
        """Returns the full trace of one finding, in step order."""
        return self.list(finding_id=finding_id)

    def count(self, finding_id: Optional[int] = None) -> int:
        """Counts reasoning steps, optionally for a single finding."""
        if finding_id is not None:
            return self._fetch_scalar(
                "SELECT COUNT(*) FROM reasoning_trace WHERE finding_id = ?", (finding_id,)
            )
        return self._fetch_scalar("SELECT COUNT(*) FROM reasoning_trace")
