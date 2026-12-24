"""Repository for shipments, their milestones and forecast history."""

from typing import Any, Dict, List, Optional

from repositories._base import BaseRepo

_SHIPMENT_SELECT = """
SELECT s.id, s.equipment, s.category, s.mode, s.incoterm, s.value_usd, s.weight_kg,
       s.order_lines, s.ordered_on, s.needed_on,
       p.code AS project_code, p.name AS project_name, p.country AS project_country,
       p.city AS project_city, p.latitude AS project_latitude,
       p.longitude AS project_longitude, p.delay_cost_per_day,
       v.id AS supplier_id, v.code AS supplier_code, v.name AS supplier_name,
       v.country AS supplier_country, v.city AS supplier_city,
       v.latitude AS supplier_latitude, v.longitude AS supplier_longitude,
       o.code AS origin_port_code, o.name AS origin_port, o.country AS origin_country,
       o.latitude AS origin_latitude, o.longitude AS origin_longitude,
       d.code AS destination_port_code, d.name AS destination_port,
       d.country AS destination_country,
       d.latitude AS destination_latitude, d.longitude AS destination_longitude
  FROM shipment s
  JOIN project p  ON p.id = s.project_id
  JOIN supplier v ON v.id = s.supplier_id
  JOIN port o     ON o.code = s.origin_port
  JOIN port d     ON d.code = s.destination_port
"""


class PortfolioRepo(BaseRepo):
    """Reads the shipments Keel is watching."""

    def shipments(self) -> List[Dict[str, Any]]:
        return self._fetch_all(_SHIPMENT_SELECT + " ORDER BY s.id")

    def shipment(self, shipment_id: str) -> Optional[Dict[str, Any]]:
        return self._fetch_one(_SHIPMENT_SELECT + " WHERE s.id = ?", (shipment_id,))

    def milestones(
        self, shipment_id: Optional[str] = None, as_of: Optional[str] = None
    ) -> List[Dict[str, Any]]:
        """Milestones with the forecast that was current at `as_of`.

        With an `as_of`, completions recorded after that date are hidden, so a
        past pass can be replayed exactly as it would have looked.
        """
        moment = f"{as_of} 23:59:59" if as_of else "9999-12-31"
        sql = """
            SELECT m.shipment_id, m.seq, m.name, m.kind, m.planned_on,
                   CASE WHEN m.actual_on <= :day THEN m.actual_on END AS actual_on,
                   COALESCE((
                       SELECT f.forecast_on FROM milestone_forecast f
                        WHERE f.shipment_id = m.shipment_id AND f.seq = m.seq
                          AND f.recorded_at <= :moment
                        ORDER BY f.recorded_at DESC, f.id DESC LIMIT 1
                   ), m.planned_on) AS forecast_on
              FROM shipment_milestone m
        """
        params = {"moment": moment, "day": moment[:10]}
        if shipment_id is not None:
            sql += " WHERE m.shipment_id = :shipment_id"
            params["shipment_id"] = shipment_id
        return self._fetch_all(sql + " ORDER BY m.shipment_id, m.seq", params)

    def delivery_history(self) -> List[Dict[str, Any]]:
        return self._fetch_all(
            """
            SELECT v.code AS supplier, d.destination, d.mode, 0 AS via_hub,
                   d.ordered_on AS ordered, d.scheduled_on AS scheduled,
                   d.delivered_on AS delivered
              FROM supplier_delivery d JOIN supplier v ON v.id = d.supplier_id
             ORDER BY d.delivered_on
            """
        )

    def supplier_scorecards(self, as_of: str) -> List[Dict[str, Any]]:
        """Delivery record per supplier over the 12 months before `as_of`."""
        return self._fetch_all(
            """
            SELECT v.code, v.name, v.country,
                   COUNT(d.id) AS deliveries,
                   COALESCE(AVG(d.delivered_on > d.scheduled_on), 0) AS late_rate,
                   COALESCE(AVG(MAX(julianday(d.delivered_on) - julianday(d.scheduled_on), 0)), 0)
                       AS mean_days_late
              FROM supplier v
              LEFT JOIN supplier_delivery d
                ON d.supplier_id = v.id
               AND d.delivered_on < :as_of
               AND d.delivered_on >= date(:as_of, '-1 year')
             GROUP BY v.id ORDER BY late_rate DESC
            """,
            {"as_of": as_of},
        )
