"""Tests for the Phase 2 memory wiring.

Covers the read-before-judge / write-after-judge path end to end against a
temp database: open a run, record findings, read them back, check the summary
text reflects the history, close the run. No LLM calls anywhere.

    pytest tests/test_memory_service.py -v
"""


import pytest

from repositories import FeedbackRepo
from services.memory_service import MemoryService

SHIPMENT = "123456"
OTHER_SHIPMENT = "123457"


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


# -- a whole pass -----------------------------------------------------------


