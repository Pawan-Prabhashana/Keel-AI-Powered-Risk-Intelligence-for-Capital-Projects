"""Run the escalation policy over every seeded finding and show the queue.

Re-decides each finding on record using its shipment's trend picture, writes
the decision back (status, reason code, rationale, priority), then prints the
approval queue a human would actually work through.

    python scripts/show_escalations.py          # against a temp copy of keel.db
    python scripts/show_escalations.py --live   # against keel.db itself
"""

import os
import shutil
import sys
import tempfile

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from repositories import FindingsRepo  # noqa: E402
from services import escalation_policy  # noqa: E402
from services.escalation_policy import decide  # noqa: E402
from services.memory_service import MemoryService  # noqa: E402
from services.trend_analyzer import TrendAnalyzer  # noqa: E402

DEFAULT_DB = os.getenv("DB_PATH", os.path.join(BACKEND_DIR, "keel.db"))

# Seeded findings predate the source column; they came from the agents.
ASSUMED_SOURCE = "agent"


def print_constants():
    """Prints the tunable bands the policy ran with."""
    print("=" * 100)
    print("POLICY CONSTANTS")
    print("=" * 100)
    for name in (
        "SEVERITY_HIGH", "SEVERITY_LOW", "CONFIDENCE_HIGH", "NEAR_PEAK_MARGIN",
        "HEURISTIC_CONFIDENCE_CEILING", "ESCALATE_PRIORITY_FLOOR",
        "INFORM_PRIORITY_CEILING", "PRIORITY_MATERIAL_BOOST",
        "PRIORITY_REPEATED_SLIP_BOOST", "PRIORITY_ACCELERATING_BOOST",
        "PRIORITY_UNCERTAINTY_BOOST", "PRIORITY_CHRONIC_BOOST",
    ):
        print(f"  {name:<32} {getattr(escalation_policy, name)}")
    print()


def rescore(db_path):
    """Applies the policy to every finding on record. Returns the decisions."""
    findings_repo = FindingsRepo(db_path)
    analyzer = TrendAnalyzer(db_path)

    decisions = []
    for shipment_id in findings_repo.distinct_shipments():
        trends = analyzer.analyze(shipment_id)

        # Oldest first, so each finding is judged against the history that
        # existed before it - the same order a live pass would see.
        for row in reversed(findings_repo.list_for_shipment(shipment_id, limit=200)):
            finding = {
                "shipment_id": row["shipment_id"],
                "risk_domain": row["risk_domain"],
                "severity": row["severity"],
                "confidence": row["confidence"],
                "is_material": row["is_material"],
                "source": ASSUMED_SOURCE,
            }
            decision = decide(finding, trends)

            findings_repo.apply_decision(
                row["id"],
                status=decision["status"],
                escalation_reason=decision["reason_code"],
                escalation_rationale=decision["rationale"],
                escalation_priority=decision["priority"],
            )
            decisions.append((row, finding, decision))

    return decisions


def print_decisions(decisions):
    """Prints one line per finding with the decision it received."""
    print("=" * 100)
    print("POLICY DECISIONS OVER EVERY SEEDED FINDING")
    print("=" * 100)
    print("NOTE: this re-scores history, so each finding is judged against the shipment's")
    print("      FULL trend picture, including reviews and peaks recorded after it. A live")
    print("      pass only ever sees the history that existed at the time.")
    print()
    print(f"{'ship':<8}{'domain':<11}{'sev':>4}{'conf':>6}{'mat':>5}  "
          f"{'source':<10}{'action':<14}{'reason_code':<28}{'pri':>4}")
    print("-" * 100)

    current_shipment = None
    for row, finding, decision in decisions:
        if row["shipment_id"] != current_shipment:
            current_shipment = row["shipment_id"]
            print()
        print(
            f"{row['shipment_id']:<8}{row['risk_domain']:<11}"
            f"{row['severity']:>4}{row['confidence']:>6}{row['is_material']:>5}  "
            f"{finding['source']:<10}{decision['action']:<14}"
            f"{decision['reason_code']:<28}{decision['priority']:>4}"
        )
        print(f"          -> {decision['rationale']}")
    print()


def print_queue(memory, title, **kwargs):
    """Prints an escalation queue as a human would see it."""
    print("=" * 100)
    print(title)
    print("=" * 100)

    queue = memory.get_open_escalations(**kwargs)
    if not queue:
        print("  No decisions required.\n")
        return

    for position, item in enumerate(queue, start=1):
        print(
            f"  {position}. [priority {item['priority']:>3}] shipment {item['shipment_id']} "
            f"- {item['risk_domain']} (severity {item['severity']}, "
            f"confidence {item['confidence']}, "
            f"{'material' if item['is_material'] else 'not material'})"
        )
        print(f"     {item['reason_code']}")
        print(f"     {item['rationale']}")
        if item["verdict_text"]:
            print(f"     verdict: {item['verdict_text'][:96]}...")
        print(f"     finding #{item['finding_id']}, run {item['monitor_run_id']}, "
              f"{item['created_at'][:10]}")
        print()


def main():
    live = "--live" in sys.argv

    if live:
        db_path = DEFAULT_DB
        print(f"Running against the live database: {db_path}\n")
    else:
        db_path = os.path.join(tempfile.mkdtemp(prefix="keel_escalation_"), "keel.db")
        shutil.copyfile(DEFAULT_DB, db_path)
        print(f"Running against a temp copy of {DEFAULT_DB}")
        print(f"  copy: {db_path}\n")

    memory = MemoryService(db_path)

    print_constants()
    decisions = rescore(db_path)
    print_decisions(decisions)

    actions = {}
    for _, _, decision in decisions:
        actions[decision["action"]] = actions.get(decision["action"], 0) + 1
    print("=" * 100)
    print("TOTALS")
    print("=" * 100)
    for action in ("escalate", "inform", "auto_resolve"):
        print(f"  {action:<14} {actions.get(action, 0)}")
    print()

    print_queue(memory, "ESCALATION QUEUE - LATEST RUN ONLY (what get_open_escalations returns)")
    print_queue(
        memory,
        "ESCALATION QUEUE - ALL RUNS (portfolio backlog)",
        latest_run_only=False,
    )

    print(f"Database: {db_path}")


if __name__ == "__main__":
    main()
