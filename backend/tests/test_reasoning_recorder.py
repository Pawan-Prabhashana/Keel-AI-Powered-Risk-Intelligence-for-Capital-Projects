"""Tests for Phase 5 reasoning traces.

The guarantees these pin down:

  * Every finding gets a non-empty, ordered chain that ends in DECISION -
    including a heuristic finding with no agent evidence at all.
  * The DECISION step reflects what the escalation policy actually returned.
  * Re-running a pass rewrites a trace instead of duplicating it.
  * Agent-reported steps and system-derived steps are never confused.

    pytest tests/test_reasoning_recorder.py -v
"""

import os
import sqlite3

import pytest

from services.escalation_policy import decide
from services.finding_extractor import extract_findings
from services.memory_service import MemoryService
from services.reasoning_recorder import (
    DECISION,
    EVIDENCE,
    MATERIALITY,
    ORIGIN_AGENT,
    ORIGIN_SYSTEM,
    STAGES,
    TOOL_SELECTED,
    TREND_READ,
    TRIAGE,
    ReasoningRecorder,
    build_chain,
)

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(BACKEND_DIR, "sql", "schema_sqlite.sql")

SHIPMENT = "123456"


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "keel_reasoning_test.db")
    conn = sqlite3.connect(path)
    with open(SCHEMA, "r", encoding="utf-8") as f:
        conn.executescript(f.read())
    conn.commit()
    conn.close()
    return path


@pytest.fixture
def memory(db_path):
    return MemoryService(db_path)


@pytest.fixture
def finding_id(memory):
    """A finding to hang traces off."""
    run_id = memory.start_run()
    return memory.record_finding(
        run_id, SHIPMENT, "logistics", 72, 81, "Port strike exceeds float.",
        is_material=1, status="escalated",
    )


def agent_finding(**overrides):
    base = {
        "shipment_id": SHIPMENT,
        "risk_domain": "logistics",
        "severity": 72,
        "confidence": 81,
        "is_material": 1,
        "verdict_text": "Port strike exceeds remaining float.",
        "source": "agent",
    }
    base.update(overrides)
    return base


def seeded_trends():
    return {
        "shipment_id": SHIPMENT,
        "finding_count": 4,
        "run_count": 4,
        "domains": {
            "logistics": {
                "severities": [18, 45, 72],
                "direction": "rising",
                "peak_severity": 72,
                "checks": 3,
                "recurrence": "recurring",
            }
        },
        "accelerating_domains": ["logistics"],
        "slip_events": [
            {"date": "2026-07-06 06:04:00", "incremental_slip_days": 14,
             "cumulative_slip_days": 14},
            {"date": "2026-07-20 06:04:00", "incremental_slip_days": 14,
             "cumulative_slip_days": 28},
        ],
        "cumulative_slip_days": 28,
        "latest_variance_days": 28,
        "human_reviews": [],
        "flags": {"repeated_slip": True, "risk_accelerating": True, "chronic": True},
    }


# -- the builder ------------------------------------------------------------


def test_steps_are_written_in_order_with_indexes(memory, finding_id, db_path):
    written = (
        ReasoningRecorder(finding_id)
        .step(TRIAGE, "Promoted: 28 days behind plan.")
        .step(TOOL_SELECTED, "Used search_web.", tool_used="search_web", origin=ORIGIN_AGENT)
        .step(EVIDENCE, "Strike confirmed.", origin=ORIGIN_AGENT, confidence_at_step=78)
        .step(DECISION, "ESCALATE - RECURRING_ACCELERATING.")
        .flush(connection_string=db_path)
    )
    assert written == 4

    steps = memory.get_finding_reasoning(finding_id)
    assert [s["step_index"] for s in steps] == [0, 1, 2, 3]
    assert [s["stage"] for s in steps] == [TRIAGE, TOOL_SELECTED, EVIDENCE, DECISION]
    assert steps[1]["tool_used"] == "search_web"
    assert steps[2]["confidence_at_step"] == 78
    assert steps[-1]["stage"] == DECISION


def test_reflushing_does_not_duplicate(memory, finding_id, db_path):
    def build():
        return (
            ReasoningRecorder(finding_id)
            .step(TRIAGE, "Promoted: 28 days behind plan.")
            .step(EVIDENCE, "Strike confirmed.", origin=ORIGIN_AGENT)
            .step(DECISION, "ESCALATE - RECURRING_ACCELERATING.")
        )

    build().flush(connection_string=db_path)
    build().flush(connection_string=db_path)

    steps = memory.get_finding_reasoning(finding_id)
    assert len(steps) == 3
    assert [s["step_index"] for s in steps] == [0, 1, 2]


def test_reflushing_updates_content_in_place(memory, finding_id, db_path):
    ReasoningRecorder(finding_id).step(TRIAGE, "First version.").flush(
        connection_string=db_path)
    ReasoningRecorder(finding_id).step(TRIAGE, "Second version.").flush(
        connection_string=db_path)

    steps = memory.get_finding_reasoning(finding_id)
    assert len(steps) == 1
    assert steps[0]["content"] == "Second version."


def test_empty_content_steps_are_skipped(finding_id):
    recorder = ReasoningRecorder(finding_id).step(TRIAGE, "").step(EVIDENCE, None)
    assert len(recorder) == 0


def test_unknown_stage_or_origin_is_rejected(finding_id):
    with pytest.raises(ValueError):
        ReasoningRecorder(finding_id).step("guessing", "content")
    with pytest.raises(ValueError):
        ReasoningRecorder(finding_id).step(TRIAGE, "content", origin="mystery")


def test_flush_without_a_finding_id_is_a_no_op(db_path):
    assert ReasoningRecorder().step(TRIAGE, "orphan").flush(connection_string=db_path) == 0


def test_flush_failure_never_raises(finding_id):
    """A broken trace write must not cost the caller its finding."""
    assert ReasoningRecorder(finding_id).step(TRIAGE, "x").flush(
        connection_string="/nonexistent/dir/keel.db") == 0


def test_steps_share_the_finding_transaction(memory, finding_id, db_path):
    """Passing a connection writes the trace through the caller's transaction."""
    conn = sqlite3.connect(db_path)
    conn.execute("PRAGMA foreign_keys = ON;")
    try:
        written = ReasoningRecorder(finding_id).step(TRIAGE, "In transaction.").flush(conn=conn)
        conn.commit()
    finally:
        conn.close()

    assert written == 1
    assert len(memory.get_finding_reasoning(finding_id)) == 1


# -- the assembled chain ----------------------------------------------------


def test_agent_chain_uses_agent_evidence():
    finding = agent_finding()
    decision = decide(finding, seeded_trends())
    chain = build_chain(
        finding, decision, seeded_trends(),
        evidence=[
            {"tool": "search_web", "source": "Reuters - Hamburg strike enters week two",
             "snippet": "ver.di called an open-ended strike from 2026-06-27."},
            {"tool": "search_web", "source": "Carrier advisory",
             "snippet": "Backlog expected to take 9 days to clear."},
        ],
        why_material="A 9-day delay exceeds the 6 days of float remaining.",
    )

    stages = [s["stage"] for s in chain]
    assert stages[0] == TOOL_SELECTED           # tool named once, not per item
    assert stages.count(TOOL_SELECTED) == 1
    assert stages.count(EVIDENCE) == 2
    assert stages[-1] == DECISION
    assert TREND_READ in stages and MATERIALITY in stages

    evidence_steps = [s for s in chain if s["stage"] == EVIDENCE]
    assert all(s["origin"] == ORIGIN_AGENT for s in evidence_steps)
    assert "Reuters" in evidence_steps[0]["content"]
    assert evidence_steps[0]["tool_used"] == "search_web"

    materiality = next(s for s in chain if s["stage"] == MATERIALITY)
    assert materiality["origin"] == ORIGIN_AGENT   # the agent explained it
    assert "exceeds the 6 days of float" in materiality["content"]


def test_decision_step_matches_the_policy_output():
    finding = agent_finding()
    trends = seeded_trends()
    decision = decide(finding, trends)
    chain = build_chain(finding, decision, trends)

    step = chain[-1]
    assert step["stage"] == DECISION
    assert step["origin"] == ORIGIN_SYSTEM
    assert step["tool_used"] == "EscalationPolicy.decide"
    assert decision["reason_code"] == "RECURRING_ACCELERATING"
    assert decision["reason_code"] in step["content"]
    assert decision["rationale"] in step["content"]
    assert str(decision["priority"]) in step["content"]
    assert "ESCALATE" in step["content"]
    # It shows its working: the inputs the policy actually read.
    assert "repeated_slip" in step["content"]
    assert "domain peak 72" in step["content"]
    assert "Prior human review: none" in step["content"]


def test_decision_step_records_a_prior_human_review():
    finding = agent_finding(severity=55)
    trends = seeded_trends()
    trends["human_reviews"] = [{
        "finding_id": 11, "risk_domain": "logistics", "severity": 60,
        "decision": "overridden", "corrected_is_material": 0,
        "reviewer_note": "Rerouted.", "created_at": "2026-07-25 09:00:00",
    }]
    trends["slip_events"] = []

    decision = decide(finding, trends)
    step = build_chain(finding, decision, trends)[-1]

    assert decision["reason_code"] == "HUMAN_ALREADY_DECIDED"
    assert "overridden at severity 60" in step["content"]


def test_trend_read_step_carries_the_numbers():
    finding = agent_finding()
    trends = seeded_trends()
    chain = build_chain(finding, decide(finding, trends), trends)

    step = next(s for s in chain if s["stage"] == TREND_READ)
    assert step["origin"] == ORIGIN_SYSTEM
    assert step["tool_used"] == "TrendAnalyzer.analyze"
    assert "RECURRING logistics" in step["content"]
    assert "18 -> 45 -> 72" in step["content"]
    assert "+14d on 2026-07-06" in step["content"]
    assert "28d cumulative" in step["content"]
    assert "repeated_slip" in step["content"]


# -- the no-evidence case ---------------------------------------------------


def test_heuristic_finding_still_yields_a_coherent_chain():
    """No agent evidence at all: the chain is synthesized, honestly labelled."""
    finding = agent_finding(
        source="heuristic", severity=70, confidence=50,
        verdict_text="Sanctions create a High Risk exposure for the shipment.",
    )
    decision = decide(finding, {})
    chain = build_chain(finding, decision, {})

    stages = [s["stage"] for s in chain]
    assert stages == [EVIDENCE, TREND_READ, MATERIALITY, DECISION]
    assert all(s["origin"] == ORIGIN_SYSTEM for s in chain)
    assert all(s["stage"] in STAGES for s in chain)

    evidence = chain[0]
    # It says plainly that nothing structured was supplied - no invented source.
    assert "No structured evidence was supplied" in evidence["content"]
    assert "Sanctions create a High Risk exposure" in evidence["content"]
    assert evidence["tool_used"] is None

    assert "first check" in chain[1]["content"]
    assert decision["reason_code"] == "HEURISTIC_UNCERTAIN"
    assert chain[-1]["stage"] == DECISION
    assert "HEURISTIC_UNCERTAIN" in chain[-1]["content"]


def test_malformed_evidence_falls_back_rather_than_guessing():
    finding = agent_finding()
    decision = decide(finding, {})

    for junk in ("not a list", [], [{"irrelevant": "x"}], [None, 42]):
        chain = build_chain(finding, decision, {}, evidence=junk)
        evidence = [s for s in chain if s["stage"] == EVIDENCE]
        assert len(evidence) == 1
        assert evidence[0]["origin"] == ORIGIN_SYSTEM
        assert "No structured evidence was supplied" in evidence[0]["content"]


def test_evidence_without_a_tool_still_records_the_source():
    finding = agent_finding()
    chain = build_chain(
        finding, decide(finding, {}), {},
        evidence=[{"source": "Lloyd's List", "snippet": "Berth backlog at three days."}],
    )

    evidence = [s for s in chain if s["stage"] == EVIDENCE]
    assert len(evidence) == 1
    assert evidence[0]["origin"] == ORIGIN_AGENT
    assert "Lloyd's List" in evidence[0]["content"]
    assert not [s for s in chain if s["stage"] == TOOL_SELECTED]


# -- end to end through the extractor ---------------------------------------


def test_extractor_attaches_a_chain_to_every_finding():
    content = """LOGISTICS_RISK_AGENT > Recurring exposure.

```finding_json
{"findings": [
  {"shipment_id": "123456", "severity": 72, "confidence": 81, "is_material": true,
   "verdict": "Strike exceeds float.",
   "why_material": "9-day delay against 6 days of float.",
   "evidence": [{"tool": "search_web", "source": "Reuters", "snippet": "Strike from 2026-06-27."}]},
  {"shipment_id": "123457", "severity": 25, "confidence": 88, "is_material": false,
   "verdict": "Rerouted, no exposure."}
]}
```"""

    findings = extract_findings(
        "LOGISTICS_RISK_AGENT", content, ["123456", "123457"],
        {"123456": seeded_trends()},
    )

    for finding in findings:
        chain = finding["reasoning_steps"]
        assert chain, "every finding must carry a chain"
        assert chain[-1]["stage"] == DECISION
        assert chain[-1]["content"].startswith(finding["action"].upper())

    with_evidence, without_evidence = findings
    assert any(s["origin"] == ORIGIN_AGENT for s in with_evidence["reasoning_steps"])
    assert all(s["origin"] == ORIGIN_SYSTEM for s in without_evidence["reasoning_steps"])


def test_extractor_chain_survives_the_heuristic_path():
    findings = extract_findings(
        "POLITICAL_RISK_AGENT",
        "POLITICAL_RISK_AGENT > Sanctions create a High Risk exposure.",
        ["123456"],
    )

    chain = findings[0]["reasoning_steps"]
    assert [s["stage"] for s in chain] == [EVIDENCE, TREND_READ, MATERIALITY, DECISION]
    assert all(s["origin"] == ORIGIN_SYSTEM for s in chain)


# -- the UI read path -------------------------------------------------------


def test_get_escalation_with_reasoning_returns_one_renderable_panel(memory, db_path):
    run_id = memory.start_run()
    finding = agent_finding()
    decision = decide(finding, seeded_trends())

    finding_id = memory.record_finding(
        run_id, finding["shipment_id"], finding["risk_domain"],
        finding["severity"], finding["confidence"], finding["verdict_text"],
        is_material=finding["is_material"], status=decision["status"],
        schedule_variance_days=28,
        escalation_reason=decision["reason_code"],
        escalation_rationale=decision["rationale"],
        escalation_priority=decision["priority"],
    )
    ReasoningRecorder(finding_id).step(
        TRIAGE, "Promoted: 28 days behind plan."
    ).extend(build_chain(finding, decision, seeded_trends())).flush(
        connection_string=db_path)

    panel = memory.get_escalation_with_reasoning(finding_id)

    assert panel["shipment_id"] == SHIPMENT
    assert panel["status"] == "escalated"
    assert panel["decision"]["reason_code"] == "RECURRING_ACCELERATING"
    assert panel["decision"]["rationale"] == decision["rationale"]
    assert panel["decision"]["priority"] == decision["priority"]
    assert panel["schedule_variance_days"] == 28
    assert panel["human_review"] is None

    stages = [s["stage"] for s in panel["reasoning"]]
    assert stages[0] == TRIAGE
    assert stages[-1] == DECISION
    assert all(s["origin"] in (ORIGIN_AGENT, ORIGIN_SYSTEM) for s in panel["reasoning"])


def test_get_escalation_with_reasoning_includes_the_human_review(memory, db_path, finding_id):
    from repositories import FeedbackRepo

    FeedbackRepo(db_path).create(
        finding_id=finding_id, decision="approved", reviewer_note="Agreed."
    )
    panel = memory.get_escalation_with_reasoning(finding_id)

    assert panel["human_review"]["decision"] == "approved"
    assert panel["human_review"]["reviewer_note"] == "Agreed."


def test_missing_finding_returns_none(memory):
    assert memory.get_escalation_with_reasoning(9999) is None
    assert memory.get_finding_reasoning(9999) == []
