"""Render the reasoning chain behind a finding, the way a UI panel would.

Rebuilds traces for the seeded findings, then prints two chains:

  1. the top escalation in the queue - an agent finding with real evidence
  2. a heuristic finding with no agent evidence at all, to show the chain is
     still coherent and honestly labelled

    python scripts/show_reasoning.py          # against a temp copy of keel.db
    python scripts/show_reasoning.py --live   # against keel.db itself
"""

import os
import shutil
import sys
import tempfile

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from repositories import FindingsRepo, ReasoningRepo  # noqa: E402
from services.escalation_policy import decide  # noqa: E402
from services.finding_extractor import extract_findings  # noqa: E402
from services.memory_service import MemoryService  # noqa: E402
from services.reasoning_recorder import (  # noqa: E402
    TRIAGE,
    ReasoningRecorder,
    build_chain,
)
from services.trend_analyzer import TrendAnalyzer  # noqa: E402

DEFAULT_DB = os.getenv("DB_PATH", os.path.join(BACKEND_DIR, "keel.db"))

# Seeded trace stages that represent something the agent actually reported.
_AGENT_EVIDENCE_STAGES = ("evidence_found", "tool_selected", "history_compared")


def seeded_evidence(reasoning_repo, finding_id):
    """Turns the seeded trace rows into the agent `evidence` array shape.

    The demo history already holds what each agent found, with the tool it
    used - exactly what a cooperating agent now sends in finding_json.
    """
    evidence = []
    for row in reasoning_repo.list_for_finding(finding_id):
        if row["stage"] not in _AGENT_EVIDENCE_STAGES:
            continue
        if not row["content"]:
            continue
        evidence.append({
            "tool": row["tool_used"],
            "source": None,
            "snippet": row["content"],
        })
    return evidence


def rebuild_traces(db_path):
    """Re-decides every finding and rewrites its reasoning chain."""
    findings_repo = FindingsRepo(db_path)
    reasoning_repo = ReasoningRepo(db_path)
    analyzer = TrendAnalyzer(db_path)

    rebuilt = 0
    for shipment_id in findings_repo.distinct_shipments():
        trends = analyzer.analyze(shipment_id)

        for row in reversed(findings_repo.list_for_shipment(shipment_id, limit=200)):
            finding = {
                "shipment_id": row["shipment_id"],
                "risk_domain": row["risk_domain"],
                "severity": row["severity"],
                "confidence": row["confidence"],
                "is_material": row["is_material"],
                "verdict_text": row["verdict_text"],
                "source": "agent",
            }
            decision = decide(finding, trends)
            findings_repo.apply_decision(
                row["id"],
                status=decision["status"],
                escalation_reason=decision["reason_code"],
                escalation_rationale=decision["rationale"],
                escalation_priority=decision["priority"],
            )

            evidence = seeded_evidence(reasoning_repo, row["id"])
            reasoning_repo.delete_for_finding(row["id"])

            variance = row.get("schedule_variance_days")
            recorder = ReasoningRecorder(row["id"])
            recorder.step(TRIAGE, (
                f"Shipment {row['shipment_id']} included in this monitoring pass. "
                + (f"Schedule shows {variance} day(s) behind plan. " if (variance or 0) > 0
                   else "Schedule is on plan. ")
                + f"{trends['finding_count']} prior finding(s) across "
                  f"{trends['run_count']} check(s) on record."
            ))
            recorder.extend(build_chain(finding, decision, trends, evidence=evidence))
            recorder.flush(connection_string=db_path)
            rebuilt += 1

    return rebuilt


def record_heuristic_finding(memory, db_path):
    """Runs an unstructured agent response through the real extractor path."""
    run_id = memory.start_run(notes="Reasoning demo: heuristic path")
    trends = {"123458": TrendAnalyzer(db_path).analyze("123458")}

    content = (
        "POLITICAL_RISK_AGENT > Sanctions discussions around German industrial exports "
        "represent a High Risk exposure for the switchgear shipments this quarter."
    )
    findings = extract_findings("POLITICAL_RISK_AGENT", content, ["123458"], trends)

    finding = findings[0]
    finding_id = memory.record_finding(
        run_id=run_id,
        shipment_id=finding["shipment_id"],
        risk_domain=finding["risk_domain"],
        severity=finding["severity"],
        confidence=finding["confidence"],
        verdict_text=finding["verdict_text"],
        is_material=finding["is_material"],
        status=finding["status"],
        escalation_reason=finding["escalation_reason"],
        escalation_rationale=finding["escalation_rationale"],
        escalation_priority=finding["escalation_priority"],
    )

    recorder = ReasoningRecorder(finding_id)
    recorder.step(TRIAGE, (
        "Shipment 123458 included in this monitoring pass. Schedule is on plan. "
        f"{trends['123458']['finding_count']} prior finding(s) on record."
    ))
    recorder.extend(finding["reasoning_steps"])
    recorder.flush(connection_string=db_path)

    memory.finish_run(run_id, shipments_checked=1,
                      items_promoted=1 if finding["status"] == "escalated" else 0)
    return finding_id


def render_panel(memory, finding_id, title):
    """Prints one finding's decision and full chain, UI-panel style."""
    panel = memory.get_escalation_with_reasoning(finding_id)

    print("=" * 100)
    print(title)
    print("=" * 100)
    if not panel:
        print("  Finding not found.\n")
        return

    print(f"  Shipment {panel['shipment_id']}  |  {panel['risk_domain']}  |  "
          f"severity {panel['severity']}  |  confidence {panel['confidence']}  |  "
          f"{'material' if panel['is_material'] else 'not material'}")
    print(f"  Status: {panel['status'].upper()}  "
          f"({panel['decision']['reason_code']}, priority {panel['decision']['priority']})")
    print(f"  {panel['decision']['rationale']}")
    if panel["human_review"]:
        print(f"  Human review: {panel['human_review']['decision']} - "
              f"{panel['human_review']['reviewer_note']}")
    print(f"  Finding #{panel['finding_id']}, run {panel['monitor_run_id']}, "
          f"{panel['created_at'][:10]}")

    print(f"\n  REASONING CHAIN ({len(panel['reasoning'])} steps)")
    print("  " + "-" * 96)
    for step in panel["reasoning"]:
        meta = []
        if step["tool_used"]:
            meta.append(step["tool_used"])
        if step["confidence_at_step"] is not None:
            meta.append(f"confidence {step['confidence_at_step']}")
        suffix = f"  ({' / '.join(meta)})" if meta else ""

        print(f"  {step['step_index']}. [{step['stage'].upper()}][{step['origin']}]{suffix}")
        for line in _wrap(step["content"], 92):
            print(f"       {line}")
        print()


def _wrap(text, width):
    """Minimal word wrap so long steps stay readable in a terminal."""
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


def main():
    live = "--live" in sys.argv

    if live:
        db_path = DEFAULT_DB
        print(f"Running against the live database: {db_path}\n")
    else:
        db_path = os.path.join(tempfile.mkdtemp(prefix="keel_reasoning_"), "keel.db")
        shutil.copyfile(DEFAULT_DB, db_path)
        print(f"Running against a temp copy of {DEFAULT_DB}")
        print(f"  copy: {db_path}\n")

    memory = MemoryService(db_path)

    rebuilt = rebuild_traces(db_path)
    print(f"Rebuilt reasoning chains for {rebuilt} seeded finding(s).\n")

    queue = memory.get_open_escalations(latest_run_only=False, limit=5)
    if queue:
        top = queue[0]
        render_panel(
            memory, top["finding_id"],
            f"1. TOP ESCALATION IN THE QUEUE  (priority {top['priority']}, "
            f"{top['reason_code']})",
        )
    else:
        print("No escalations in the queue.\n")

    heuristic_id = record_heuristic_finding(memory, db_path)
    render_panel(
        memory, heuristic_id,
        "2. HEURISTIC FINDING - NO AGENT EVIDENCE AT ALL",
    )

    print("=" * 100)
    print(f"Database: {db_path}")


if __name__ == "__main__":
    main()
