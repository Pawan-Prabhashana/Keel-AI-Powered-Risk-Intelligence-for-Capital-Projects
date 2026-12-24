"""Tests for the Phase 2 memory wiring.

Covers the read-before-judge / write-after-judge path end to end against a
temp database: open a run, record findings, read them back, check the summary
text reflects the history, close the run. No LLM calls anywhere.

    pytest tests/test_memory_service.py -v
"""

import os
import sqlite3

import pytest

from repositories import FeedbackRepo
from services.finding_extractor import extract_findings
from services.memory_service import AGENT_RISK_DOMAINS, MemoryService

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(BACKEND_DIR, "sql", "schema_sqlite.sql")

SHIPMENT = "123456"
OTHER_SHIPMENT = "123457"


@pytest.fixture
def db_path(tmp_path):
    """A temp database with the full schema applied."""
    path = str(tmp_path / "keel_memory_test.db")
    conn = sqlite3.connect(path)
    with open(SCHEMA, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def memory(db_path):
    """A MemoryService pointed at the temp database."""
    return MemoryService(db_path)


# -- run lifecycle ----------------------------------------------------------


def test_start_and_finish_run(memory):
    run_id = memory.start_run(notes="test pass")
    assert isinstance(run_id, int) and run_id > 0

    run = memory.get_run(run_id)
    assert run["status"] == "running"
    assert run["finished_at"] is None
    assert run["notes"] == "test pass"

    finished = memory.finish_run(run_id, shipments_checked=3, items_promoted=1)
    assert finished["status"] == "complete"
    assert finished["shipments_checked"] == 3
    assert finished["items_promoted"] == 1
    assert finished["finished_at"] is not None


def test_finish_run_can_mark_a_failed_pass(memory):
    run_id = memory.start_run()
    finished = memory.finish_run(run_id, shipments_checked=2, status="failed", notes="boom")
    assert finished["status"] == "failed"
    assert finished["notes"] == "boom"


# -- record and read back ---------------------------------------------------


def test_record_finding_and_read_it_back(memory):
    run_id = memory.start_run()

    finding_id = memory.record_finding(
        run_id=run_id,
        shipment_id=SHIPMENT,
        risk_domain="logistics",
        severity=72,
        confidence=81,
        verdict_text="Port strike exceeds remaining float.",
        is_material=1,
        status="escalated",
    )
    assert isinstance(finding_id, int)

    history = memory.get_shipment_history(SHIPMENT)
    assert len(history) == 1

    finding = history[0]
    assert finding["finding_id"] == finding_id
    assert finding["monitor_run_id"] == run_id
    assert finding["risk_domain"] == "logistics"
    assert finding["severity"] == 72
    assert finding["confidence"] == 81
    assert finding["is_material"] == 1
    assert finding["status"] == "escalated"
    assert finding["human_decision"] is None

    assert memory.count_findings_for_run(run_id) == 1
    assert memory.has_history(SHIPMENT) is True
    assert memory.has_history("999999") is False


def test_history_is_newest_first_and_scoped_to_the_shipment(memory):
    run_id = memory.start_run()
    for severity in (30, 55, 81):
        memory.record_finding(run_id, SHIPMENT, "schedule", severity, 70, f"sev {severity}")
    memory.record_finding(run_id, OTHER_SHIPMENT, "tariff", 40, 60, "other shipment")

    history = memory.get_shipment_history(SHIPMENT)
    assert [f["severity"] for f in history] == [81, 55, 30]
    assert {f["shipment_id"] for f in history} == {SHIPMENT}

    assert len(memory.get_shipment_history(SHIPMENT, limit=2)) == 2
    assert len(memory.get_shipment_history(OTHER_SHIPMENT)) == 1


def test_record_findings_batch(memory):
    run_id = memory.start_run()
    ids = memory.record_findings(run_id, [
        {"shipment_id": SHIPMENT, "risk_domain": "political", "severity": 40,
         "confidence": 55, "verdict_text": "Election noise."},
        {"shipment_id": OTHER_SHIPMENT, "risk_domain": "logistics", "severity": 65,
         "confidence": 70, "verdict_text": "Berth backlog.", "is_material": 1,
         "status": "escalated"},
    ])
    assert len(ids) == 2
    assert memory.count_findings_for_run(run_id) == 2


def test_history_carries_the_human_decision(memory, db_path):
    run_id = memory.start_run()
    finding_id = memory.record_finding(
        run_id, SHIPMENT, "logistics", 68, 75, "Strike.", is_material=1, status="escalated"
    )
    FeedbackRepo(db_path).create(
        finding_id=finding_id,
        decision="overridden",
        reviewer_note="Rerouted via Bremerhaven.",
        corrected_is_material=0,
    )

    finding = memory.get_shipment_history(SHIPMENT)[0]
    assert finding["human_decision"] == "overridden"
    assert finding["human_corrected_is_material"] == 0
    assert "Bremerhaven" in finding["human_note"]


# -- summary text -----------------------------------------------------------


def test_summary_when_there_is_no_history(memory):
    summary = memory.summarize_history("999999")
    assert "no prior findings" in summary
    assert "999999" in summary


def test_summary_reflects_the_history(memory, db_path):
    """The summary is built from TrendAnalyzer, so it carries the trajectory."""
    for severity in (55, 66):
        run_id = memory.start_run()
        memory.record_finding(run_id, SHIPMENT, "logistics", severity, 70,
                              "Port congestion.", schedule_variance_days=0)
        memory.finish_run(run_id, shipments_checked=1)

    run_id = memory.start_run()
    slip_id = memory.record_finding(
        run_id, SHIPMENT, "logistics", 81, 87,
        "Dispatch moved again.", is_material=1, status="escalated",
        schedule_variance_days=14,
    )
    overridden_id = memory.record_finding(
        run_id, SHIPMENT, "political", 40, 58, "Budget-debate commentary.",
        schedule_variance_days=14,
    )
    memory.finish_run(run_id, shipments_checked=1)

    FeedbackRepo(db_path).create(
        finding_id=overridden_id, decision="overridden",
        reviewer_note="Not material.", corrected_is_material=0,
    )

    summary = memory.summarize_history(SHIPMENT)
    print(summary)

    assert SHIPMENT in summary
    assert "4 finding(s) across 3 check(s)" in summary
    # The severity path and its direction, not just the latest value.
    assert "55 -> 66 -> 81" in summary
    assert "RECURRING logistics: severity rising" in summary
    assert "NEW political" in summary
    # The slip is computed from stored variance, not from verdict text.
    assert "Slipped once (14d on" in summary
    assert "14d cumulative" in summary
    # The human override is surfaced as an instruction.
    assert "overrode a prior political finding as NOT material" in summary
    # Findings the agent should see are the ones we wrote.
    assert memory.get_shipment_history(SHIPMENT)[0]["finding_id"] == overridden_id
    assert slip_id in [f["finding_id"] for f in memory.get_shipment_history(SHIPMENT)]


def test_summary_truncates_long_verdicts(memory):
    run_id = memory.start_run()
    memory.record_finding(run_id, SHIPMENT, "logistics", 50, 60, "x" * 900)

    finding = memory.get_shipment_history(SHIPMENT)[0]
    assert len(finding["verdict_text"]) < 900
    assert finding["verdict_text"].endswith("...")


# -- agent output -> finding rows -------------------------------------------


def test_extract_findings_reads_the_agent_block():
    content = """LOGISTICS_RISK_AGENT > The Hamburg strike is RECURRING for 123456.

```finding_json
{"findings": [
  {"shipment_id": "123456", "severity": 72, "confidence": 81,
   "is_material": true, "verdict": "Strike exceeds float."},
  {"shipment_id": "123457", "severity": 25, "confidence": 88,
   "is_material": false, "verdict": "Rerouted, no exposure."}
]}
```"""

    findings = extract_findings("LOGISTICS_RISK_AGENT", content, ["123456", "123457"])
    assert len(findings) == 2
    assert all(f["risk_domain"] == "logistics" for f in findings)
    assert all(f["source"] == "agent" for f in findings)

    # Status now comes from the escalation policy, not a severity threshold.
    material = findings[0]
    assert material["shipment_id"] == "123456"
    assert material["severity"] == 72
    assert material["is_material"] == 1
    assert material["status"] == "escalated"
    assert material["escalation_reason"] == "NEW_MATERIAL_RISK"
    assert material["escalation_priority"] >= 50

    # Low severity, high confidence, immaterial: the system closes it.
    assert findings[1]["is_material"] == 0
    assert findings[1]["status"] == "auto_resolved"
    assert findings[1]["escalation_reason"] == "CONFIDENT_LOW_RISK"


def test_extract_findings_falls_back_when_the_block_is_missing():
    content = "POLITICAL_RISK_AGENT > Sanctions create a High Risk exposure for the shipment."
    findings = extract_findings("POLITICAL_RISK_AGENT", content, [SHIPMENT, OTHER_SHIPMENT])

    assert len(findings) == 2
    assert all(f["source"] == "heuristic" for f in findings)
    assert all(f["risk_domain"] == "political" for f in findings)
    assert findings[0]["severity"] == 70
    # The agent-name prefix is stripped out of the stored verdict.
    assert not findings[0]["verdict_text"].startswith("POLITICAL_RISK_AGENT")


def test_extract_findings_ignores_unknown_shipments_and_bad_scores():
    content = """```finding_json
{"findings": [
  {"shipment_id": "999999", "severity": 90, "confidence": 90, "is_material": true},
  {"shipment_id": "123456", "severity": 500, "confidence": "bad", "verdict": "ok"}
]}
```"""
    findings = extract_findings("TARIFF_RISK_AGENT", content, [SHIPMENT])

    assert len(findings) == 1
    assert findings[0]["shipment_id"] == SHIPMENT
    assert findings[0]["severity"] == 100
    assert findings[0]["confidence"] == 50


def test_agent_risk_domain_map_covers_the_risk_agents():
    assert AGENT_RISK_DOMAINS["POLITICAL_RISK_AGENT"] == "political"
    assert AGENT_RISK_DOMAINS["TARIFF_RISK_AGENT"] == "tariff"
    assert AGENT_RISK_DOMAINS["LOGISTICS_RISK_AGENT"] == "logistics"


# -- a whole pass -----------------------------------------------------------


def test_full_pass_writes_a_run_with_its_findings(memory):
    """One pass: open run -> read history -> record judgments -> close run."""
    shipments = [SHIPMENT, OTHER_SHIPMENT]

    # A prior pass, so the second one has something to read.
    first_run = memory.start_run(notes="first pass")
    for shipment_id in shipments:
        memory.record_finding(first_run, shipment_id, "logistics", 45, 60, "Berth backlog.")
    memory.finish_run(first_run, shipments_checked=len(shipments), items_promoted=0)

    # The pass under test.
    run_id = memory.start_run(notes="second pass")
    recorded = []
    for shipment_id in shipments:
        summary = memory.summarize_history(shipment_id)
        assert "1 finding(s) across 1 check(s)" in summary  # read-before-judge

        content = f"""LOGISTICS_RISK_AGENT > RECURRING for {shipment_id}.
```finding_json
{{"findings": [{{"shipment_id": "{shipment_id}", "severity": 72, "confidence": 80,
  "is_material": true, "verdict": "Still exposed."}}]}}
```"""
        findings = extract_findings("LOGISTICS_RISK_AGENT", content, shipments)
        recorded.extend(memory.record_findings(run_id, findings))

    promoted = sum(1 for f in recorded if f)
    memory.finish_run(run_id, shipments_checked=len(shipments), items_promoted=promoted)

    run = memory.get_run(run_id)
    assert run["status"] == "complete"
    assert run["shipments_checked"] == 2
    assert memory.count_findings_for_run(run_id) == 2
    assert memory.count_findings_for_run(first_run) == 2

    for shipment_id in shipments:
        history = memory.get_shipment_history(shipment_id)
        assert len(history) == 2
        assert history[0]["monitor_run_id"] == run_id
        assert history[1]["monitor_run_id"] == first_run
        assert "2 finding(s) across 2 check(s)" in memory.summarize_history(shipment_id)
