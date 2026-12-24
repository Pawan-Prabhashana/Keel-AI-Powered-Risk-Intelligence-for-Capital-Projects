"""Dry run of one memory-wired agent pass - no LLM calls.

Walks the exact sequence ChatbotManager now performs around a risk query:

    start_run() -> for each shipment: read history -> judge -> record_finding()
    -> finish_run()

The only thing faked is the agents themselves: canned response text is pushed
through the same `extract_findings` parser the manager uses, so the memory
path (and the finding_json contract) is exercised for real.

    python scripts/dry_run_memory_pass.py            # against a temp copy of keel.db
    python scripts/dry_run_memory_pass.py --live     # against keel.db itself
"""

import os
import shutil
import sys
import tempfile

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

from services.finding_extractor import extract_findings  # noqa: E402
from services.memory_service import MemoryService  # noqa: E402
from utils import db as _db  # noqa: E402

DEFAULT_DB = os.getenv("DB_PATH", os.path.join(BACKEND_DIR, "keel.db"))

# Stand-ins for what the risk agents would return this pass. Each one ends
# with the finding_json block the agent instructions now ask for.
CANNED_RESPONSES = {
    "LOGISTICS_RISK_AGENT": """LOGISTICS_RISK_AGENT > Hamburg backlog is clearing but
queue positions remain behind the revised dispatch dates. RECURRING for 123456 and
123457 (already on record); NEW for 123458, which loads at Wilhelmshaven.

```finding_json
{"findings": [
  {"shipment_id": "123456", "severity": 64, "confidence": 78, "is_material": true,
   "verdict": "Still behind the Hamburg queue after the strike settlement; recurring exposure."},
  {"shipment_id": "123457", "severity": 22, "confidence": 85, "is_material": false,
   "verdict": "Bremerhaven reroute holding; no Hamburg exposure this pass."},
  {"shipment_id": "123458", "severity": 30, "confidence": 70, "is_material": false,
   "verdict": "Wilhelmshaven lane clear; dispatched on schedule."}
]}
```""",
    "TARIFF_RISK_AGENT": """TARIFF_RISK_AGENT > EU switchgear reclassification consultation
is still open. RECURRING for 123458, NEW for the other two.

```finding_json
{"findings": [
  {"shipment_id": "123458", "severity": 57, "confidence": 64, "is_material": false,
   "verdict": "Draft duty band change 2.7% -> 4.1%; commercial impact, not a date threat."},
  {"shipment_id": "123456", "severity": 35, "confidence": 60, "is_material": false,
   "verdict": "Same consultation, lower exposure on this line item."}
]}
```""",
    "POLITICAL_RISK_AGENT": """POLITICAL_RISK_AGENT > No new political measures affecting
the German export lanes or the Malaysian/Singaporean discharge ports this week. A prior
Penang levy item was dismissed by a reviewer, so it is not re-raised.""",
}


def resolve_shipment_ids(connection_string):
    """Returns the shipment codes for this pass.

    Mirrors ChatbotManager._pass_shipment_ids, but reads dim_equipment
    directly so the dry run does not need the Semantic Kernel plugins.
    """
    conn = _db.connect(connection_string)
    try:
        rows = conn.execute(
            "SELECT DISTINCT equipment_code FROM dim_equipment ORDER BY equipment_code"
        ).fetchall()
        return [str(r[0]) for r in rows]
    finally:
        conn.close()


def main():
    live = "--live" in sys.argv

    if live:
        db_path = DEFAULT_DB
        print(f"Running against the live database: {db_path}")
    else:
        db_path = os.path.join(tempfile.mkdtemp(prefix="keel_dryrun_"), "keel.db")
        shutil.copyfile(DEFAULT_DB, db_path)
        print(f"Running against a temp copy of {DEFAULT_DB}")
        print(f"  copy: {db_path}")

    memory = MemoryService(db_path)
    shipment_ids = resolve_shipment_ids(db_path)

    print("\n" + "=" * 78)
    print("1. START RUN")
    print("=" * 78)
    run_id = memory.start_run(notes="Dry run: memory-wired pass")
    run = memory.get_run(run_id)
    print(f"    monitor_run id={run['id']} status={run['status']} started_at={run['started_at']}")
    print(f"    shipments in this pass: {', '.join(shipment_ids)}")

    print("\n" + "=" * 78)
    print("2. READ BEFORE JUDGING  (what each agent sees via get_history_summary)")
    print("=" * 78)
    for shipment_id in shipment_ids:
        print(f"\n  [{shipment_id}]")
        print(f"    {memory.summarize_history(shipment_id)}")

    print("\n" + "=" * 78)
    print("3. JUDGE + RECORD  (canned agent output -> extract_findings -> record_finding)")
    print("=" * 78)
    # The escalation policy weighs each finding against the shipment's
    # history, exactly as ChatbotManager does before recording a pass.
    trends_by_shipment = {s: memory.get_shipment_trends(s) for s in shipment_ids}

    recorded = []
    for agent_name, content in CANNED_RESPONSES.items():
        findings = extract_findings(agent_name, content, shipment_ids, trends_by_shipment)
        source = findings[0]["source"] if findings else "none"
        print(f"\n  {agent_name}: {len(findings)} finding(s), parsed from {source}")
        for finding in findings:
            finding["finding_id"] = memory.record_finding(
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
            print(f"      {finding['action']}: {finding['escalation_reason']} "
                  f"(priority {finding['escalation_priority']})")
            recorded.append(finding)

    print("\n" + "=" * 78)
    print("4. HISTORY AFTER THIS PASS")
    print("=" * 78)
    for shipment_id in shipment_ids:
        print(f"\n  [{shipment_id}]")
        print(f"    {memory.summarize_history(shipment_id)}")
        for finding in memory.get_shipment_history(shipment_id, limit=3):
            print(
                f"      #{finding['finding_id']:<3} {finding['created_at'][:10]}  "
                f"{finding['risk_domain']:<9} sev={finding['severity']:>3} "
                f"conf={finding['confidence']:>3} mat={finding['is_material']} "
                f"{finding['status']}"
            )

    print("\n" + "=" * 78)
    print("5. FINISH RUN")
    print("=" * 78)
    promoted = sum(1 for f in recorded if f["status"] == "escalated")
    memory.finish_run(
        run_id,
        shipments_checked=len(shipment_ids),
        items_promoted=promoted,
        status="complete",
        notes=f"Dry run: {len(recorded)} finding(s) recorded",
    )

    run = memory.get_run(run_id)
    print(f"    monitor_run id={run['id']} status={run['status']}")
    print(f"    started_at={run['started_at']}  finished_at={run['finished_at']}")
    print(f"    shipments_checked={run['shipments_checked']}  items_promoted={run['items_promoted']}")
    print(f"    notes={run['notes']}")

    print("\n" + "=" * 78)
    print("SUMMARY")
    print("=" * 78)
    print(f"  findings recorded this run : {memory.count_findings_for_run(run_id)}")
    for shipment_id in shipment_ids:
        history = memory.get_shipment_history(shipment_id, limit=100)
        print(f"  {shipment_id}: {len(history)} finding(s) total on record")
    print(f"\n  Database: {db_path}")


if __name__ == "__main__":
    main()
