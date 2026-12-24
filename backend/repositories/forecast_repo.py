"""Repository for simulated delivery forecasts and mitigation plans."""

import json
from typing import Any, Dict, List, Optional

from repositories._base import BaseRepo


class ForecastRepo(BaseRepo):
    def save(self, run_id: int, forecast: Dict[str, Any]) -> int:
        return self._insert(
            """
            INSERT INTO delivery_forecast (
                shipment_id, monitor_run_id, as_of, p_slip, p_miss, p50_on, p80_on, p95_on,
                expected_days_late, expected_cost
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT (shipment_id, monitor_run_id) DO UPDATE SET
                as_of = excluded.as_of, p_slip = excluded.p_slip, p_miss = excluded.p_miss,
                p50_on = excluded.p50_on, p80_on = excluded.p80_on, p95_on = excluded.p95_on,
                expected_days_late = excluded.expected_days_late,
                expected_cost = excluded.expected_cost
            """,
            (
                forecast["shipment_id"], run_id, forecast["as_of"], forecast["p_slip"],
                forecast["p_miss"], forecast["p50_on"], forecast["p80_on"], forecast["p95_on"],
                forecast["expected_days_late"], forecast["expected_cost"],
            ),
        )

    def history(self, shipment_id: str, limit: int = 26) -> List[Dict[str, Any]]:
        """Forecasts for one shipment, oldest first."""
        rows = self._fetch_all(
            """
            SELECT monitor_run_id, as_of, p_slip, p_miss, p50_on, p80_on, p95_on,
                   expected_days_late, expected_cost
              FROM delivery_forecast WHERE shipment_id = ?
             ORDER BY as_of DESC, id DESC LIMIT ?
            """,
            (shipment_id, limit),
        )
        return rows[::-1]

    def previous(self, shipment_id: str, before_run: int) -> Optional[Dict[str, Any]]:
        return self._fetch_one(
            """
            SELECT * FROM delivery_forecast
             WHERE shipment_id = ? AND monitor_run_id < ?
             ORDER BY monitor_run_id DESC LIMIT 1
            """,
            (shipment_id, before_run),
        )


class PlanRepo(BaseRepo):
    def create(self, budget: float, cost: float, expected_saving: float,
               actions: List[Dict[str, Any]]) -> int:
        return self._insert(
            "INSERT INTO mitigation_plan (budget, cost, expected_saving, actions) "
            "VALUES (?, ?, ?, ?)",
            (budget, cost, expected_saving, json.dumps(actions)),
        )

    def decide(self, plan_id: int, status: str, note: Optional[str]) -> bool:
        """Records a decision once. A decided plan cannot be decided again."""
        return bool(self._execute(
            """
            UPDATE mitigation_plan
               SET status = ?, decision_note = ?, decided_at = CURRENT_TIMESTAMP
             WHERE id = ? AND status = 'proposed'
            """,
            (status, note, plan_id),
        ))

    def get(self, plan_id: int) -> Optional[Dict[str, Any]]:
        return self._decode(
            self._fetch_one("SELECT * FROM mitigation_plan WHERE id = ?", (plan_id,)))

    def list(self, limit: int = 20) -> List[Dict[str, Any]]:
        rows = self._fetch_all(
            "SELECT * FROM mitigation_plan ORDER BY id DESC LIMIT ?", (limit,))
        return [self._decode(row) for row in rows]

    @staticmethod
    def _decode(row: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if row:
            row["actions"] = json.loads(row["actions"])
        return row
