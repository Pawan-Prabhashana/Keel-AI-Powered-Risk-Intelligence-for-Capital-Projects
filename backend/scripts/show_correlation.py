"""Show cross-shipment correlation over the latest seeded run.

Prints:
  (a) each correlation group - cause, headline, members, group severity
  (b) the escalation queue BEFORE and AFTER the visibility boost, proving
      the cluster moved up and no action changed
  (c) one member's reasoning chain, including the CORRELATION step

    python scripts/show_correlation.py          # temp copy of keel.db
    python scripts/show_correlation.py --live   # keel.db itself
"""

import os
import shutil
import sys
import tempfile

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from repositories import FindingsRepo  # noqa: E402
from services.correlation_engine import (  # noqa: E402
    CORRELATION_PRIORITY_BOOST,
    MIN_GROUP_SIZE,
    MIN_MEMBER_SEVERITY,
)
from services.memory_service import MemoryService  # noqa: E402
from show_reasoning import rebuild_traces  # noqa: E402

DEFAULT_DB = os.getenv("DB_PATH", os.path.join(BACKEND_DIR, "keel.db"))


def _wrap(text, width=92):
    words, lines, current = (text or "").split(), [], ""
    for word in words:
        if len(current) + len(word) + 1 > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines or [""]


def snapshot_queue(memory, run_id):
    """Grabs the queue as (finding_id, shipment, domain, status, priorities)."""
    return [
        {
            "finding_id": item["finding_id"],
            "shipment_id": item["shipment_id"],
            "risk_domain": item["risk_domain"],
            "status": "escalated",
            "priority": item["priority"],
            "boost": item["correlation_boost"],
            "effective": item["effective_priority"],
            "reason_code": item["reason_code"],
        }
        for item in memory.get_open_escalations(run_id=run_id)
    ]


def print_queue(title, queue, clustered_findings=()):
    """Prints a queue snapshot, marking the correlated members."""
    print(f"  {title}")
    print(f"    {'#':<3} {'finding':<8} {'shipment':<10} {'domain':<11} "
          f"{'status':<12} {'pri':>4} {'boost':>6} {'eff':>5}")
    print("    " + "-" * 74)
    for position, item in enumerate(queue, start=1):
        marker = "  <-- cluster" if item["finding_id"] in clustered_findings else ""
        print(f"    {position:<3} #{item['finding_id']:<7} {item['shipment_id']:<10} "
              f"{item['risk_domain']:<11} {item['status']:<12} "
              f"{item['priority']:>4} {item['boost']:>6} {item['effective']:>5}{marker}")
    if not queue:
        print("    (empty)")
    print()


def main():
    live = "--live" in sys.argv

    if live:
        db_path = DEFAULT_DB
        print(f"Running against the live database: {db_path}\n")
    else:
        db_path = os.path.join(tempfile.mkdtemp(prefix="keel_correlation_"), "keel.db")
        shutil.copyfile(DEFAULT_DB, db_path)
        print(f"Running against a temp copy of {DEFAULT_DB}")
        print(f"  copy: {db_path}\n")

    memory = MemoryService(db_path)
    findings_repo = FindingsRepo(db_path)

    run = memory.runs.latest()
    run_id = run["id"]

    print("=" * 100)
    print("CONSTANTS")
    print("=" * 100)
    print(f"  MIN_GROUP_SIZE              {MIN_GROUP_SIZE}")
    print(f"  MIN_MEMBER_SEVERITY         {MIN_MEMBER_SEVERITY}")
    print(f"  CORRELATION_PRIORITY_BOOST  {CORRELATION_PRIORITY_BOOST}")
    print()

    # The seeded findings predate the escalation policy, so score them first -
    # otherwise every priority is 0 and "before" means nothing.
    rebuild_traces(db_path)

    # Start from a clean slate so BEFORE really is before.
    findings_repo.clear_correlation_boosts(run_id)
    before = snapshot_queue(memory, run_id)
    before_by_id = {item["finding_id"]: item for item in before}

    print("=" * 100)
    print(f"(a) CORRELATION GROUPS IN THE LATEST RUN (run {run_id}, "
          f"started {run['started_at'][:10]})")
    print("=" * 100)

    groups = memory.analyze_correlations(run_id)
    if not groups:
        print("  No correlation groups detected.\n")
    clustered = set()

    for group in groups:
        print(f"\n  [{group['cause_type']}] {group['cause_label']}")
        for line in _wrap(group["headline"], 88):
            print(f"    {line}")
        print(f"    group severity : {group['severity']} (max of members)")
        print(f"    shipments      : {group['shipment_count']} "
              f"({', '.join(group['shipment_ids'])})")
        print(f"    dominant domain: {group['dominant_domain']}")
        print(f"    members:")
        for member in group["members"]:
            clustered.add(member["finding_id"])
            print(f"      #{member['finding_id']:<4} {member['shipment_id']:<10} "
                  f"{member['risk_domain']:<11} severity {member['severity']:>3}  "
                  f"{member['status']}")
    print()

    print("=" * 100)
    print("(b) ESCALATION QUEUE, BEFORE AND AFTER THE CORRELATION BOOST")
    print("=" * 100)
    after = snapshot_queue(memory, run_id)
    print_queue("BEFORE correlation", before, clustered)
    print_queue("AFTER correlation", after, clustered)

    print("  ACTION CHECK - did correlation change any finding's action?")
    changed = []
    for item in after:
        prior = before_by_id.get(item["finding_id"])
        if prior and (prior["status"] != item["status"]
                      or prior["priority"] != item["priority"]
                      or prior["reason_code"] != item["reason_code"]):
            changed.append(item["finding_id"])

    all_before = {f["id"]: f for f in findings_repo.list_for_run(run_id, limit=500)}
    print(f"    findings in run           : {len(all_before)}")
    print(f"    queue length before/after : {len(before)} / {len(after)}")
    print(f"    statuses changed          : {len(changed)}")
    print(f"    policy priorities changed : {len(changed)}")
    print(f"    reason codes changed      : {len(changed)}")
    if before and after:
        print(f"    top of queue              : "
              f"#{before[0]['finding_id']} ({before[0]['shipment_id']}) -> "
              f"#{after[0]['finding_id']} ({after[0]['shipment_id']})")
    print()

    if not clustered:
        print("=" * 100)
        print(f"Database: {db_path}")
        return

    print("=" * 100)
    print("(c) REASONING CHAIN OF A CLUSTER MEMBER")
    print("=" * 100)

    member_id = sorted(clustered)[0]
    panel = memory.get_escalation_with_reasoning(member_id)
    print(f"  Shipment {panel['shipment_id']} | {panel['risk_domain']} | "
          f"severity {panel['severity']} | status {panel['status'].upper()}")
    print(f"  Priority {panel['decision']['priority']} + correlation boost "
          f"{panel['correlation']['boost']} = {panel['correlation']['effective_priority']}")
    print(f"  In groups: "
          f"{[g['cause_label'] for g in panel['correlation']['groups']]}\n")

    for step in panel["reasoning"]:
        meta = []
        if step["tool_used"]:
            meta.append(step["tool_used"])
        if step["confidence_at_step"] is not None:
            meta.append(f"confidence {step['confidence_at_step']}")
        suffix = f"  ({' / '.join(meta)})" if meta else ""
        marker = "  <-- correlation" if step["stage"] == "correlation" else ""

        print(f"  {step['step_index']}. [{step['stage'].upper()}][{step['origin']}]"
              f"{suffix}{marker}")
        for line in _wrap(step["content"]):
            print(f"       {line}")
        print()

    view = memory.get_portfolio_view()
    print("=" * 100)
    print("PORTFOLIO VIEW (what phase 9 renders)")
    print("=" * 100)
    print(f"  run {view['run']['id']}  |  findings {view['counts']['findings']}  |  "
          f"escalations {view['counts']['escalations']}  |  "
          f"correlation groups {view['counts']['correlation_groups']}  |  "
          f"correlated shipments {view['counts']['correlated_shipments']} "
          f"({', '.join(view['correlated_shipments'])})")

    print("=" * 100)
    print(f"Database: {db_path}")


if __name__ == "__main__":
    main()
