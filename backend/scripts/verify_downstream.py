"""DOWNSTREAM-PATH VERIFICATION (NOT a live model call).

There is no usable API key in this environment, so the LLM response is
represented here by a hand-authored finding_json payload — exactly the shape a
real risk agent emits per the phase-5 contract. This drives the REAL production
method ChatbotManager._record_pass_findings(), which runs after the model
responds: extract_findings -> EscalationPolicy (with trend + feedback) ->
record_finding -> ReasoningRecorder -> CorrelationEngine.analyze_run.

The ONLY simulated part is the agent's text. Everything downstream is the
real code path against the real seeded DB.
"""
import os, sys, sqlite3
from dotenv import load_dotenv; load_dotenv()
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from types import SimpleNamespace
from managers.chatbot_manager import ChatbotManager
from agents.agent_definitions import POLITICAL_RISK_AGENT, TARIFF_RISK_AGENT, LOGISTICS_RISK_AGENT
from config.settings import get_database_connection_string

# Representative agent responses (what the model WOULD emit), one per risk agent.
LOGISTICS = """LOGISTICS_RISK_AGENT > I checked history and trends for each shipment.
123456 is RECURRING and accelerating; 123457's Hamburg exposure returned after the
Bremerhaven reroute was cancelled; 123458 is on a different port and clear.

```finding_json
{"findings": [
  {"shipment_id": "123456", "severity": 78, "confidence": 82, "is_material": true,
   "verdict": "Hamburg berth backlog persists; already-slipped dispatch now behind the queue.",
   "why_material": "The 28-day cumulative slip leaves no float against the P6 date.",
   "evidence": [{"tool": "search_web", "source": "Reuters - Hamburg dockworkers extend action",
                 "snippet": "ver.di confirmed the Port of Hamburg strike continues into a third week."}]},
  {"shipment_id": "123457", "severity": 66, "confidence": 74, "is_material": true,
   "verdict": "Bremerhaven booking cancelled by carrier; reverted to Hamburg for the 2026-07-29 sailing.",
   "why_material": "Hamburg queue exposure is back and the reroute that cleared it is gone.",
   "evidence": [{"tool": "search_web", "source": "Lloyd's List - Carrier cancels Bremerhaven calls",
                 "snippet": "The carrier withdrew Bremerhaven port calls, rerouting boxes via Hamburg."}]},
  {"shipment_id": "123458", "severity": 22, "confidence": 80, "is_material": false,
   "verdict": "Wilhelmshaven lane unaffected by the Hamburg action; dispatched on schedule.",
   "why_material": "Different port, no shared exposure."}
]}
```"""

TARIFF = """TARIFF_RISK_AGENT > Reviewed feedback context and trends.

```finding_json
{"findings": [
  {"shipment_id": "123458", "severity": 55, "confidence": 62, "is_material": false,
   "verdict": "EU switchgear reclassification would raise the duty band 2.7% -> 4.1%.",
   "why_material": "Cost exposure only; does not move the delivery date.",
   "evidence": [{"tool": "search_web", "source": "EU Official Journal - draft reclassification notice",
                 "snippet": "Draft measure reclassifies LV switchgear assemblies into a higher duty band."}]}
]}
```"""

POLITICAL = """POLITICAL_RISK_AGENT > German industrial-action risk is contained to Hamburg logistics,
not a political-instability event. Nothing material on the political axis this pass.

```finding_json
{"findings": [
  {"shipment_id": "123456", "severity": 20, "confidence": 55, "is_material": false,
   "verdict": "No new political measures affecting the German export lanes or Penang discharge."}
]}
```"""

def resp(name, content):
    return SimpleNamespace(name=name, content=content)

def show_delta(db, before):
    c = sqlite3.connect(db); c.row_factory = sqlite3.Row
    run_id = c.execute("SELECT MAX(id) FROM monitor_run").fetchone()[0]
    print("\n================ NEW monitor_run ================")
    r = dict(c.execute("SELECT * FROM monitor_run WHERE id=?", (run_id,)).fetchone())
    print(r)
    print("\n================ NEW finding_history ================")
    rows = c.execute("""SELECT id, shipment_id, risk_domain, severity, confidence, is_material,
        status, escalation_reason, escalation_priority, schedule_variance_days
        FROM finding_history WHERE monitor_run_id=? ORDER BY escalation_priority DESC""", (run_id,)).fetchall()
    for x in rows: print(dict(x))
    print(f"\n  ({len(rows)} findings this run)")
    print("\n================ reasoning_trace (origins) for those findings ================")
    for x in rows:
        steps = c.execute("SELECT step_index, stage, origin FROM reasoning_trace WHERE finding_id=? ORDER BY step_index",(x["id"],)).fetchall()
        chain = ", ".join(f"{s['stage']}[{s['origin']}]" for s in steps)
        print(f"  finding {x['id']} ({x['shipment_id']}/{x['risk_domain']}): {chain}")
    print("\n================ correlation_group for this run ================")
    for g in c.execute("SELECT id, cause_type, cause_label, shipment_count, max_severity FROM correlation_group WHERE monitor_run_id=?", (run_id,)).fetchall():
        print(dict(g))
        for m in c.execute("""SELECT fh.shipment_id, fh.risk_domain, fh.severity FROM correlation_member cm
            JOIN finding_history fh ON fh.id=cm.finding_id WHERE cm.correlation_group_id=?""",(g["id"],)).fetchall():
            print("    member:", dict(m))
    c.close()

if __name__ == "__main__":
    db = get_database_connection_string()
    cm = ChatbotManager(db)
    shipment_ids, variances = cm._pass_schedule_state()
    print("shipments this pass:", shipment_ids, "| variances:", variances)
    run_id = cm._start_monitor_run(notes="Downstream verification (agent text simulated; real code path)")
    latest = {
        LOGISTICS_RISK_AGENT: resp(LOGISTICS_RISK_AGENT, LOGISTICS),
        TARIFF_RISK_AGENT: resp(TARIFF_RISK_AGENT, TARIFF),
        POLITICAL_RISK_AGENT: resp(POLITICAL_RISK_AGENT, POLITICAL),
    }
    recorded = cm._record_pass_findings(run_id, latest, shipment_ids, variances)
    promoted = sum(1 for f in recorded if f.get("status") == "escalated")
    cm._finish_monitor_run(run_id, shipments_checked=len(shipment_ids), items_promoted=promoted,
                           status="complete", notes="Downstream verification complete")
    agent = sum(1 for f in recorded if f.get("source") == "agent")
    heur = sum(1 for f in recorded if f.get("source") == "heuristic")
    print(f"\nRECORDED {len(recorded)} findings | source=agent: {agent}  source=heuristic: {heur}  escalated: {promoted}")
    show_delta(db, run_id)
