"""Show the feedback loop closing: what the system learned, and what changes.

Three parts:

  (a) the learning summary derived from the seeded feedback
  (b) a suppressed domain on 123457, judged BEFORE and AFTER new evidence -
      proving the guardrail lets a worse risk straight back through
  (c) the reasoning chain of a feedback-adjusted finding, FEEDBACK step included

    python scripts/show_feedback_learning.py          # temp copy of keel.db
    python scripts/show_feedback_learning.py --live   # keel.db itself
"""

import os
import shutil
import sys
import tempfile

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.escalation_policy import decide  # noqa: E402
from services.memory_service import MemoryService  # noqa: E402
from services.reasoning_recorder import (  # noqa: E402
    TRIAGE,
    ReasoningRecorder,
    build_chain,
)

DEFAULT_DB = os.getenv("DB_PATH", os.path.join(BACKEND_DIR, "keel.db"))

SHIPMENT = "123457"
DOMAIN = "logistics"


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


def print_learning_summary(memory, title):
    """(a) what the system has learned so far."""
    print("=" * 100)
    print(title)
    print("=" * 100)

    summary = memory.get_learning_summary()
    print(f"  active profiles: {summary['active_profile_count']}  "
          f"by stance: {summary['by_stance']}")

    if not summary["profiles"]:
        print("  Nothing learned yet.\n")
        return

    for profile in summary["profiles"]:
        print(f"\n  {profile['shipment_id']} / {profile['domain']}")
        print(f"    stance     : {profile['suggested_stance']}")
        print(f"    delta      : {profile['suggested_confidence_delta']:+d} confidence points")
        print(f"    signals    : {profile['dispositions']} "
              f"({profile['correction_count']} correction(s), "
              f"{profile['approval_count']} approval(s))")
        print(f"    guardrail  : voided above severity {profile['baseline_severity']}"
              f" or a slip after {(profile['since'] or '-')[:10]}")
        print(f"    evidence   : human_feedback ids {profile['evidence']}")
        for line in _wrap(f"rationale  : {profile['rationale']}", 88):
            print(f"    {line}")
    print()


def print_decision(label, decision):
    """Prints one policy decision with its effective-vs-reported confidence."""
    inputs = decision["inputs"]
    print(f"  {label}")
    print(f"    action        : {decision['action'].upper()}  "
          f"({decision['reason_code']}, priority {decision['priority']})")
    print(f"    confidence    : reported {inputs['reported_confidence']} -> "
          f"effective {inputs['effective_confidence']} "
          f"(feedback delta {inputs['feedback_delta']:+d}, "
          f"stance {inputs['feedback_stance']})")
    print(f"    guardrail     : "
          f"{'TRIPPED - new evidence outranks the adjustment' if inputs['feedback_guardrail_tripped'] else 'holding (no new evidence)'}")
    for line in _wrap(f"rationale     : {decision['rationale']}", 88):
        print(f"    {line}")
    print()


def add_second_correction(memory):
    """Gives 123457 a second logistics correction so the stance hardens."""
    run_id = memory.start_run(notes="Feedback demo: second correction")
    finding_id = memory.record_finding(
        run_id, SHIPMENT, DOMAIN, 58, 72,
        "Hamburg backlog flagged again on the rerouted lane.",
        is_material=1, status="escalated", schedule_variance_days=0,
    )
    memory.finish_run(run_id, shipments_checked=1, items_promoted=1)

    result = memory.record_feedback(
        finding_id, "overridden",
        reviewer_note="Still routed via Bremerhaven. Stop raising Hamburg for this one.",
        corrected_is_material=0,
    )
    return finding_id, result


def main():
    live = "--live" in sys.argv

    if live:
        db_path = DEFAULT_DB
        print(f"Running against the live database: {db_path}\n")
    else:
        db_path = os.path.join(tempfile.mkdtemp(prefix="keel_feedback_"), "keel.db")
        shutil.copyfile(DEFAULT_DB, db_path)
        print(f"Running against a temp copy of {DEFAULT_DB}")
        print(f"  copy: {db_path}\n")

    memory = MemoryService(db_path)

    # (a) what the seed alone taught it
    print_learning_summary(memory, "(a) LEARNING SUMMARY FROM THE SEED")

    print("=" * 100)
    print("    A second reviewer correction lands on 123457 logistics...")
    print("=" * 100)
    add_second_correction(memory)
    print()
    print_learning_summary(memory, "(a2) LEARNING SUMMARY AFTER THE SECOND CORRECTION")

    # (b) before and after new evidence
    profile = memory.get_feedback_profile(SHIPMENT, DOMAIN)
    trends = memory.get_shipment_trends(SHIPMENT)
    baseline = profile["baseline_severity"]

    print("=" * 100)
    print(f"(b) THE SAME SUPPRESSED DOMAIN, BEFORE AND AFTER NEW EVIDENCE")
    print(f"    ({SHIPMENT} / {DOMAIN}, human last accepted severity {baseline})")
    print("=" * 100)

    quiet = {
        "shipment_id": SHIPMENT, "risk_domain": DOMAIN,
        "severity": baseline - 5, "confidence": 70, "is_material": 0, "source": "agent",
    }
    before = decide(quiet, trends, adjustment_profile=profile)
    print_decision(
        f"BEFORE - a routine finding at severity {quiet['severity']} "
        f"(at or below what the human accepted)",
        before,
    )

    worse = {
        "shipment_id": SHIPMENT, "risk_domain": DOMAIN,
        "severity": baseline + 20, "confidence": 70, "is_material": 1, "source": "agent",
    }
    after = decide(worse, trends, adjustment_profile=profile)
    print_decision(
        f"AFTER  - the situation worsens to severity {worse['severity']} "
        f"(above the accepted level = NEW EVIDENCE)",
        after,
    )

    print(f"  NET EFFECT: {before['reason_code']} -> {after['reason_code']}  "
          f"({before['action']} -> {after['action']})\n")

    # (c) the chain of a feedback-adjusted finding
    run_id = memory.start_run(notes="Feedback demo: adjusted finding")
    finding_id = memory.record_finding(
        run_id, SHIPMENT, DOMAIN, quiet["severity"], quiet["confidence"],
        "Routine Hamburg chatter, nothing new on the rerouted lane.",
        status=before["status"],
        escalation_reason=before["reason_code"],
        escalation_rationale=before["rationale"],
        escalation_priority=before["priority"],
        schedule_variance_days=0,
    )
    recorder = ReasoningRecorder(finding_id)
    recorder.step(TRIAGE, (
        f"Shipment {SHIPMENT} included in this monitoring pass. Schedule is on plan. "
        f"{trends['finding_count']} prior finding(s) across {trends['run_count']} check(s)."
    ))
    recorder.extend(build_chain(quiet, before, trends, adjustment_profile=profile))
    recorder.flush(connection_string=db_path)
    memory.finish_run(run_id, shipments_checked=1, items_promoted=0)

    print("=" * 100)
    print("(c) REASONING CHAIN OF A FEEDBACK-ADJUSTED FINDING")
    print("=" * 100)

    panel = memory.get_escalation_with_reasoning(finding_id)
    print(f"  Shipment {panel['shipment_id']} | {panel['risk_domain']} | "
          f"severity {panel['severity']} | confidence {panel['confidence']}")
    print(f"  Status: {panel['status'].upper()} ({panel['decision']['reason_code']})\n")

    for step in panel["reasoning"]:
        meta = []
        if step["tool_used"]:
            meta.append(step["tool_used"])
        if step["confidence_at_step"] is not None:
            meta.append(f"confidence {step['confidence_at_step']}")
        suffix = f"  ({' / '.join(meta)})" if meta else ""
        marker = "  <-- the feedback loop" if step["stage"] == "feedback" else ""

        print(f"  {step['step_index']}. [{step['stage'].upper()}][{step['origin']}]{suffix}{marker}")
        for line in _wrap(step["content"]):
            print(f"       {line}")
        print()

    print("=" * 100)
    print(f"Database: {db_path}")


if __name__ == "__main__":
    main()
