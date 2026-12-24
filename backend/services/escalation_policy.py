"""The escalation decision policy.

One pure function - `decide()` - answers a single question about a finding:
does a human need to look at this?

The principle behind every branch: escalate when a human's judgment would
actually change the outcome. That means high stakes AND genuine uncertainty.
A confident read on a small risk needs no one. A confident read on a big risk
that is stable and already known needs logging, not an interruption. But a big
risk the agent is unsure about, or one whose trajectory is worsening, is
exactly where human judgment earns its keep.

The function is pure: it takes the finding, the shipment's trend picture and
the human reviews on record, and returns a decision. No database access, no
I/O, no hidden state - so it can be unit-tested branch by branch.

BRANCH ORDER (first match wins; most specific cause first):

    0. Repeated corrections of this domain      -> FEEDBACK_SUPPRESSED
       ... but new evidence voids that first (see suppression_is_void)
    1. A human already decided this domain      -> HUMAN_ALREADY_DECIDED
       ... unless there is new evidence         -> NEW_EVIDENCE_AFTER_OVERRIDE
    1b. A human confirmed it and it is no worse -> HUMAN_ACKNOWLEDGED
    2. High stakes, but the numbers are guessed -> HEURISTIC_UNCERTAIN
    3. Material, at a new peak, accelerating    -> RECURRING_ACCELERATING
    3b. Learned downweight, borderline finding   -> FEEDBACK_DOWNWEIGHTED
    4. High stakes and confidence is not high   -> HIGH_STAKES_LOW_CONFIDENCE
    5. Low stakes, high confidence, immaterial  -> CONFIDENT_LOW_RISK
    6. Material, seen before, stable or falling -> STABLE_KNOWN_RISK
       ... material for the first time here     -> NEW_MATERIAL_RISK
    7. Confident read, moderate severity        -> CONFIDENT_MODERATE_RISK
    8. Anything left over                       -> LOW_CONFIDENCE_LOW_STAKES

Every branch returns a reason_code and a one-sentence rationale. There is no
silent fall-through.
"""

from typing import Any, Dict, List, Optional

# ---------------------------------------------------------------------------
# BANDS - every number the policy depends on, in one tunable block.
# ---------------------------------------------------------------------------

# At or above this severity a finding is high-stakes on its own merits.
SEVERITY_HIGH = 60

# At or below this severity a finding is low-stakes: worth recording, not
# worth a person's attention on its own.
SEVERITY_LOW = 30

# At or above this confidence the agent is sure enough that a human adds
# nothing - we act on the agent's read.
CONFIDENCE_HIGH = 75

# Within this many severity points of the domain's historical peak counts as
# "at or near a new peak" for the accelerating-trend branch.
NEAR_PEAK_MARGIN = 5

# A confirmed risk has to get worse by more than this before the person who
# confirmed it is asked again.
ACKNOWLEDGED_MARGIN = 5

# A heuristic finding's severity/confidence are inferred from keywords rather
# than judged, so its confidence is capped at this value however high it
# claims to be. Below CONFIDENCE_HIGH by design: we are guessing.
HEURISTIC_CONFIDENCE_CEILING = 60

# --- priority scoring (0-100, orders the human's queue) --------------------

# Escalations never sort below informational items: escalate is floored here,
# inform is capped one point lower.
ESCALATE_PRIORITY_FLOOR = 50
INFORM_PRIORITY_CEILING = 49

# Priority starts at the finding's severity. Each boost then closes this
# percentage of the gap between the severity and 100.
PRIORITY_MATERIAL_BOOST = 15        # it actually threatens this delivery
PRIORITY_REPEATED_SLIP_BOOST = 10   # the date has moved more than once
PRIORITY_ACCELERATING_BOOST = 10    # severity is at a new peak and climbing
PRIORITY_UNCERTAINTY_BOOST = 10     # the agent is unsure, so a human decides
PRIORITY_CHRONIC_BOOST = 5          # this shipment keeps coming back

# ---------------------------------------------------------------------------

ACTION_AUTO_RESOLVE = "auto_resolve"
ACTION_INFORM = "inform"
ACTION_ESCALATE = "escalate"

# Finding status stored for each action. auto_resolve means the system closed
# it out without a human; inform means recorded for the report only.
ACTION_TO_STATUS = {
    ACTION_AUTO_RESOLVE: "auto_resolved",
    ACTION_INFORM: "informational",
    ACTION_ESCALATE: "escalated",
}

# Decisions a human can record that mean "stop raising this".
_SETTLED_DECISIONS = ("overridden", "dismissed")

# --- learned adjustments ---------------------------------------------------
# The vocabulary of stances this policy accepts. FeedbackLearner produces
# profiles in these terms; the policy defines them, so it stays free of any
# dependency on the learner or the database.

STANCE_SUPPRESS = "suppress_unless_new_evidence"   # hold back unless something new
STANCE_DOWNWEIGHT = "downweight"                   # raise the bar, do not silence
STANCE_NEUTRAL = "neutral"                         # no learned adjustment
STANCE_TRUST_MORE = "trust_more"                   # a little more confidence

STANCES = (STANCE_SUPPRESS, STANCE_DOWNWEIGHT, STANCE_NEUTRAL, STANCE_TRUST_MORE)


def suppression_is_void(
    profile: Optional[Dict[str, Any]],
    severity: int,
    trends: Optional[Dict[str, Any]] = None,
) -> bool:
    """True when new evidence overrides a learned suppression.

    New evidence is a severity above the level the human last accepted, or a
    schedule slip recorded after they accepted it. This is checked before any
    suppression takes effect: no amount of feedback can teach the system to
    ignore a genuinely new material risk.
    """
    if not profile:
        return False

    baseline = profile.get("baseline_severity")
    if baseline is not None and _as_int(severity) > _as_int(baseline):
        return True

    since = profile.get("since")
    if not since:
        return False

    return any(
        (slip.get("date") or "") > since
        for slip in ((trends or {}).get("slip_events") or [])
    )


def _as_int(value: Any, default: int = 0) -> int:
    """Coerces a possibly-missing score into an int."""
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return default


def effective_confidence(finding: Dict[str, Any]) -> int:
    """Returns the confidence the policy will actually trust.

    A heuristic finding's numbers were inferred from keywords, so its
    confidence is capped at HEURISTIC_CONFIDENCE_CEILING no matter what it
    claims.
    """
    confidence = _as_int(finding.get("confidence"))
    if finding.get("source") == "heuristic":
        return min(confidence, HEURISTIC_CONFIDENCE_CEILING)
    return confidence


def _prior_settlement(
    risk_domain: str,
    human_reviews: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Returns the most recent human decision closing out this domain.

    Only decisions that mean "not material / stop raising it" count: an
    override that corrected is_material to 0, or an outright dismissal.
    """
    settled = [
        r for r in (human_reviews or [])
        if r.get("risk_domain") == risk_domain
        and r.get("decision") in _SETTLED_DECISIONS
        and (r.get("decision") == "dismissed" or r.get("corrected_is_material") == 0)
    ]
    if not settled:
        return None
    return sorted(settled, key=lambda r: (r.get("created_at") or "", r.get("finding_id") or 0))[-1]


def _acknowledgement(
    risk_domain: str,
    human_reviews: List[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """Returns the newest review of this domain if it confirmed the risk."""
    reviews = [r for r in (human_reviews or []) if r.get("risk_domain") == risk_domain]
    if not reviews:
        return None
    newest = max(reviews, key=lambda r: (r.get("created_at") or "", r.get("finding_id") or 0))
    return newest if newest.get("decision") == "approved" else None


def _has_new_evidence(
    severity: int,
    settlement: Dict[str, Any],
    trends: Dict[str, Any],
) -> bool:
    """True when something changed since a human closed this domain out.

    New evidence is either a worse severity than at the time of the decision,
    or a schedule slip recorded after it.
    """
    if severity > _as_int(settlement.get("severity")):
        return True

    decided_at = settlement.get("created_at") or ""
    return any(
        (slip.get("date") or "") > decided_at
        for slip in (trends.get("slip_events") or [])
    )


def _priority(
    action: str,
    severity: int,
    is_material: bool,
    flags: Dict[str, Any],
    confident: bool,
) -> int:
    """Scores queue urgency: severity raised by explainable boosts.

    Escalations are floored at ESCALATE_PRIORITY_FLOOR and informational items
    capped at INFORM_PRIORITY_CEILING, so an FYI can never outrank a decision
    a human owes. Auto-resolved findings sit at 0 - they are off the queue.
    """
    if action == ACTION_AUTO_RESOLVE:
        return 0

    boost = 0
    if is_material:
        boost += PRIORITY_MATERIAL_BOOST
    if flags.get("repeated_slip"):
        boost += PRIORITY_REPEATED_SLIP_BOOST
    if flags.get("risk_accelerating"):
        boost += PRIORITY_ACCELERATING_BOOST
    if flags.get("chronic"):
        boost += PRIORITY_CHRONIC_BOOST
    if not confident:
        boost += PRIORITY_UNCERTAINTY_BOOST
    # Each boost claims a share of the headroom left above the severity, so
    # urgent findings stay ordered instead of all piling up at 100.
    score = round(severity + (100 - severity) * boost / 100)

    if action == ACTION_ESCALATE:
        return max(ESCALATE_PRIORITY_FLOOR, min(100, score))
    return max(0, min(INFORM_PRIORITY_CEILING, score))


def _decision(
    action: str,
    reason_code: str,
    rationale: str,
    severity: int,
    is_material: bool,
    flags: Dict[str, Any],
    confident: bool,
    inputs: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Assembles the typed decision dict.

    `inputs` carries what the policy actually read - it changes no outcome,
    it exists so the reasoning trace can show its working.
    """
    return {
        "action": action,
        "reason_code": reason_code,
        "rationale": rationale,
        "priority": _priority(action, severity, is_material, flags, confident),
        "status": ACTION_TO_STATUS[action],
        "inputs": inputs or {},
    }


def decide(
    finding: Dict[str, Any],
    trends: Optional[Dict[str, Any]] = None,
    human_reviews: Optional[List[Dict[str, Any]]] = None,
    adjustment_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Decides whether a finding needs a human.

    Args:
        finding: The judgment being recorded - risk_domain, severity,
            confidence, is_material and source (agent or heuristic).
        trends: TrendAnalyzer.analyze() output for this shipment. An empty
            dict or None is fine: the shipment is simply treated as having no
            history, which is the correct reading of a first check.
        human_reviews: Decisions already recorded against this shipment.
            Defaults to trends["human_reviews"] when not passed explicitly.
        adjustment_profile: FeedbackLearner profile for this shipment and
            domain. Shifts an EFFECTIVE confidence and can hold a finding back,
            within the learner's caps. None means no learned adjustment.

    Returns:
        {action, reason_code, rationale, priority, status, inputs}
    """
    trends = trends or {}
    if human_reviews is None:
        human_reviews = trends.get("human_reviews") or []

    risk_domain = finding.get("risk_domain") or "unknown"
    severity = _as_int(finding.get("severity"))
    reported_confidence = _as_int(finding.get("confidence"))
    is_material = bool(finding.get("is_material"))
    is_heuristic = finding.get("source") == "heuristic"

    # Reported confidence is never mutated. The learned delta produces a
    # separate effective confidence, and both stay visible in `inputs`.
    base_confidence = effective_confidence(finding)
    feedback_delta = _as_int((adjustment_profile or {}).get("suggested_confidence_delta"))
    feedback_stance = (adjustment_profile or {}).get("suggested_stance")
    confidence = max(0, min(100, base_confidence + feedback_delta))

    flags = trends.get("flags") or {}
    domains = trends.get("domains") or {}
    domain = domains.get(risk_domain) or {}

    confident = confidence >= CONFIDENCE_HIGH

    # What makes a finding high-stakes. Note that the shipment-level trend
    # flags only lift a finding that already carries some weight: a severity-18
    # note does not become consequential just because the shipment it belongs
    # to has slipped before. Chronic is deliberately absent - appearing in
    # many runs raises queue priority, it does not make any one finding matter.
    worsening_shipment = bool(flags.get("repeated_slip")) or bool(flags.get("risk_accelerating"))
    high_stakes = (
        severity >= SEVERITY_HIGH
        or is_material
        or (severity > SEVERITY_LOW and worsening_shipment)
    )

    settlement = _prior_settlement(risk_domain, human_reviews)

    # What the policy read, recorded for the reasoning trace. This is
    # descriptive only - nothing below branches on it.
    # New evidence outranks anything the system has learned from feedback.
    new_evidence_vs_feedback = suppression_is_void(adjustment_profile, severity, trends)

    inputs = {
        "severity": severity,
        "reported_confidence": reported_confidence,
        "effective_confidence": confidence,
        "confidence_before_feedback": base_confidence,
        "feedback_delta": feedback_delta,
        "feedback_stance": feedback_stance,
        "feedback_evidence": list((adjustment_profile or {}).get("evidence") or []),
        "feedback_baseline_severity": (adjustment_profile or {}).get("baseline_severity"),
        "feedback_guardrail_tripped": new_evidence_vs_feedback,
        "is_material": is_material,
        "source": finding.get("source"),
        "high_stakes": high_stakes,
        "confident": confident,
        "flags": dict(flags),
        "domain_peak_severity": _as_int(domain.get("peak_severity")),
        "domain_checks": _as_int(domain.get("checks")),
        "prior_human_review": (
            f"{settlement.get('decision')} at severity {_as_int(settlement.get('severity'))} "
            f"on {(settlement.get('created_at') or '')[:10]}"
            if settlement else None
        ),
        "stakes_phrase": None,
    }

    # 0. A learned suppression, from repeated corrections of this domain. It
    #    is checked before everything else because it is the strongest thing
    #    feedback can do - and voided first if new evidence has landed.
    if feedback_stance == STANCE_SUPPRESS and not new_evidence_vs_feedback:
        corrections = (adjustment_profile or {}).get("correction_count", 0)
        return _decision(
            ACTION_AUTO_RESOLVE,
            "FEEDBACK_SUPPRESSED",
            (
                f"A human has set aside {risk_domain} risk on this shipment {corrections} "
                f"times and nothing new has appeared (severity {severity} is not above the "
                f"{(adjustment_profile or {}).get('baseline_severity')} they last accepted), "
                f"so it is closed without asking again."
            ),
            severity, is_material, flags, confident, inputs,
        )

    # 1. A human has already ruled on this domain. Respect it unless the
    #    situation actually moved.
    if settlement:
        if _has_new_evidence(severity, settlement, trends):
            return _decision(
                ACTION_ESCALATE,
                "NEW_EVIDENCE_AFTER_OVERRIDE",
                (
                    f"A human previously set this {risk_domain} risk aside at severity "
                    f"{_as_int(settlement.get('severity'))}, but it is now severity "
                    f"{severity} or has slipped again, so the earlier call no longer holds."
                ),
                severity, is_material, flags, confident, inputs,
            )
        return _decision(
            ACTION_AUTO_RESOLVE,
            "HUMAN_ALREADY_DECIDED",
            (
                f"A human already ruled this {risk_domain} risk not material and nothing "
                f"has worsened since, so it is closed without asking again."
            ),
            severity, is_material, flags, confident, inputs,
        )

    # 1b. A human already confirmed this risk. They know; asking again every
    #     pass teaches people to ignore the queue.
    acknowledged = _acknowledgement(risk_domain, human_reviews)
    if acknowledged:
        accepted = _as_int(acknowledged.get("severity"))
        slipped = any(
            (slip.get("date") or "") > (acknowledged.get("created_at") or "")
            for slip in (trends.get("slip_events") or [])
        )
        if severity <= accepted + ACKNOWLEDGED_MARGIN and not slipped:
            return _decision(
                ACTION_INFORM,
                "HUMAN_ACKNOWLEDGED",
                (
                    f"A human confirmed this {risk_domain} risk at severity {accepted} and it "
                    f"is no worse now (severity {severity}), so it stays on the report without "
                    f"asking again."
                ),
                severity, is_material, flags, confident, inputs,
            )

    # 2. High stakes on numbers we inferred rather than judged - ask, because
    #    we are guessing about something that matters.
    if high_stakes and is_heuristic:
        return _decision(
            ACTION_ESCALATE,
            "HEURISTIC_UNCERTAIN",
            (
                f"This {risk_domain} finding looks high-stakes but its severity was inferred "
                f"from the agent's wording rather than judged, so a human should confirm it."
            ),
            severity, is_material, flags, confident, inputs,
        )

    # 3. Material and at a new peak on a worsening trend - trajectory beats a
    #    single confident read.
    accelerating = (
        risk_domain in (trends.get("accelerating_domains") or [])
        or bool(flags.get("risk_accelerating"))
    )
    near_peak = severity >= _as_int(domain.get("peak_severity")) - NEAR_PEAK_MARGIN
    if is_material and accelerating and near_peak:
        path = " -> ".join(str(s) for s in (domain.get("severities") or [])) or "no prior checks"
        return _decision(
            ACTION_ESCALATE,
            "RECURRING_ACCELERATING",
            (
                f"This {risk_domain} risk is material, at its worst recorded level "
                f"(severity {severity}; prior path {path}) and still climbing, so the "
                f"trend needs a decision even though the agent is fairly sure."
            ),
            severity, is_material, flags, confident, inputs,
        )

    # 3b. A learned downweight raises the bar for this domain: a borderline
    #     finding gets reported instead of interrupting someone. It can only
    #     ever hold back a finding that is neither material nor high-severity
    #     on its own, and never one carrying new evidence.
    if (
        feedback_stance in (STANCE_DOWNWEIGHT, STANCE_SUPPRESS)
        and high_stakes
        and not confident
        and not is_material
        and severity < SEVERITY_HIGH
        and not new_evidence_vs_feedback
    ):
        return _decision(
            ACTION_INFORM,
            "FEEDBACK_DOWNWEIGHTED",
            (
                f"A human has corrected {risk_domain} findings on this shipment before, so "
                f"this borderline one (severity {severity}, confidence {confidence} after a "
                f"{feedback_delta}-point feedback adjustment) is reported rather than "
                f"escalated."
            ),
            severity, is_material, flags, confident, inputs,
        )

    # 4. The money case: it matters and the agent is not sure.
    if high_stakes and not confident:
        if is_material:
            stakes = f"it is material to this delivery at severity {severity}"
        elif severity >= SEVERITY_HIGH:
            stakes = f"severity {severity} is high on its own"
        else:
            stakes = (
                f"severity {severity} lands on a shipment that is already "
                f"{'slipping repeatedly' if flags.get('repeated_slip') else 'accelerating'}"
            )
        inputs["stakes_phrase"] = stakes
        return _decision(
            ACTION_ESCALATE,
            "HIGH_STAKES_LOW_CONFIDENCE",
            (
                f"This {risk_domain} risk is consequential ({stakes}) but confidence is "
                f"only {confidence}, so a human's judgment changes the outcome."
            ),
            severity, is_material, flags, confident, inputs,
        )

    # 5. Small, certain and immaterial - the system can close it.
    if severity <= SEVERITY_LOW and confident and not is_material:
        return _decision(
            ACTION_AUTO_RESOLVE,
            "CONFIDENT_LOW_RISK",
            (
                f"Severity {severity} at confidence {confidence} and not material to this "
                f"delivery, so it is resolved automatically."
            ),
            severity, is_material, flags, confident, inputs,
        )

    # 6. Material. If we have seen this domain before and it is not getting
    #    worse, report it. If this is the first time it has come back
    #    material, a human should see it once.
    if is_material:
        seen_before = len(domain.get("severities") or []) >= 1
        if seen_before:
            peak = _as_int(domain.get("peak_severity"))
            return _decision(
                ACTION_INFORM,
                "STABLE_KNOWN_RISK",
                (
                    f"This {risk_domain} risk is material at severity {severity}, below "
                    f"the {peak} already recorded for this shipment, so it is reported "
                    f"rather than escalated."
                ),
                severity, is_material, flags, confident, inputs,
            )
        return _decision(
            ACTION_ESCALATE,
            "NEW_MATERIAL_RISK",
            (
                f"This is the first {risk_domain} finding on this shipment to come back "
                f"material (severity {severity}), so a human should see it once before "
                f"it becomes routine."
            ),
            severity, is_material, flags, confident, inputs,
        )

    # 7. A confident read on something mid-range.
    if confident:
        return _decision(
            ACTION_INFORM,
            "CONFIDENT_MODERATE_RISK",
            (
                f"Severity {severity} at confidence {confidence} is worth reporting but does "
                f"not need a decision from anyone."
            ),
            severity, is_material, flags, confident, inputs,
        )

    # 8. Everything left: uncertain, but not about anything that matters yet.
    return _decision(
        ACTION_INFORM,
        "LOW_CONFIDENCE_LOW_STAKES",
        (
            f"Confidence is only {confidence}, but at severity {severity} and not material "
            f"the uncertainty does not warrant anyone's time yet."
        ),
        severity, is_material, flags, confident, inputs,
    )
