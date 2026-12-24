"""Builds the demo database by replaying eight weeks of monitoring.

The portfolio and the web agents' conclusions are scripted (demo/scenario.py).
Everything derived from them, from forecasts and escalations to clusters and
learned adjustments, is produced by the same services that run in production.

    python -m demo.seed            # build if the database is empty
    python -m demo.seed --reset    # rebuild, keeping the old file as a backup
"""

import argparse
import logging
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Dict, Optional

import numpy as np

from config.settings import Settings, get_settings
from demo import scenario
from repositories import FindingsRepo
from services.monitor import MonitorService
from utils.db import connect, ensure_database

logger = logging.getLogger(__name__)

MILESTONES = [
    ("Engineering approved", "engineering"),
    ("Manufacturing complete", "manufacturing"),
    ("Factory acceptance test", "testing"),
    ("Dispatched", "dispatch"),
    ("Arrived at destination port", "transit"),
    ("Delivered to site", "delivery"),
]
HISTORY_DAYS = 800
DELIVERIES_PER_SUPPLIER = 46


def _stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _seed_reference(conn) -> None:
    conn.executemany(
        "INSERT INTO project (code, name, country, city, latitude, longitude, delay_cost_per_day)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)", scenario.PROJECTS)
    conn.executemany(
        "INSERT INTO supplier (code, name, country, city, latitude, longitude)"
        " VALUES (?, ?, ?, ?, ?, ?)", [s[:6] for s in scenario.SUPPLIERS])
    conn.executemany(
        "INSERT INTO port (code, name, country, latitude, longitude) VALUES (?, ?, ?, ?, ?)",
        scenario.PORTS)


def _seed_deliveries(conn, now: datetime) -> None:
    rng = np.random.default_rng(404)
    countries = [p[2] for p in scenario.PROJECTS]
    for supplier_id, supplier in enumerate(scenario.SUPPLIERS, start=1):
        late_rate, typical = supplier[6], supplier[7]
        for _ in range(DELIVERIES_PER_SUPPLIER):
            scheduled = now - timedelta(days=int(rng.integers(5, HISTORY_DAYS)))
            if rng.random() < late_rate:
                delay = 1 + int(rng.lognormal(np.log(typical), 0.6))
            else:
                delay = -int(rng.integers(0, 6))
            delivered = scheduled + timedelta(days=delay)
            if delivered >= now:
                continue
            ordered = scheduled - timedelta(days=int(rng.integers(110, 330)))
            conn.execute(
                "INSERT INTO supplier_delivery (supplier_id, destination, mode, ordered_on,"
                " scheduled_on, delivered_on, value_usd, weight_kg)"
                " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (supplier_id, str(rng.choice(countries)),
                 str(rng.choice(["ocean", "ocean", "ocean", "air", "road"])),
                 ordered.date().isoformat(), scheduled.date().isoformat(),
                 delivered.date().isoformat(), round(float(rng.lognormal(13.2, 0.9)), 2),
                 round(float(rng.lognormal(9.6, 0.8)), 1)))


def _seed_shipments(conn, now: datetime) -> None:
    project_ids = {p[0]: i for i, p in enumerate(scenario.PROJECTS, start=1)}
    supplier_ids = {s[0]: i for i, s in enumerate(scenario.SUPPLIERS, start=1)}

    for spec in scenario.SHIPMENTS:
        need = now + timedelta(days=spec["need_in"])
        finish = need - timedelta(days=spec["float"])
        ordered = finish - timedelta(days=sum(spec["durations"]))
        conn.execute(
            "INSERT INTO shipment (id, project_id, supplier_id, equipment, category, mode,"
            " origin_port, destination_port, incoterm, value_usd, weight_kg, order_lines,"
            " ordered_on, needed_on) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (spec["id"], project_ids[spec["project"]], supplier_ids[spec["supplier"]],
             spec["equipment"], spec["category"], spec["mode"], *spec["route"],
             spec["incoterm"], spec["value"], spec["weight"], spec["lines"],
             ordered.date().isoformat(), need.date().isoformat()))

        planned, moment = [], ordered
        for days in spec["durations"]:
            moment += timedelta(days=days)
            planned.append(moment)

        # Forecast changes, oldest first, each recorded the afternoon before a pass.
        current = list(planned)
        revisions = [(ordered, list(planned))]
        for weeks_ago, first, days in sorted(spec["slips"], reverse=True):
            told = now - timedelta(days=7 * weeks_ago) - timedelta(hours=14)
            for i in range(first - 1, len(current)):
                if current[i] > told:
                    current[i] += timedelta(days=days)
            revisions.append((told, list(current)))

        for i, (name, kind) in enumerate(MILESTONES):
            done = current[i] < now - timedelta(days=1)
            conn.execute(
                "INSERT INTO shipment_milestone (shipment_id, seq, name, kind, planned_on,"
                " actual_on) VALUES (?, ?, ?, ?, ?, ?)",
                (spec["id"], i + 1, name, kind, planned[i].date().isoformat(),
                 current[i].date().isoformat() if done else None))
        for told, dates in revisions:
            conn.executemany(
                "INSERT INTO milestone_forecast (shipment_id, seq, forecast_on, recorded_at)"
                " VALUES (?, ?, ?, ?)",
                [(spec["id"], i + 1, d.date().isoformat(), _stamp(told))
                 for i, d in enumerate(dates)])


def _replay(settings: Settings, now: datetime) -> None:
    monitor = MonitorService(settings)
    findings = FindingsRepo(str(settings.db_path))
    reviews: Dict[int, list] = {}
    for weeks_ago, *review in scenario.REVIEWS:
        reviews.setdefault(weeks_ago, []).append(review)

    for weeks_ago in sorted(scenario.JUDGMENTS, reverse=True):
        moment = now - timedelta(days=7 * weeks_ago)
        judgments = [
            {
                "shipment_id": j["shipment"], "risk_domain": j["domain"],
                "severity": j["severity"], "confidence": j["confidence"],
                "is_material": j["material"], "verdict_text": j["verdict"],
                "why_material": j.get("why"), "source": "agent",
                "evidence": [{"tool": "web_search", "source": "demo scenario",
                              "snippet": j["evidence"]}],
            }
            for j in scenario.JUDGMENTS[weeks_ago]
        ]
        run_id = monitor.run(as_of=moment.date().isoformat(), judgments=judgments,
                             at=_stamp(moment), notes="Demo replay.")
        for shipment_id, domain, decision, note in reviews.get(weeks_ago, []):
            finding = next(f for f in findings.list_for_run(run_id)
                           if (f["shipment_id"], f["risk_domain"]) == (shipment_id, domain))
            monitor.memory.record_feedback(
                finding["id"], decision, reviewer_note=note,
                created_at=_stamp(moment + timedelta(hours=26)))


def seed(settings: Settings, now: Optional[datetime] = None) -> None:
    """Fills an empty database with the demo portfolio and its history."""
    now = now or datetime.now(UTC).replace(tzinfo=None)
    conn = connect(str(settings.db_path))
    try:
        _seed_reference(conn)
        _seed_deliveries(conn, now)
        _seed_shipments(conn, now)
        conn.commit()
    finally:
        conn.close()
    _replay(settings, now)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--reset", action="store_true", help="rebuild from scratch")
    args = parser.parse_args()
    settings = get_settings()
    path = Path(settings.db_path)
    if args.reset and path.exists():
        backup = path.with_suffix(f".{datetime.now():%Y%m%d-%H%M%S}.bak")
        path.rename(backup)
        for suffix in ("-wal", "-shm"):
            Path(f"{path}{suffix}").unlink(missing_ok=True)
        print(f"Kept the old database as {backup}")
    if ensure_database(str(path)):
        seed(settings)
        print(f"Demo portfolio ready at {path}")
    else:
        print(f"{path} already has data. Use --reset to rebuild it.")


if __name__ == "__main__":
    main()
