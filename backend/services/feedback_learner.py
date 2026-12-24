"""Turns human corrections into a bounded, explainable adjustment profile.

This is the closest thing Keel has to learning, and it is deliberately not
learning in the statistical sense. It is a memory of corrections: when a
person repeatedly tells the system that tariff risk on a given shipment does
not matter, the system remembers that and raises the bar for tariff findings
on that shipment - by a capped amount, citing the exact feedback rows, in one
sentence a person can read and argue with.

Three properties hold by construction:

  BOUNDED       Confidence deltas are clamped to
                [MAX_NEGATIVE_CONFIDENCE_DELTA, MAX_POSITIVE_CONFIDENCE_DELTA].
                No amount of feedback can push further.

  REVERSIBLE    The profile is derived on read from human_feedback rows.
                Delete the rows and the profile returns to neutral. Nothing
                is baked into a model or cached.

  EXPLAINABLE   Every profile names the feedback ids it rests on and states
                its reasoning in a sentence.

And one guardrail that outranks all of it: a suppression stance is VOID the
moment new evidence appears - a severity above the level a human last signed
off on, or a fresh schedule slip. The system never learns its way into
ignoring a genuinely new material risk. The profile carries the baseline for
that check; EscalationPolicy enforces it.
"""

import logging
from typing import Any, Dict, List, Optional

from repositories import FeedbackRepo, FindingsRepo

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# BANDS - every number the learner depends on, in one tunable block.
# ---------------------------------------------------------------------------

# Corrections of the same domain needed before the stance hardens from a
# one-off "downweight" into a persistent "suppress unless new evidence".
SUPPRESSION_MIN_CORRECTIONS = 2

# Approvals of the same domain needed before the system trusts it more.
TRUST_MIN_APPROVALS = 2

# Confidence points removed per correction (override-as-not-material, dismiss).
CONFIDENCE_DELTA_PER_CORRECTION = -8

# Confidence points added per approval. Smaller than the correction step:
# being right before is weaker evidence than being wrong before.
CONFIDENCE_DELTA_PER_APPROVAL = 3

# Hard floor on the negative adjustment, however much feedback accumulates.
MAX_NEGATIVE_CONFIDENCE_DELTA = -20

# Hard ceiling on the positive adjustment. Low on purpose: approvals must not
# be able to lift a mid-confidence finding over the policy's CONFIDENCE_HIGH
# band on their own.
MAX_POSITIVE_CONFIDENCE_DELTA = 10

# When a domain has both corrections and approvals, the net adjustment is
# clamped tighter still - mixed signals are weak signals.
MIXED_SIGNAL_DELTA_FLOOR = -10

# ---------------------------------------------------------------------------

# The stance vocabulary and the guardrail live with the policy that enforces
# them; the learner only produces values in those terms.
from services.escalation_policy import (  # noqa: E402
    STANCE_DOWNWEIGHT,
    STANCE_NEUTRAL,
    STANCE_SUPPRESS,
    STANCE_TRUST_MORE,
    STANCES,
    suppression_is_void,
)

# Decisions that mean "you were wrong to raise this".
CORRECTION_DECISIONS = ("overridden", "dismissed")


def _is_correction(row: Dict[str, Any]) -> bool:
    """True when a feedback row is a correction rather than a confirmation.

    An override only counts as a correction when the human actually flipped
    materiality to 0; an override that left materiality alone is a note, not a
    reversal.
    """
    decision = row.get("decision")
    if decision == "dismissed":
        return True
    return decision == "overridden" and row.get("corrected_is_material") == 0


def neutral_profile(shipment_id: str, domain: str) -> Dict[str, Any]:
    """The profile for a domain nobody has corrected or confirmed."""
    return {
        "shipment_id": str(shipment_id),
        "domain": domain,
        "dispositions": {"overridden": 0, "dismissed": 0, "approved": 0},
        "correction_count": 0,
        "approval_count": 0,
        "suggested_confidence_delta": 0,
        "suggested_stance": STANCE_NEUTRAL,
        "evidence": [],
        "rationale": "No human feedback on record for this domain, so nothing is adjusted.",
        "baseline_severity": None,
        "since": None,
    }


def _clamp(value: int, low: int, high: int) -> int:
    """Keeps a delta inside its bounds."""
    return max(low, min(high, value))


class FeedbackLearner:
    """Derives per-(shipment, domain) adjustment profiles from feedback."""

    def __init__(self, connection_string: str = None):
        """Args:
            connection_string: SQLite path handed to the repositories.
        """
        self.connection_string = connection_string
        self.feedback = FeedbackRepo(connection_string)
        self.findings = FindingsRepo(connection_string)

    # -- profiles -----------------------------------------------------------

    def profile(self, shipment_id: str, domain: str) -> Dict[str, Any]:
        """Returns the adjustment profile for one shipment and risk domain.

        Never raises: any failure degrades to the neutral profile, which
        changes nothing downstream.
        """
        shipment_id = str(shipment_id)
        try:
            rows = self.feedback.list_with_findings(shipment_id, domain)
        except Exception as e:
            logger.exception(f"Error reading feedback for {shipment_id}/{domain}: {e}")
            return neutral_profile(shipment_id, domain)

        return self._build(shipment_id, domain, rows)

    def profiles_for_shipment(self, shipment_id: str) -> List[Dict[str, Any]]:
        """Returns every non-neutral profile for one shipment."""
        shipment_id = str(shipment_id)
        try:
            rows = self.feedback.list_with_findings(shipment_id)
        except Exception as e:
            logger.exception(f"Error reading feedback for {shipment_id}: {e}")
            return []

        by_domain: Dict[str, List[Dict[str, Any]]] = {}
        for row in rows:
            by_domain.setdefault(row["risk_domain"], []).append(row)

        profiles = [
            self._build(shipment_id, domain, domain_rows)
            for domain, domain_rows in sorted(by_domain.items())
        ]
        return [p for p in profiles if p["suggested_stance"] != STANCE_NEUTRAL]

    def active_profiles(self) -> List[Dict[str, Any]]:
        """Returns every non-neutral profile across all shipments.

        This is "what the system has learned so far", ordered so the strongest
        stances come first.
        """
        try:
            rows = self.feedback.list_with_findings()
        except Exception as e:
            logger.exception(f"Error reading feedback: {e}")
            return []

        grouped: Dict[tuple, List[Dict[str, Any]]] = {}
        for row in rows:
            grouped.setdefault((row["shipment_id"], row["risk_domain"]), []).append(row)

        profiles = []
        for (shipment_id, domain), domain_rows in grouped.items():
            profile = self._build(shipment_id, domain, domain_rows)
            if profile["suggested_stance"] != STANCE_NEUTRAL:
                profiles.append(profile)

        stance_rank = {
            STANCE_SUPPRESS: 0, STANCE_DOWNWEIGHT: 1,
            STANCE_TRUST_MORE: 2, STANCE_NEUTRAL: 3,
        }
        profiles.sort(key=lambda p: (
            stance_rank[p["suggested_stance"]], p["shipment_id"], p["domain"]
        ))
        return profiles

    # -- internals ----------------------------------------------------------

    def _build(
        self,
        shipment_id: str,
        domain: str,
        rows: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """Applies the rules to one domain's feedback rows."""
        if not rows:
            return neutral_profile(shipment_id, domain)

        dispositions = {"overridden": 0, "dismissed": 0, "approved": 0}
        for row in rows:
            decision = row.get("decision")
            if decision in dispositions:
                dispositions[decision] += 1

        corrections = [r for r in rows if _is_correction(r)]
        approvals = [r for r in rows if r.get("decision") == "approved"]

        # The guardrail baseline: the severity a human last signed off on when
        # they corrected this domain, and when they did it.
        last_correction = corrections[-1] if corrections else None
        baseline_severity = (
            int(last_correction.get("severity") or 0) if last_correction else None
        )
        since = last_correction.get("created_at") if last_correction else None

        profile = {
            "shipment_id": shipment_id,
            "domain": domain,
            "dispositions": dispositions,
            "correction_count": len(corrections),
            "approval_count": len(approvals),
            "evidence": [r["feedback_id"] for r in rows],
            "baseline_severity": baseline_severity,
            "since": since,
        }

        stance, delta, rationale = self._decide_stance(
            domain, corrections, approvals, baseline_severity
        )
        profile["suggested_stance"] = stance
        profile["suggested_confidence_delta"] = delta
        profile["rationale"] = rationale
        return profile

    def _decide_stance(
        self,
        domain: str,
        corrections: List[Dict[str, Any]],
        approvals: List[Dict[str, Any]],
        baseline_severity: Optional[int],
    ):
        """The rule table. Returns (stance, delta, rationale)."""
        correction_count = len(corrections)
        approval_count = len(approvals)

        # Mixed signals first: a domain a human has both corrected and
        # confirmed is genuinely ambiguous, so nudge gently either way.
        if correction_count and approval_count:
            delta = _clamp(
                correction_count * CONFIDENCE_DELTA_PER_CORRECTION
                + approval_count * CONFIDENCE_DELTA_PER_APPROVAL,
                MIXED_SIGNAL_DELTA_FLOOR,
                MAX_POSITIVE_CONFIDENCE_DELTA,
            )
            return (
                STANCE_DOWNWEIGHT,
                delta,
                (
                    f"Humans have both corrected ({correction_count}) and confirmed "
                    f"({approval_count}) {domain} findings on this shipment, so the signal "
                    f"is mixed and {domain} judgments are nudged by {delta} points rather "
                    f"than suppressed."
                ),
            )

        if correction_count >= SUPPRESSION_MIN_CORRECTIONS:
            delta = _clamp(
                correction_count * CONFIDENCE_DELTA_PER_CORRECTION,
                MAX_NEGATIVE_CONFIDENCE_DELTA,
                0,
            )
            return (
                STANCE_SUPPRESS,
                delta,
                (
                    f"A human has set aside {domain} risk on this shipment "
                    f"{correction_count} times, so {domain} findings start "
                    f"{abs(delta)} points lower and are held back unless severity rises "
                    f"above {baseline_severity} or the schedule slips again."
                ),
            )

        if correction_count == 1:
            delta = _clamp(
                CONFIDENCE_DELTA_PER_CORRECTION, MAX_NEGATIVE_CONFIDENCE_DELTA, 0
            )
            return (
                STANCE_DOWNWEIGHT,
                delta,
                (
                    f"A human set aside a {domain} finding on this shipment once, so "
                    f"borderline {domain} findings are reported rather than escalated "
                    f"until the picture changes."
                ),
            )

        if approval_count >= TRUST_MIN_APPROVALS:
            delta = _clamp(
                approval_count * CONFIDENCE_DELTA_PER_APPROVAL,
                0,
                MAX_POSITIVE_CONFIDENCE_DELTA,
            )
            return (
                STANCE_TRUST_MORE,
                delta,
                (
                    f"A human has confirmed {domain} escalations on this shipment "
                    f"{approval_count} times, so {domain} judgments here carry "
                    f"{delta} points more confidence."
                ),
            )

        if approval_count == 1:
            return (
                STANCE_NEUTRAL,
                0,
                (
                    f"One {domain} escalation has been confirmed on this shipment, which "
                    f"is not yet a pattern, so nothing is adjusted."
                ),
            )

        return (
            STANCE_NEUTRAL,
            0,
            f"No actionable {domain} feedback on this shipment, so nothing is adjusted.",
        )


# `suppression_is_void` is re-exported above from escalation_policy: the
# guardrail is enforced by the policy, and tests and callers can reach it
# from either module.
__all__ = [
    "FeedbackLearner",
    "neutral_profile",
    "suppression_is_void",
    "STANCE_SUPPRESS",
    "STANCE_DOWNWEIGHT",
    "STANCE_NEUTRAL",
    "STANCE_TRUST_MORE",
    "STANCES",
]
