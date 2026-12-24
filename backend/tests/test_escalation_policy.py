"""Tests for the Phase 4 escalation policy.

One crafted case per reason code, plus the scenarios that define the policy's
purpose: high stakes with doubt goes to a human, confident low stakes does
not, and a decision a human already made is not re-litigated without new
evidence.

The policy is pure, so every test here builds its inputs as plain dicts - no
database involved.

    pytest tests/test_escalation_policy.py -v
"""

import pytest

from services.escalation_policy import (
    ACTION_AUTO_RESOLVE,
    ACTION_ESCALATE,
    ACTION_INFORM,
    ACTION_TO_STATUS,
    CONFIDENCE_HIGH,
    ESCALATE_PRIORITY_FLOOR,
    HEURISTIC_CONFIDENCE_CEILING,
    INFORM_PRIORITY_CEILING,
    SEVERITY_HIGH,
    SEVERITY_LOW,
    decide,
    effective_confidence,
)

SHIPMENT = "123456"


def finding(**overrides):
    """A middling agent finding; override whatever the case needs."""
    base = {
        "shipment_id": SHIPMENT,
        "risk_domain": "logistics",
        "severity": 50,
        "confidence": 70,
        "is_material": 0,
        "source": "agent",
    }
    base.update(overrides)
    return base


def trends(domain="logistics", severities=None, direction="flat",
           flags=None, accelerating_domains=None, reviews=None, slips=None):
    """A TrendAnalyzer-shaped dict with only the fields the policy reads."""
    severities = severities or [40]
    return {
        "shipment_id": SHIPMENT,
        "domains": {
            domain: {
                "severities": severities,
                "direction": direction,
                "latest_severity": severities[-1],
                "peak_severity": max(severities),
                "recurrence": "recurring" if len(severities) > 1 else "new",
            }
        },
        "accelerating_domains": accelerating_domains or [],
        "slip_events": slips or [],
        "human_reviews": reviews or [],
        "flags": flags or {
            "repeated_slip": False, "risk_accelerating": False, "chronic": False
        },
    }


def override_review(severity=60, domain="logistics", created_at="2026-07-09 09:00:00",
                    decision="overridden", corrected_is_material=0):
    """A human decision closing out a domain."""
    return {
        "finding_id": 11,
        "risk_domain": domain,
        "severity": severity,
        "decision": decision,
        "corrected_is_material": corrected_is_material,
        "reviewer_note": "Rerouted; not material.",
        "created_at": created_at,
    }


# -- the six required scenarios ---------------------------------------------


def test_high_severity_low_confidence_escalates():
    """The money case: it matters and the agent is not sure."""
    decision = decide(finding(severity=78, confidence=55), trends())

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] == "HIGH_STAKES_LOW_CONFIDENCE"
    assert decision["status"] == "escalated"
    assert decision["priority"] >= ESCALATE_PRIORITY_FLOOR
    assert "confidence is only 55" in decision["rationale"]


def test_high_confidence_but_accelerating_new_peak_escalates():
    """Trajectory overrides a single confident read."""
    decision = decide(
        finding(severity=81, confidence=90, is_material=1),
        trends(
            severities=[40, 66],
            direction="rising",
            accelerating_domains=["logistics"],
            flags={"repeated_slip": True, "risk_accelerating": True, "chronic": True},
        ),
    )

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] == "RECURRING_ACCELERATING"
    assert "still climbing" in decision["rationale"]
    # Four boosts worth 40% of the 19 points between 81 and 100.
    assert decision["priority"] == 89


def test_low_severity_high_confidence_not_material_auto_resolves():
    decision = decide(finding(severity=20, confidence=88, is_material=0), trends())

    assert decision["action"] == ACTION_AUTO_RESOLVE
    assert decision["reason_code"] == "CONFIDENT_LOW_RISK"
    assert decision["status"] == "auto_resolved"
    assert decision["priority"] == 0


def test_prior_override_with_no_new_evidence_auto_resolves():
    """A human said no. Nothing changed. Do not ask again."""
    decision = decide(
        finding(severity=55, confidence=60, is_material=1),
        trends(reviews=[override_review(severity=60)]),
    )

    assert decision["action"] == ACTION_AUTO_RESOLVE
    assert decision["reason_code"] == "HUMAN_ALREADY_DECIDED"
    assert decision["priority"] == 0
    assert "already ruled" in decision["rationale"]


def test_prior_override_but_severity_now_higher_escalates():
    decision = decide(
        finding(severity=75, confidence=60, is_material=1),
        trends(reviews=[override_review(severity=60)]),
    )

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] == "NEW_EVIDENCE_AFTER_OVERRIDE"
    assert "no longer holds" in decision["rationale"]


def test_heuristic_finding_at_high_stakes_escalates():
    """We are guessing about something that matters - ask a human."""
    decision = decide(
        finding(severity=70, confidence=95, source="heuristic"),
        trends(),
    )

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] == "HEURISTIC_UNCERTAIN"
    assert "inferred" in decision["rationale"]


# -- remaining reason codes -------------------------------------------------


def test_stable_known_risk_informs():
    """Material, but seen before and not getting worse."""
    decision = decide(
        finding(severity=55, confidence=85, is_material=1),
        trends(severities=[70, 62, 55], direction="falling"),
    )

    assert decision["action"] == ACTION_INFORM
    assert decision["reason_code"] == "STABLE_KNOWN_RISK"
    assert decision["status"] == "informational"
    assert decision["priority"] <= INFORM_PRIORITY_CEILING


def test_first_material_finding_escalates_once():
    """Nothing on record for this domain yet - a human should see it once."""
    decision = decide(
        finding(severity=72, confidence=85, is_material=1),
        {},  # no history at all
    )

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] == "NEW_MATERIAL_RISK"
    assert "first" in decision["rationale"]


def test_confident_moderate_risk_informs():
    decision = decide(finding(severity=45, confidence=85, is_material=0), trends())

    assert decision["action"] == ACTION_INFORM
    assert decision["reason_code"] == "CONFIDENT_MODERATE_RISK"


def test_low_confidence_low_stakes_informs():
    """Uncertain, but not about anything that matters yet."""
    decision = decide(finding(severity=35, confidence=40, is_material=0), trends())

    assert decision["action"] == ACTION_INFORM
    assert decision["reason_code"] == "LOW_CONFIDENCE_LOW_STAKES"


def test_every_reason_code_is_reachable():
    """No branch is dead and none returns without a code or rationale."""
    cases = [
        decide(finding(severity=55, confidence=60, is_material=1),
               trends(reviews=[override_review(severity=60)])),
        decide(finding(severity=75, confidence=60, is_material=1),
               trends(reviews=[override_review(severity=60)])),
        decide(finding(severity=70, source="heuristic"), trends()),
        decide(finding(severity=81, confidence=90, is_material=1),
               trends(severities=[40, 66], direction="rising",
                      accelerating_domains=["logistics"])),
        decide(finding(severity=78, confidence=55), trends()),
        decide(finding(severity=20, confidence=88), trends()),
        decide(finding(severity=55, confidence=85, is_material=1),
               trends(severities=[70, 62, 55], direction="falling")),
        decide(finding(severity=72, confidence=85, is_material=1), {}),
        decide(finding(severity=45, confidence=85), trends()),
        decide(finding(severity=35, confidence=40), trends()),
    ]

    codes = {c["reason_code"] for c in cases}
    assert codes == {
        "HUMAN_ALREADY_DECIDED",
        "NEW_EVIDENCE_AFTER_OVERRIDE",
        "HEURISTIC_UNCERTAIN",
        "RECURRING_ACCELERATING",
        "HIGH_STAKES_LOW_CONFIDENCE",
        "CONFIDENT_LOW_RISK",
        "STABLE_KNOWN_RISK",
        "NEW_MATERIAL_RISK",
        "CONFIDENT_MODERATE_RISK",
        "LOW_CONFIDENCE_LOW_STAKES",
    }
    for case in cases:
        assert case["rationale"].endswith(".")
        assert case["action"] in ACTION_TO_STATUS
        assert 0 <= case["priority"] <= 100


# -- override handling in detail --------------------------------------------


def test_new_slip_after_an_override_is_new_evidence():
    """Same severity, but the date moved again since the human ruled."""
    decision = decide(
        finding(severity=55, confidence=60, is_material=1),
        trends(
            reviews=[override_review(severity=60, created_at="2026-07-09 09:00:00")],
            slips=[{"date": "2026-07-20 06:04:00", "incremental_slip_days": 14}],
        ),
    )

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] == "NEW_EVIDENCE_AFTER_OVERRIDE"


def test_slip_before_the_override_is_not_new_evidence():
    decision = decide(
        finding(severity=55, confidence=60, is_material=1),
        trends(
            reviews=[override_review(severity=60, created_at="2026-07-09 09:00:00")],
            slips=[{"date": "2026-07-06 06:04:00", "incremental_slip_days": 14}],
        ),
    )

    assert decision["action"] == ACTION_AUTO_RESOLVE
    assert decision["reason_code"] == "HUMAN_ALREADY_DECIDED"


def test_a_dismissal_also_settles_the_domain():
    decision = decide(
        finding(risk_domain="political", severity=40, confidence=58),
        trends(domain="political", reviews=[override_review(
            severity=40, domain="political", decision="dismissed",
            corrected_is_material=None,
        )]),
    )

    assert decision["reason_code"] == "HUMAN_ALREADY_DECIDED"


def test_an_approval_does_not_suppress_anything():
    """Approving an escalation confirms it; it must not silence future ones."""
    decision = decide(
        finding(severity=78, confidence=55),
        trends(reviews=[override_review(
            severity=72, decision="approved", corrected_is_material=None
        )]),
    )

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] == "HIGH_STAKES_LOW_CONFIDENCE"


def test_an_override_in_another_domain_is_ignored():
    decision = decide(
        finding(risk_domain="tariff", severity=78, confidence=55),
        trends(domain="tariff", reviews=[override_review(domain="logistics")]),
    )

    assert decision["reason_code"] == "HIGH_STAKES_LOW_CONFIDENCE"


# -- confidence handling ----------------------------------------------------


def test_heuristic_confidence_is_capped():
    assert effective_confidence({"confidence": 95, "source": "heuristic"}) == \
        HEURISTIC_CONFIDENCE_CEILING
    assert effective_confidence({"confidence": 40, "source": "heuristic"}) == 40
    assert effective_confidence({"confidence": 95, "source": "agent"}) == 95


def test_heuristic_at_low_stakes_does_not_escalate():
    """The heuristic discount only matters when the stakes are real."""
    decision = decide(finding(severity=20, confidence=50, source="heuristic"), trends())

    assert decision["action"] == ACTION_INFORM
    assert decision["reason_code"] == "LOW_CONFIDENCE_LOW_STAKES"


def test_material_alone_makes_the_stakes_high():
    """A low severity that is material still counts as high stakes."""
    decision = decide(finding(severity=35, confidence=50, is_material=1), trends())

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] == "HIGH_STAKES_LOW_CONFIDENCE"


def test_repeated_slip_lifts_a_mid_severity_finding():
    """A worsening shipment makes a mid-range finding consequential."""
    decision = decide(
        finding(severity=40, confidence=50, is_material=0),
        trends(flags={"repeated_slip": True, "risk_accelerating": False, "chronic": True}),
    )

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] == "HIGH_STAKES_LOW_CONFIDENCE"


def test_trend_flags_do_not_promote_a_trivial_finding():
    """A severity-18 note stays noise even on a shipment that keeps slipping."""
    decision = decide(
        finding(severity=18, confidence=70, is_material=0),
        trends(flags={"repeated_slip": True, "risk_accelerating": True, "chronic": True}),
    )

    assert decision["action"] == ACTION_INFORM
    assert decision["reason_code"] == "LOW_CONFIDENCE_LOW_STAKES"
    assert decision["priority"] <= INFORM_PRIORITY_CEILING


def test_chronic_alone_never_raises_the_stakes():
    """Appearing in many runs orders the queue; it does not create urgency."""
    decision = decide(
        finding(severity=45, confidence=60, is_material=0),
        trends(flags={"repeated_slip": False, "risk_accelerating": False, "chronic": True}),
    )

    assert decision["action"] == ACTION_INFORM
    assert decision["reason_code"] == "LOW_CONFIDENCE_LOW_STAKES"


@pytest.mark.parametrize("confidence,expected_action", [
    (CONFIDENCE_HIGH - 1, ACTION_ESCALATE),
    (CONFIDENCE_HIGH, ACTION_INFORM),
])
def test_confidence_band_edge(confidence, expected_action):
    """CONFIDENCE_HIGH is inclusive: at the band we trust the agent."""
    decision = decide(
        finding(severity=SEVERITY_HIGH, confidence=confidence, is_material=0),
        trends(),
    )
    assert decision["action"] == expected_action


def test_severity_band_edges():
    """SEVERITY_LOW is inclusive for auto-resolve; one point above is not."""
    assert decide(finding(severity=SEVERITY_LOW, confidence=90), trends())["action"] \
        == ACTION_AUTO_RESOLVE
    assert decide(finding(severity=SEVERITY_LOW + 1, confidence=90), trends())["action"] \
        == ACTION_INFORM


# -- priority ordering ------------------------------------------------------


def test_priority_orders_a_mixed_batch():
    """Escalations outrank informs; within escalations, urgency wins."""
    batch = [
        ("confident_low", decide(finding(severity=15, confidence=90), trends())),
        ("confident_moderate", decide(finding(severity=45, confidence=85), trends())),
        ("high_stakes_doubt", decide(finding(severity=78, confidence=55), trends())),
        ("accelerating", decide(
            finding(severity=81, confidence=90, is_material=1),
            trends(severities=[40, 66], direction="rising",
                   accelerating_domains=["logistics"],
                   flags={"repeated_slip": True, "risk_accelerating": True,
                          "chronic": True}))),
        ("settled", decide(finding(severity=55, confidence=60, is_material=1),
                           trends(reviews=[override_review(severity=60)]))),
    ]

    ordered = [name for name, _ in sorted(batch, key=lambda b: -b[1]["priority"])]
    assert ordered == [
        "accelerating",        # 100: material + slipping + accelerating + chronic
        "high_stakes_doubt",   # escalation, uncertainty boost
        "confident_moderate",  # inform
        "confident_low",       # inform... auto-resolved, actually 0
        "settled",             # auto-resolved, 0
    ][:len(ordered)]

    # The invariant that matters: nothing informational outranks an escalation.
    escalations = [d["priority"] for _, d in batch if d["action"] == ACTION_ESCALATE]
    non_escalations = [d["priority"] for _, d in batch if d["action"] != ACTION_ESCALATE]
    assert min(escalations) > max(non_escalations)


def test_priority_is_bounded():
    """Boosts cannot push priority outside 0-100."""
    maxed = decide(
        finding(severity=100, confidence=10, is_material=1, source="heuristic"),
        trends(flags={"repeated_slip": True, "risk_accelerating": True, "chronic": True}),
    )
    assert maxed["priority"] == 100

    floored = decide(
        finding(severity=5, confidence=50, is_material=1),
        trends(),
    )
    assert floored["action"] == ACTION_ESCALATE
    assert floored["priority"] == ESCALATE_PRIORITY_FLOOR


# -- degrading quietly ------------------------------------------------------


def test_no_trends_at_all_is_a_first_check():
    decision = decide(finding(severity=78, confidence=55))

    assert decision["action"] == ACTION_ESCALATE
    assert decision["reason_code"] == "HIGH_STAKES_LOW_CONFIDENCE"


def test_missing_scores_do_not_crash():
    decision = decide({"risk_domain": "logistics", "source": "agent"}, {})

    assert decision["action"] in ACTION_TO_STATUS
    assert decision["reason_code"]
    assert 0 <= decision["priority"] <= 100


def test_explicit_human_reviews_argument_wins():
    """Callers can pass reviews separately from the trend dict."""
    decision = decide(
        finding(severity=55, confidence=60, is_material=1),
        trends(),
        human_reviews=[override_review(severity=60)],
    )
    assert decision["reason_code"] == "HUMAN_ALREADY_DECIDED"


# -- a risk somebody already confirmed --------------------------------------


def approval(severity=60, created_at="2026-07-09 09:00:00"):
    return override_review(severity=severity, created_at=created_at, decision="approved",
                           corrected_is_material=None)


def test_a_confirmed_risk_that_is_no_worse_is_not_raised_again():
    decision = decide(
        finding(severity=62, confidence=60, is_material=1), trends(reviews=[approval(60)]))
    assert decision["action"] == ACTION_INFORM
    assert decision["reason_code"] == "HUMAN_ACKNOWLEDGED"


def test_a_confirmed_risk_that_got_worse_is_raised_again():
    decision = decide(
        finding(severity=75, confidence=60, is_material=1), trends(reviews=[approval(60)]))
    assert decision["action"] == ACTION_ESCALATE


def test_a_confirmed_risk_is_raised_again_after_a_new_slip():
    decision = decide(
        finding(severity=60, confidence=60, is_material=1),
        trends(reviews=[approval(60)], slips=[{"date": "2026-07-20 06:00:00"}]))
    assert decision["action"] == ACTION_ESCALATE


def test_urgent_escalations_keep_their_order():
    flags = {"repeated_slip": True, "risk_accelerating": True, "chronic": True}
    scores = [
        decide(finding(severity=s, confidence=60, is_material=1), trends(flags=flags))["priority"]
        for s in (65, 80, 95)
    ]
    assert scores == sorted(set(scores)) and scores[-1] <= 100
