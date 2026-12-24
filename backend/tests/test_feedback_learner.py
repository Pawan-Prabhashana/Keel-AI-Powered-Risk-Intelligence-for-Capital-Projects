"""Tests for the Phase 6 feedback loop.

What has to hold:

  * Repeated corrections of a domain harden into a suppression, and a later
    low-severity finding auto-resolves citing that feedback.
  * The guardrail is sacred: the instant severity exceeds what the human
    accepted, or a new slip lands, suppression is void and the finding
    escalates.
  * Deltas are bounded and cannot run away, and approvals cannot make the
    system cocky.
  * The whole thing is reversible: delete the feedback rows and every profile
    returns to neutral.

    pytest tests/test_feedback_learner.py -v
"""

import os
import sqlite3

import pytest

from repositories import FeedbackRepo
from services.escalation_policy import (
    ACTION_AUTO_RESOLVE,
    ACTION_ESCALATE,
    ACTION_INFORM,
    CONFIDENCE_HIGH,
    decide,
)
from services.feedback_learner import (
    CONFIDENCE_DELTA_PER_APPROVAL,
    CONFIDENCE_DELTA_PER_CORRECTION,
    MAX_NEGATIVE_CONFIDENCE_DELTA,
    MAX_POSITIVE_CONFIDENCE_DELTA,
    MIXED_SIGNAL_DELTA_FLOOR,
    STANCE_DOWNWEIGHT,
    STANCE_NEUTRAL,
    STANCE_SUPPRESS,
    STANCE_TRUST_MORE,
    SUPPRESSION_MIN_CORRECTIONS,
    TRUST_MIN_APPROVALS,
    FeedbackLearner,
    suppression_is_void,
)
from services.memory_service import MemoryService
from services.reasoning_recorder import FEEDBACK, build_chain

BACKEND_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCHEMA = os.path.join(BACKEND_DIR, "sql", "schema_sqlite.sql")

SHIPMENT = "123457"
DOMAIN = "logistics"


@pytest.fixture
def db_path(tmp_path):
    path = str(tmp_path / "keel_feedback_test.db")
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
def learner(db_path):
    return FeedbackLearner(db_path)


def corrected_finding(memory, severity=60, domain=DOMAIN, decision="overridden",
                      corrected_is_material=0, note="Not material."):
    """Records a finding and a human correction on it. Returns the ids."""
    run_id = memory.start_run()
    finding_id = memory.record_finding(
        run_id, SHIPMENT, domain, severity, 70, "Verdict.",
        is_material=1, status="escalated",
    )
    memory.finish_run(run_id, shipments_checked=1)
    result = memory.record_feedback(
        finding_id, decision, reviewer_note=note,
        corrected_is_material=corrected_is_material,
    )
    return finding_id, result["feedback_id"]


def finding(severity=50, confidence=70, domain=DOMAIN, **overrides):
    base = {
        "shipment_id": SHIPMENT,
        "risk_domain": domain,
        "severity": severity,
        "confidence": confidence,
        "is_material": 0,
        "source": "agent",
    }
    base.update(overrides)
    return base


# -- recording --------------------------------------------------------------


def test_record_feedback_returns_the_updated_state(memory):
    run_id = memory.start_run()
    finding_id = memory.record_finding(
        run_id, SHIPMENT, DOMAIN, 68, 78, "Strike.", is_material=1, status="escalated"
    )

    result = memory.record_feedback(
        finding_id, "overridden", reviewer_note="Rerouted.", corrected_is_material=0
    )

    assert result["finding_id"] == finding_id
    assert result["decision"] == "overridden"
    assert result["shipment_id"] == SHIPMENT
    assert result["adjustment_profile"]["suggested_stance"] == STANCE_DOWNWEIGHT
    assert result["adjustment_profile"]["evidence"] == [result["feedback_id"]]


def test_record_feedback_on_a_missing_finding_returns_none(memory):
    assert memory.record_feedback(9999, "approved") is None


# -- profiles ---------------------------------------------------------------


def test_no_feedback_is_neutral(learner):
    profile = learner.profile(SHIPMENT, DOMAIN)

    assert profile["suggested_stance"] == STANCE_NEUTRAL
    assert profile["suggested_confidence_delta"] == 0
    assert profile["evidence"] == []
    assert profile["baseline_severity"] is None
    assert "nothing is adjusted" in profile["rationale"]


def test_one_correction_downweights(memory, learner):
    corrected_finding(memory, severity=60)

    profile = learner.profile(SHIPMENT, DOMAIN)
    assert profile["suggested_stance"] == STANCE_DOWNWEIGHT
    assert profile["suggested_confidence_delta"] == CONFIDENCE_DELTA_PER_CORRECTION
    assert profile["correction_count"] == 1


def test_two_corrections_harden_into_suppression(memory, learner):
    corrected_finding(memory, severity=55)
    corrected_finding(memory, severity=60, decision="dismissed",
                      corrected_is_material=None)

    profile = learner.profile(SHIPMENT, DOMAIN)

    assert SUPPRESSION_MIN_CORRECTIONS == 2
    assert profile["suggested_stance"] == STANCE_SUPPRESS
    assert profile["correction_count"] == 2
    assert profile["suggested_confidence_delta"] == 2 * CONFIDENCE_DELTA_PER_CORRECTION
    assert profile["dispositions"] == {"overridden": 1, "dismissed": 1, "approved": 0}
    assert len(profile["evidence"]) == 2
    # The guardrail baseline comes from the most recent correction.
    assert profile["baseline_severity"] == 60
    assert profile["since"] is not None
    assert "set aside" in profile["rationale"]
    assert "severity rises above 60" in profile["rationale"]


def test_an_override_that_did_not_flip_materiality_is_not_a_correction(memory, learner):
    """Overriding without correcting materiality is a note, not a reversal."""
    corrected_finding(memory, decision="overridden", corrected_is_material=None)
    corrected_finding(memory, decision="overridden", corrected_is_material=None)

    profile = learner.profile(SHIPMENT, DOMAIN)
    assert profile["correction_count"] == 0
    assert profile["suggested_stance"] == STANCE_NEUTRAL


def test_mixed_signals_downweight_gently(memory, learner):
    corrected_finding(memory, severity=60)
    corrected_finding(memory, decision="approved", corrected_is_material=None)

    profile = learner.profile(SHIPMENT, DOMAIN)
    assert profile["suggested_stance"] == STANCE_DOWNWEIGHT
    assert profile["suggested_confidence_delta"] >= MIXED_SIGNAL_DELTA_FLOOR
    assert "mixed" in profile["rationale"]


def test_repeated_approvals_trust_more(memory, learner):
    for _ in range(TRUST_MIN_APPROVALS):
        corrected_finding(memory, decision="approved", corrected_is_material=None)

    profile = learner.profile(SHIPMENT, DOMAIN)
    assert profile["suggested_stance"] == STANCE_TRUST_MORE
    assert profile["suggested_confidence_delta"] == (
        TRUST_MIN_APPROVALS * CONFIDENCE_DELTA_PER_APPROVAL
    )
    assert profile["baseline_severity"] is None  # approvals set no guardrail


def test_a_single_approval_is_not_a_pattern(memory, learner):
    corrected_finding(memory, decision="approved", corrected_is_material=None)

    profile = learner.profile(SHIPMENT, DOMAIN)
    assert profile["suggested_stance"] == STANCE_NEUTRAL
    assert profile["suggested_confidence_delta"] == 0


def test_profiles_are_scoped_to_one_domain(memory, learner):
    corrected_finding(memory, domain="tariff")
    corrected_finding(memory, domain="tariff")

    assert learner.profile(SHIPMENT, "tariff")["suggested_stance"] == STANCE_SUPPRESS
    assert learner.profile(SHIPMENT, DOMAIN)["suggested_stance"] == STANCE_NEUTRAL


# -- bounds -----------------------------------------------------------------


def test_negative_delta_cannot_run_away(memory, learner):
    for _ in range(12):
        corrected_finding(memory, severity=50)

    profile = learner.profile(SHIPMENT, DOMAIN)
    assert profile["correction_count"] == 12
    assert profile["suggested_confidence_delta"] == MAX_NEGATIVE_CONFIDENCE_DELTA
    assert profile["suggested_confidence_delta"] >= MAX_NEGATIVE_CONFIDENCE_DELTA


def test_positive_delta_cannot_run_away(memory, learner):
    for _ in range(20):
        corrected_finding(memory, decision="approved", corrected_is_material=None)

    profile = learner.profile(SHIPMENT, DOMAIN)
    assert profile["suggested_confidence_delta"] == MAX_POSITIVE_CONFIDENCE_DELTA


def test_approvals_alone_cannot_make_a_mid_confidence_finding_confident(memory, learner):
    """The positive cap is deliberately too small to cross CONFIDENCE_HIGH."""
    for _ in range(20):
        corrected_finding(memory, decision="approved", corrected_is_material=None)

    profile = learner.profile(SHIPMENT, DOMAIN)
    mid_confidence = CONFIDENCE_HIGH - MAX_POSITIVE_CONFIDENCE_DELTA - 1

    decision = decide(
        finding(severity=45, confidence=mid_confidence), {}, adjustment_profile=profile
    )
    assert decision["inputs"]["effective_confidence"] < CONFIDENCE_HIGH
    assert decision["inputs"]["reported_confidence"] == mid_confidence


def test_reported_confidence_is_never_mutated(memory, learner):
    corrected_finding(memory, severity=55)
    corrected_finding(memory, severity=60)
    profile = learner.profile(SHIPMENT, DOMAIN)

    original = finding(severity=40, confidence=70)
    decision = decide(dict(original), {}, adjustment_profile=profile)

    assert decision["inputs"]["reported_confidence"] == 70
    assert decision["inputs"]["confidence_before_feedback"] == 70
    assert decision["inputs"]["effective_confidence"] == 70 + profile[
        "suggested_confidence_delta"]
    assert original["confidence"] == 70


# -- reversibility ----------------------------------------------------------


def test_deleting_feedback_returns_the_profile_to_neutral(memory, learner, db_path):
    corrected_finding(memory, severity=55)
    corrected_finding(memory, severity=60)
    assert learner.profile(SHIPMENT, DOMAIN)["suggested_stance"] == STANCE_SUPPRESS

    conn = sqlite3.connect(db_path)
    conn.execute("DELETE FROM human_feedback")
    conn.commit()
    conn.close()

    profile = learner.profile(SHIPMENT, DOMAIN)
    assert profile["suggested_stance"] == STANCE_NEUTRAL
    assert profile["suggested_confidence_delta"] == 0
    assert profile["evidence"] == []
    assert memory.get_learning_summary()["active_profile_count"] == 0


# -- the policy applying a profile ------------------------------------------


def test_suppressed_domain_auto_resolves_a_quiet_finding(memory, learner):
    corrected_finding(memory, severity=55)
    corrected_finding(memory, severity=60)
    profile = learner.profile(SHIPMENT, DOMAIN)

    decision = decide(
        finding(severity=45, confidence=70), {}, adjustment_profile=profile
    )

    assert decision["action"] == ACTION_AUTO_RESOLVE
    assert decision["reason_code"] == "FEEDBACK_SUPPRESSED"
    assert decision["priority"] == 0
    assert "set aside logistics risk on this shipment 2 times" in decision["rationale"]
    assert decision["inputs"]["feedback_stance"] == STANCE_SUPPRESS
    assert decision["inputs"]["feedback_guardrail_tripped"] is False
    assert len(decision["inputs"]["feedback_evidence"]) == 2


def test_downweighted_domain_informs_instead_of_escalating(memory, learner):
    corrected_finding(memory, severity=80)
    profile = learner.profile(SHIPMENT, DOMAIN)

    # Without the profile this is a plain escalation.
    plain = decide(finding(severity=45, confidence=60), {
        "flags": {"repeated_slip": True, "risk_accelerating": False, "chronic": False},
    })
    assert plain["action"] == ACTION_ESCALATE

    adjusted = decide(finding(severity=45, confidence=60), {
        "flags": {"repeated_slip": True, "risk_accelerating": False, "chronic": False},
    }, adjustment_profile=profile)

    assert adjusted["action"] == ACTION_INFORM
    assert adjusted["reason_code"] == "FEEDBACK_DOWNWEIGHTED"
    assert "corrected logistics findings on this shipment before" in adjusted["rationale"]


def test_no_profile_behaves_exactly_as_before(memory):
    """Feedback support must not change decisions when there is no profile."""
    for case in (
        finding(severity=78, confidence=55),
        finding(severity=20, confidence=88),
        finding(severity=45, confidence=85),
    ):
        assert decide(case, {}) == decide(case, {}, adjustment_profile=None)


# -- THE GUARDRAIL ----------------------------------------------------------


def test_guardrail_higher_severity_voids_suppression(memory, learner):
    """The moment it gets worse than the human accepted, it comes back."""
    corrected_finding(memory, severity=55)
    corrected_finding(memory, severity=60)
    profile = learner.profile(SHIPMENT, DOMAIN)
    assert profile["baseline_severity"] == 60

    # At the accepted level: still suppressed.
    at_baseline = decide(finding(severity=60, confidence=70), {}, adjustment_profile=profile)
    assert at_baseline["action"] == ACTION_AUTO_RESOLVE
    assert at_baseline["reason_code"] == "FEEDBACK_SUPPRESSED"

    # One point above it: through the guardrail.
    above = decide(
        finding(severity=61, confidence=70, is_material=1), {}, adjustment_profile=profile
    )
    assert above["action"] == ACTION_ESCALATE
    assert above["reason_code"] != "FEEDBACK_SUPPRESSED"
    assert above["inputs"]["feedback_guardrail_tripped"] is True


def test_guardrail_a_new_slip_voids_suppression(memory, learner):
    corrected_finding(memory, severity=60)
    corrected_finding(memory, severity=60)
    profile = learner.profile(SHIPMENT, DOMAIN)

    trends_with_new_slip = {
        "flags": {"repeated_slip": True, "risk_accelerating": False, "chronic": True},
        "slip_events": [{"date": "2099-01-01 00:00:00", "incremental_slip_days": 14}],
        "domains": {},
        "human_reviews": [],
    }

    decision = decide(
        finding(severity=50, confidence=70, is_material=1),
        trends_with_new_slip,
        adjustment_profile=profile,
    )

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] != "FEEDBACK_SUPPRESSED"
    assert decision["inputs"]["feedback_guardrail_tripped"] is True


def test_guardrail_an_old_slip_does_not_void_suppression(memory, learner):
    corrected_finding(memory, severity=60)
    corrected_finding(memory, severity=60)
    profile = learner.profile(SHIPMENT, DOMAIN)

    trends_with_old_slip = {
        "flags": {"repeated_slip": True, "risk_accelerating": False, "chronic": True},
        "slip_events": [{"date": "2020-01-01 00:00:00", "incremental_slip_days": 14}],
        "domains": {},
        "human_reviews": [],
    }

    decision = decide(
        finding(severity=50, confidence=70), trends_with_old_slip,
        adjustment_profile=profile,
    )
    assert decision["reason_code"] == "FEEDBACK_SUPPRESSED"


def test_guardrail_new_material_risk_always_gets_through(memory, learner):
    """No amount of feedback can bury a genuinely new material risk."""
    for _ in range(12):
        corrected_finding(memory, severity=40)
    profile = learner.profile(SHIPMENT, DOMAIN)
    assert profile["suggested_stance"] == STANCE_SUPPRESS

    decision = decide(
        finding(severity=90, confidence=85, is_material=1), {}, adjustment_profile=profile
    )
    assert decision["action"] == ACTION_ESCALATE


def test_suppression_is_void_helper():
    profile = {"baseline_severity": 60, "since": "2026-07-09 09:00:00"}

    assert suppression_is_void(profile, 61) is True
    assert suppression_is_void(profile, 60) is False
    assert suppression_is_void(profile, 55) is False
    assert suppression_is_void(profile, 55, {
        "slip_events": [{"date": "2026-07-20 06:00:00"}]}) is True
    assert suppression_is_void(profile, 55, {
        "slip_events": [{"date": "2026-07-01 06:00:00"}]}) is False
    assert suppression_is_void(None, 99) is False


# -- learning summary and the trace -----------------------------------------


def test_learning_summary_lists_active_profiles(memory, learner):
    corrected_finding(memory, severity=55)
    corrected_finding(memory, severity=60)
    corrected_finding(memory, domain="tariff", decision="approved",
                      corrected_is_material=None)
    corrected_finding(memory, domain="tariff", decision="approved",
                      corrected_is_material=None)

    summary = memory.get_learning_summary()

    assert summary["active_profile_count"] == 2
    assert summary["by_stance"][STANCE_SUPPRESS] == 1
    assert summary["by_stance"][STANCE_TRUST_MORE] == 1
    # Strongest stance first.
    assert summary["profiles"][0]["suggested_stance"] == STANCE_SUPPRESS
    for profile in summary["profiles"]:
        assert profile["rationale"]
        assert profile["evidence"]


def test_feedback_step_appears_in_the_reasoning_chain(memory, learner):
    corrected_finding(memory, severity=55)
    corrected_finding(memory, severity=60)
    profile = learner.profile(SHIPMENT, DOMAIN)

    judged = finding(severity=45, confidence=70)
    decision = decide(judged, {}, adjustment_profile=profile)
    chain = build_chain(judged, decision, {}, adjustment_profile=profile)

    step = next(s for s in chain if s["stage"] == FEEDBACK)
    assert step["origin"] == "system"
    assert step["tool_used"] == "FeedbackLearner.profile"
    assert str(profile["evidence"]) in step["content"]
    assert "-16 points" in step["content"] or "-16" in step["content"]
    assert "reported 70 is unchanged" in step["content"]
    # It sits before the materiality call and the decision.
    stages = [s["stage"] for s in chain]
    assert stages.index(FEEDBACK) < stages.index("materiality") < stages.index("decision")


def test_no_feedback_step_when_nothing_was_learned(memory):
    judged = finding(severity=45, confidence=70)
    chain = build_chain(judged, decide(judged, {}), {})
    assert not [s for s in chain if s["stage"] == FEEDBACK]


def test_feedback_step_records_the_guardrail_firing(memory, learner):
    corrected_finding(memory, severity=55)
    corrected_finding(memory, severity=60)
    profile = learner.profile(SHIPMENT, DOMAIN)

    judged = finding(severity=75, confidence=70, is_material=1)
    decision = decide(judged, {}, adjustment_profile=profile)
    chain = build_chain(judged, decision, {}, adjustment_profile=profile)

    step = next(s for s in chain if s["stage"] == FEEDBACK)
    assert "GUARDRAIL" in step["content"]
    assert "not held back" in step["content"]


# -- end to end through a stored finding ------------------------------------


def test_full_loop_records_feedback_then_changes_the_next_decision(memory, learner, db_path):
    """Two corrections, then a fresh finding is auto-resolved citing them."""
    corrected_finding(memory, severity=55)
    corrected_finding(memory, severity=60)

    profile = memory.get_feedback_profile(SHIPMENT, DOMAIN)
    judged = finding(severity=50, confidence=72)
    decision = decide(judged, {}, adjustment_profile=profile)

    run_id = memory.start_run()
    finding_id = memory.record_finding(
        run_id, SHIPMENT, DOMAIN, judged["severity"], judged["confidence"],
        "Quiet week on the Hamburg lane.",
        status=decision["status"],
        escalation_reason=decision["reason_code"],
        escalation_rationale=decision["rationale"],
        escalation_priority=decision["priority"],
    )
    memory.finish_run(run_id, shipments_checked=1)

    stored = memory.get_escalation_with_reasoning(finding_id)
    assert stored["status"] == "auto_resolved"
    assert stored["decision"]["reason_code"] == "FEEDBACK_SUPPRESSED"
    assert memory.get_open_escalations(run_id=run_id) == []
