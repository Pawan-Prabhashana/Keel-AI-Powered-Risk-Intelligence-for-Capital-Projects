"""Seed a realistic multi-week agent history for demos and later phases.

The story it tells, across six weekly monitor runs (2026-06-15 .. 2026-07-20)
over three real shipments from the sample equipment data:

  123456  Switchboard-1, Company A, Hamburg -> Penang
          Caught in the Hamburg port strike, then slips twice.
  123457  Switchboard-2, Company A, Hamburg -> Singapore
          Same port, same strike (the shared-port correlation), later
          rerouted via Bremerhaven and auto-resolved after a human override.
  123458  Switchboard-3, Company A, Wilhelmshaven -> Singapore
          Unaffected by the strike; picks up a tariff watch item instead.

Run standalone against the app database:

    python seed_demo.py

or as part of a fresh build:

    python setup_database.py --demo
"""

import os
import sqlite3
import sys
from typing import Dict, List, Optional

from repositories import (
    CorrelationRepo,
    FeedbackRepo,
    FindingsRepo,
    ReasoningRepo,
    RunsRepo,
)

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DB = os.getenv("DB_PATH", os.path.join(HERE, "keel.db"))

# Tables the seed owns; cleared (children first) when reset=True.
SEEDED_TABLES = [
    "correlation_member",
    "correlation_group",
    "human_feedback",
    "reasoning_trace",
    "finding_history",
    "monitor_run",
]

SHIP_1 = "123456"  # Hamburg -> Penang      (slips twice)
SHIP_2 = "123457"  # Hamburg -> Singapore   (shares the port with SHIP_1)
SHIP_3 = "123458"  # Wilhelmshaven -> Singapore

# Schedule variance (forecast minus planned, in days) as observed at each
# check, keyed by finding. This is the ONLY source of slip numbers - the
# trend analyzer differences it across runs, so the story it tells must be
# encoded here rather than in the verdict prose.
#
#   123456: on plan for three weeks, then two separate 14-day dispatch slips
#           -> incremental 14 and 14, cumulative 28.
#   123457: never leaves the plan; the strike was absorbed by the reroute.
#   123458: on plan throughout, dispatched one day early at the end.
SCHEDULE_VARIANCE_DAYS = {
    "f_base_1": 0, "f_backlog_1": 0, "f_strike_1": 0,
    "f_slip_1a": 14, "f_strike_1b": 14,
    "f_slip_1b": 28, "f_noise_1": 28,

    "f_base_2": 0, "f_backlog_2": 0, "f_strike_2": 0,
    "f_strike_2b": 0, "f_resolved_2": 0, "f_rebooked_2": 0,

    "f_base_3": 0, "f_watch_3": 0, "f_clear_3": 0,
    "f_tariff_3a": 0, "f_tariff_3b": 0, "f_ontrack_3": -1,
}

# Six weekly passes. Each finding carries the reasoning trace the agent left
# behind; `key` is a local handle used to attach feedback and correlations.
RUNS = [
    {
        "started_at": "2026-06-15 06:00:00",
        "finished_at": "2026-06-15 06:11:00",
        "notes": "Weekly baseline sweep. Nothing material.",
        "findings": [
            {
                "key": "f_base_1", "shipment_id": SHIP_1, "risk_domain": "logistics",
                "severity": 18, "confidence": 70, "is_material": 0,
                "status": "informational", "at": "2026-06-15 06:03:00",
                "verdict_text": (
                    "Baseline check. Hamburg departure window intact, no disruptive "
                    "events in the last 7 days. 11 days of float against the P6 date."
                ),
                "trace": [
                    ("tool_selected", "Pulled schedule and route for 123456.",
                     "EquipmentSchedulePlugin.get_schedule_comparison", 60),
                    ("evidence_found", "No port, customs or carrier events for Hamburg or Penang.",
                     "WebSearchPlugin.search_news", 70),
                    ("materiality_judged", "Nothing to escalate; recording a baseline.", None, 70),
                ],
            },
            {
                "key": "f_base_2", "shipment_id": SHIP_2, "risk_domain": "logistics",
                "severity": 15, "confidence": 72, "is_material": 0,
                "status": "informational", "at": "2026-06-15 06:06:00",
                "verdict_text": (
                    "Baseline check. Hamburg -> Singapore lane clear, 14 days of float."
                ),
                "trace": [
                    ("tool_selected", "Pulled schedule and route for 123457.",
                     "EquipmentSchedulePlugin.get_schedule_comparison", 62),
                    ("materiality_judged", "No material threat.", None, 72),
                ],
            },
            {
                "key": "f_base_3", "shipment_id": SHIP_3, "risk_domain": "schedule",
                "severity": 22, "confidence": 65, "is_material": 0,
                "status": "informational", "at": "2026-06-15 06:09:00",
                "verdict_text": (
                    "FAT complete, Wilhelmshaven loading slot confirmed. 4 days of "
                    "float is thin but the milestone chain is on track."
                ),
                "trace": [
                    ("evidence_found", "FAT signed off 2026-06-11; dispatch booked 2026-06-30.",
                     "EquipmentSchedulePlugin.get_schedule_comparison", 65),
                    ("materiality_judged", "Thin float noted, not material yet.", None, 65),
                ],
            },
        ],
    },
    {
        "started_at": "2026-06-22 06:00:00",
        "finished_at": "2026-06-22 06:14:00",
        "notes": "Hamburg berth backlog appears. Watching, not escalating.",
        "findings": [
            {
                "key": "f_backlog_1", "shipment_id": SHIP_1, "risk_domain": "logistics",
                "severity": 45, "confidence": 66, "is_material": 0,
                "status": "informational", "at": "2026-06-22 06:04:00",
                "verdict_text": (
                    "Hamburg container terminal reporting a 3-day berth backlog after "
                    "a ver.di warning strike. Delay is still absorbed by float."
                ),
                "trace": [
                    ("tool_selected", "Searched for port disruption news on the Hamburg lane.",
                     "WebSearchPlugin.search_news", 55),
                    ("evidence_found", "Two carrier advisories confirm a 3-day berth backlog.",
                     "WebSearchPlugin.search_news", 66),
                    ("materiality_judged", "3-day delay vs 11 days float -> not material.",
                     None, 66),
                ],
            },
            {
                "key": "f_backlog_2", "shipment_id": SHIP_2, "risk_domain": "logistics",
                "severity": 42, "confidence": 64, "is_material": 0,
                "status": "informational", "at": "2026-06-22 06:08:00",
                "verdict_text": (
                    "Same Hamburg berth backlog. 14 days of float absorbs it comfortably."
                ),
                "trace": [
                    ("evidence_found", "Same carrier advisories as 123456; shared origin port.",
                     "WebSearchPlugin.search_news", 64),
                    ("materiality_judged", "Not material at current float.", None, 64),
                ],
            },
            {
                "key": "f_watch_3", "shipment_id": SHIP_3, "risk_domain": "schedule",
                "severity": 20, "confidence": 70, "is_material": 0,
                "status": "informational", "at": "2026-06-22 06:12:00",
                "verdict_text": "Wilhelmshaven unaffected by the Hamburg backlog. On track.",
                "trace": [
                    ("materiality_judged", "Different port, no exposure.", None, 70),
                ],
            },
        ],
    },
    {
        "started_at": "2026-06-29 06:00:00",
        "finished_at": "2026-06-29 06:21:00",
        "notes": "Open-ended Hamburg strike. Two shipments escalated.",
        "findings": [
            {
                "key": "f_strike_1", "shipment_id": SHIP_1, "risk_domain": "logistics",
                "severity": 72, "confidence": 81, "is_material": 1,
                "status": "escalated", "at": "2026-06-29 06:05:00",
                "verdict_text": (
                    "ver.di has called an open-ended strike at the Port of Hamburg. "
                    "The booked slot is lost and the expected 9-day delay exceeds the "
                    "6 days of float remaining. Delivery to site is at risk."
                ),
                "trace": [
                    ("tool_selected", "Re-ran the news sweep after the backlog escalated.",
                     "WebSearchPlugin.search_news", 60),
                    ("evidence_found", "ver.di announced an open-ended strike from 2026-06-27.",
                     "WebSearchPlugin.search_news", 78),
                    ("evidence_found", "Carrier expects 9 days to clear the queue once work resumes.",
                     "WebSearchPlugin.search_news", 80),
                    ("materiality_judged", "9-day delay vs 6 days float -> material.",
                     "RiskPlugin.score_risk", 81),
                    ("verdict_written", "Escalated for human review with reroute options.",
                     None, 81),
                ],
            },
            {
                "key": "f_strike_2", "shipment_id": SHIP_2, "risk_domain": "logistics",
                "severity": 68, "confidence": 78, "is_material": 1,
                "status": "escalated", "at": "2026-06-29 06:11:00",
                "verdict_text": (
                    "Same Hamburg strike. 9-day expected delay against 8 days of "
                    "float leaves no margin; escalating alongside 123456."
                ),
                "trace": [
                    ("evidence_found", "Same root cause as 123456: Port of Hamburg strike.",
                     "WebSearchPlugin.search_news", 74),
                    ("correlation_noted", "Two portfolio shipments load at Hamburg; one root cause.",
                     None, 76),
                    ("materiality_judged", "Float no longer covers the expected delay.",
                     "RiskPlugin.score_risk", 78),
                ],
            },
            {
                "key": "f_clear_3", "shipment_id": SHIP_3, "risk_domain": "political",
                "severity": 30, "confidence": 55, "is_material": 0,
                "status": "informational", "at": "2026-06-29 06:18:00",
                "verdict_text": (
                    "German industrial action is contained to Hamburg. Wilhelmshaven "
                    "operating normally; no exposure for 123458."
                ),
                "trace": [
                    ("evidence_found", "No ver.di action reported at Wilhelmshaven.",
                     "PoliticalRiskJsonPlugin.get_country_risk", 55),
                    ("materiality_judged", "Not material.", None, 55),
                ],
            },
        ],
    },
    {
        "started_at": "2026-07-06 06:00:00",
        "finished_at": "2026-07-06 06:19:00",
        "notes": "First confirmed dispatch slip on 123456.",
        "findings": [
            {
                "key": "f_slip_1a", "shipment_id": SHIP_1, "risk_domain": "schedule",
                "severity": 66, "confidence": 84, "is_material": 1,
                "status": "escalated", "at": "2026-07-06 06:04:00",
                "verdict_text": (
                    "Slip 1 of 2. Company A moved dispatch from 2026-07-10 to "
                    "2026-07-24 (14 days). Float is exhausted; delivery to site is "
                    "now 5 days behind the P6 date."
                ),
                "trace": [
                    ("tool_selected", "Compared the supplier milestone dates against P6.",
                     "EquipmentSchedulePlugin.get_schedule_comparison", 70),
                    ("evidence_found", "Dispatch 2026-07-10 -> 2026-07-24, a 14-day movement.",
                     "EquipmentSchedulePlugin.get_schedule_comparison", 84),
                    ("materiality_judged", "Float exhausted; P6 delivery date breached by 5 days.",
                     "RiskPlugin.score_risk", 84),
                    ("verdict_written", "Escalated: first hard slip on this shipment.", None, 84),
                ],
            },
            {
                "key": "f_strike_2b", "shipment_id": SHIP_2, "risk_domain": "logistics",
                "severity": 60, "confidence": 70, "is_material": 1,
                "status": "escalated", "at": "2026-07-06 06:10:00",
                "verdict_text": (
                    "Hamburg strike continuing into a second week. Still escalated "
                    "pending a reroute decision from logistics."
                ),
                "trace": [
                    ("evidence_found", "Strike entering week two; no settlement announced.",
                     "WebSearchPlugin.search_news", 70),
                    ("materiality_judged", "Remains material until a reroute is confirmed.",
                     None, 70),
                ],
            },
            {
                "key": "f_tariff_3a", "shipment_id": SHIP_3, "risk_domain": "tariff",
                "severity": 35, "confidence": 60, "is_material": 0,
                "status": "informational", "at": "2026-07-06 06:16:00",
                "verdict_text": (
                    "Consultation opened on EU customs reclassification for switchgear "
                    "assemblies. No duty change in force; watching."
                ),
                "trace": [
                    ("evidence_found", "Consultation notice published 2026-07-02, closes 2026-08-15.",
                     "WebSearchPlugin.search_news", 60),
                    ("materiality_judged", "No cost or date impact yet.", None, 60),
                ],
            },
        ],
    },
    {
        "started_at": "2026-07-13 06:00:00",
        "finished_at": "2026-07-13 06:17:00",
        "notes": "123457 rerouted and auto-resolved after the human override.",
        "findings": [
            {
                "key": "f_resolved_2", "shipment_id": SHIP_2, "risk_domain": "logistics",
                "severity": 25, "confidence": 88, "is_material": 0,
                "status": "auto_resolved", "at": "2026-07-13 06:05:00",
                "verdict_text": (
                    "Reroute via Bremerhaven confirmed and booked for 2026-07-16. "
                    "Hamburg exposure removed; closing the escalation automatically, "
                    "consistent with the reviewer's override."
                ),
                "trace": [
                    ("evidence_found", "Booking confirmation shows Bremerhaven departure 2026-07-16.",
                     "EquipmentSchedulePlugin.get_schedule_comparison", 85),
                    ("feedback_applied", "Reviewer override on 2026-07-09 said the reroute was agreed.",
                     None, 88),
                    ("materiality_judged", "No longer material; auto-resolving.", None, 88),
                ],
            },
            {
                "key": "f_strike_1b", "shipment_id": SHIP_1, "risk_domain": "logistics",
                "severity": 58, "confidence": 76, "is_material": 1,
                "status": "escalated", "at": "2026-07-13 06:09:00",
                "verdict_text": (
                    "123456 remains on the Hamburg lane; no reroute booked. Backlog "
                    "clearing but the queue position is behind the new dispatch date."
                ),
                "trace": [
                    ("evidence_found", "Strike settled 2026-07-11; backlog clearing over ~8 days.",
                     "WebSearchPlugin.search_news", 76),
                    ("materiality_judged", "Still material against the already-slipped date.",
                     None, 76),
                ],
            },
            {
                "key": "f_tariff_3b", "shipment_id": SHIP_3, "risk_domain": "tariff",
                "severity": 55, "confidence": 62, "is_material": 0,
                "status": "informational", "at": "2026-07-13 06:15:00",
                "verdict_text": (
                    "Draft reclassification would move switchgear assemblies into a "
                    "higher duty band. Cost exposure, not a delivery-date threat."
                ),
                "trace": [
                    ("evidence_found", "Draft text raises the duty band from 2.7% to 4.1%.",
                     "WebSearchPlugin.search_news", 62),
                    ("materiality_judged", "Commercial impact only; not material to delivery.",
                     None, 62),
                ],
            },
        ],
    },
    {
        "started_at": "2026-07-20 06:00:00",
        "finished_at": "2026-07-20 06:22:00",
        "notes": "Second slip on 123456. Highest severity recorded so far.",
        "findings": [
            {
                "key": "f_slip_1b", "shipment_id": SHIP_1, "risk_domain": "schedule",
                "severity": 81, "confidence": 87, "is_material": 1,
                "status": "escalated", "at": "2026-07-20 06:04:00",
                "verdict_text": (
                    "Slip 2 of 2. Dispatch moves again, 2026-07-24 -> 2026-08-07 "
                    "(14 more days). Cumulative slip is 28 days and delivery to site "
                    "is 19 days behind P6. Two slips in three weeks from the same "
                    "supplier is now a pattern, not a one-off."
                ),
                "trace": [
                    ("tool_selected", "Compared supplier milestones against P6 and prior findings.",
                     "EquipmentSchedulePlugin.get_schedule_comparison", 72),
                    ("evidence_found", "Second dispatch movement: 2026-07-24 -> 2026-08-07.",
                     "EquipmentSchedulePlugin.get_schedule_comparison", 85),
                    ("history_compared", "Prior slip on 2026-07-06 was also 14 days; same supplier.",
                     None, 86),
                    ("materiality_judged", "Cumulative 28-day slip, 19 days past P6 -> material.",
                     "RiskPlugin.score_risk", 87),
                    ("verdict_written", "Escalated with a recommendation to review Company C.",
                     None, 87),
                ],
            },
            {
                "key": "f_noise_1", "shipment_id": SHIP_1, "risk_domain": "political",
                "severity": 40, "confidence": 58, "is_material": 0,
                "status": "informational", "at": "2026-07-20 06:12:00",
                "verdict_text": (
                    "Malaysian federal budget debate mentions port levies. No draft "
                    "measure affects Penang discharge for this cargo class."
                ),
                "trace": [
                    ("evidence_found", "Two op-eds, no legislative text.",
                     "PoliticalRiskJsonPlugin.get_country_risk", 58),
                    ("materiality_judged", "Speculative; recording as informational.", None, 58),
                ],
            },
            {
                # Puts 123457 back on the Hamburg lane in the same run as
                # 123456's slip, so the shared-port cluster is real and
                # detectable in the LATEST pass, not only in historical ones.
                "key": "f_rebooked_2", "shipment_id": SHIP_2, "risk_domain": "logistics",
                "severity": 62, "confidence": 74, "is_material": 1,
                "status": "escalated", "at": "2026-07-20 06:16:00",
                "verdict_text": (
                    "The Bremerhaven slot was cancelled by the carrier and the booking "
                    "reverted to Hamburg for the 2026-07-29 sailing. Hamburg queue "
                    "exposure is back on this shipment."
                ),
                "trace": [
                    ("evidence_found", "Carrier cancelled the Bremerhaven booking on 2026-07-18.",
                     "EquipmentSchedulePlugin.get_schedule_comparison", 74),
                    ("correlation_noted", "Back on the same Hamburg lane as 123456.", None, 72),
                    ("materiality_judged", "Hamburg backlog again threatens the delivery date.",
                     "RiskPlugin.score_risk", 74),
                ],
            },
            {
                "key": "f_ontrack_3", "shipment_id": SHIP_3, "risk_domain": "schedule",
                "severity": 28, "confidence": 74, "is_material": 0,
                "status": "informational", "at": "2026-07-20 06:20:00",
                "verdict_text": (
                    "123458 dispatched on time from Wilhelmshaven. Only the tariff "
                    "watch item remains open."
                ),
                "trace": [
                    ("evidence_found", "Dispatch confirmed 2026-07-17, one day early.",
                     "EquipmentSchedulePlugin.get_schedule_comparison", 74),
                    ("materiality_judged", "On track.", None, 74),
                ],
            },
        ],
    },
]

# Human decisions on escalated findings, keyed to the findings above.
FEEDBACK = [
    {
        "finding_key": "f_strike_1", "decision": "approved",
        "at": "2026-06-29 14:10:00", "corrected_is_material": None,
        "reviewer_note": (
            "Agreed. Strike is real and float will not cover it. Logistics is "
            "pricing a Bremerhaven reroute for both Hamburg shipments."
        ),
    },
    {
        "finding_key": "f_strike_2b", "decision": "overridden",
        "at": "2026-07-09 09:35:00", "corrected_is_material": 0,
        "reviewer_note": (
            "Reroute through Bremerhaven was agreed on 2026-07-08 and is not yet "
            "visible in the schedule feed. Not material for 123457."
        ),
    },
    {
        "finding_key": "f_noise_1", "decision": "dismissed",
        "at": "2026-07-21 08:20:00", "corrected_is_material": None,
        "reviewer_note": "Budget-debate commentary, no measure. Do not raise this again.",
    },
]

# Cross-shipment root causes.
CORRELATIONS = [
    {
        "cause_type": "shared_port",
        "cause_label": "Port of Hamburg - ver.di open-ended strike",
        "at": "2026-06-29 06:25:00",
        "finding_keys": [
            "f_backlog_1", "f_backlog_2", "f_strike_1", "f_strike_2",
            "f_strike_2b", "f_strike_1b", "f_rebooked_2",
        ],
    },
    {
        "cause_type": "shared_supplier",
        "cause_label": "Company A (111111) - repeated dispatch slips",
        "at": "2026-07-20 06:30:00",
        # Only the supplier-caused slips belong here; the Hamburg findings are
        # the port's doing and live in the shared_port group above.
        "finding_keys": ["f_slip_1a", "f_slip_1b"],
    },
]


def _clear(conn: sqlite3.Connection):
    """Removes previously seeded rows so the seed stays idempotent."""
    for table in SEEDED_TABLES:
        conn.execute(f"DELETE FROM {table}")
    # sqlite_sequence only exists once an AUTOINCREMENT table has been created.
    has_sequence = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='sqlite_sequence'"
    ).fetchone()
    if has_sequence:
        conn.execute(
            "DELETE FROM sqlite_sequence WHERE name IN (%s)"
            % ",".join("?" * len(SEEDED_TABLES)),
            SEEDED_TABLES,
        )
    conn.commit()


def seed_demo_history(
    db_path: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
    reset: bool = True,
) -> Dict[str, int]:
    """Inserts the demo agent history and returns row counts per table.

    Args:
        db_path: SQLite file to seed. Defaults to DB_PATH / keel.db. Ignored
            when `conn` is given.
        conn: An open connection to reuse. The caller keeps ownership and is
            responsible for committing and closing it.
        reset: Clear the agent-memory tables first (default). Set False to
            append to whatever is already there.

    Returns:
        {"monitor_run": n, "finding_history": n, ...}
    """
    owns_conn = conn is None
    if owns_conn:
        conn = sqlite3.connect(db_path or DEFAULT_DB)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")

    try:
        if reset:
            _clear(conn)

        runs = RunsRepo(conn=conn)
        findings = FindingsRepo(conn=conn)
        reasoning = ReasoningRepo(conn=conn)
        feedback = FeedbackRepo(conn=conn)
        correlations = CorrelationRepo(conn=conn)

        finding_ids: Dict[str, int] = {}

        for spec in RUNS:
            run_id = runs.create(
                shipments_checked=len({f["shipment_id"] for f in spec["findings"]}),
                items_promoted=sum(1 for f in spec["findings"] if f["status"] == "escalated"),
                status="complete",
                notes=spec["notes"],
                started_at=spec["started_at"],
                finished_at=spec["finished_at"],
                created_at=spec["started_at"],
            )

            for spec_finding in spec["findings"]:
                finding_id = findings.create(
                    shipment_id=spec_finding["shipment_id"],
                    risk_domain=spec_finding["risk_domain"],
                    severity=spec_finding["severity"],
                    confidence=spec_finding["confidence"],
                    verdict_text=spec_finding["verdict_text"],
                    is_material=spec_finding["is_material"],
                    status=spec_finding["status"],
                    monitor_run_id=run_id,
                    schedule_variance_days=SCHEDULE_VARIANCE_DAYS.get(spec_finding["key"]),
                    created_at=spec_finding["at"],
                )
                finding_ids[spec_finding["key"]] = finding_id

                reasoning.create_many(
                    finding_id,
                    [
                        {
                            "stage": stage,
                            "content": content,
                            "tool_used": tool_used,
                            "confidence_at_step": confidence,
                            # The demo chain represents what the agent itself
                            # reported during the pass.
                            "origin": "agent",
                        }
                        for stage, content, tool_used, confidence in spec_finding["trace"]
                    ],
                    created_at=spec_finding["at"],
                )

        for spec_feedback in FEEDBACK:
            feedback.create(
                finding_id=finding_ids[spec_feedback["finding_key"]],
                decision=spec_feedback["decision"],
                reviewer_note=spec_feedback["reviewer_note"],
                corrected_is_material=spec_feedback["corrected_is_material"],
                created_at=spec_feedback["at"],
            )

        for spec_group in CORRELATIONS:
            group_id = correlations.create_group(
                cause_type=spec_group["cause_type"],
                cause_label=spec_group["cause_label"],
                created_at=spec_group["at"],
            )
            correlations.add_members(
                group_id,
                [finding_ids[k] for k in spec_group["finding_keys"]],
                created_at=spec_group["at"],
            )
            # shipment_count / max_severity are derived from the members.
            correlations.refresh_stats(group_id)

        conn.commit()

        return {
            table: conn.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            for table in reversed(SEEDED_TABLES)
        }
    finally:
        if owns_conn:
            conn.close()


def backfill_schedule_variance(
    db_path: Optional[str] = None,
    conn: Optional[sqlite3.Connection] = None,
    only_null: bool = True,
) -> int:
    """One-time backfill of schedule_variance_days on already-seeded rows.

    Databases seeded before the column existed have NULL variance, so the
    trend analyzer sees no slips. This walks the same run specs and sets the
    value on the matching rows, identified by shipment + domain + timestamp.

    Args:
        db_path: SQLite file to backfill. Ignored when `conn` is given.
        conn: An open connection to reuse (caller commits and closes).
        only_null: Leave rows that already carry a variance alone (default).

    Returns:
        The number of rows updated.
    """
    owns_conn = conn is None
    if owns_conn:
        conn = sqlite3.connect(db_path or DEFAULT_DB)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON;")

    try:
        updated = 0
        for spec in RUNS:
            for spec_finding in spec["findings"]:
                variance = SCHEDULE_VARIANCE_DAYS.get(spec_finding["key"])
                if variance is None:
                    continue

                sql = """
                    UPDATE finding_history
                       SET schedule_variance_days = ?
                     WHERE shipment_id = ? AND risk_domain = ? AND created_at = ?
                """
                if only_null:
                    sql += " AND schedule_variance_days IS NULL"

                cursor = conn.execute(sql, (
                    variance,
                    spec_finding["shipment_id"],
                    spec_finding["risk_domain"],
                    spec_finding["at"],
                ))
                updated += cursor.rowcount

        conn.commit()
        print(f"Backfilled schedule_variance_days on {updated} finding(s)")
        return updated
    finally:
        if owns_conn:
            conn.close()


def main():
    """Seeds the app database, or backfills variance with --backfill."""
    if "--backfill" in sys.argv:
        backfill_schedule_variance()
        return

    counts = seed_demo_history()
    print(f"Demo agent history seeded into {DEFAULT_DB}")
    for table, count in counts.items():
        print(f"  {table:<25} {count} rows")


if __name__ == "__main__":
    main()
