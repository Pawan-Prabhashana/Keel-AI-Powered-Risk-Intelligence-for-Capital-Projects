"""Assembles and persists the reasoning chain behind a finding.

Every finding gets an ordered trace explaining how Keel got there: why the
shipment was looked at, what tool was used, what evidence turned up, what the
history said, whether it is material, and what the escalation policy decided.

    rec = ReasoningRecorder(finding_id)
    rec.step(TRIAGE, "Promoted: 28 days behind plan.")
    rec.step(EVIDENCE, "Strike confirmed by two carrier advisories.",
             tool_used="WebSearchPlugin.search_web", origin=ORIGIN_AGENT)
    rec.flush(conn)

`flush` writes the whole chain in one transaction and assigns step_index in
append order. Steps are upserted on (finding_id, step_index), so re-running a
pass rewrites its trace rather than duplicating it.

Two rules the rest of the system depends on:

  * A trace is never empty and always ends in a DECISION step. Even a finding
    with no agent evidence gets a coherent chain synthesized from stored data.
  * Every step is labelled with its origin. A step Keel derived from its own
    data is origin="system" and must never be presented as something the agent
    went and found.
"""

import logging
from typing import Any, Dict, List, Optional

from repositories.reasoning_repo import ReasoningRepo

logger = logging.getLogger(__name__)

# --- stage vocabulary ------------------------------------------------------
# Small and fixed, so the UI can style and group on it. Listed in the order a
# chain normally runs.

TRIAGE = "triage"                    # why this shipment was looked at at all
TOOL_SELECTED = "tool_selected"      # which tool was reached for, and why
EVIDENCE = "evidence"                # what was found, with its source
TREND_READ = "trend_read"            # what the history says (TrendAnalyzer)
FEEDBACK = "feedback"                # what past human corrections changed here
MATERIALITY = "materiality"          # does this threaten THIS delivery
DECISION = "decision"                # the escalation policy outcome
CORRELATION = "correlation"          # this is part of a cross-shipment cluster

STAGES = (
    TRIAGE, TOOL_SELECTED, EVIDENCE, TREND_READ, FEEDBACK,
    MATERIALITY, DECISION, CORRELATION,
)

# Display order for a UI that wants to group rather than follow the chain.
STAGE_ORDER = {stage: i for i, stage in enumerate(STAGES)}

# --- origins ---------------------------------------------------------------

ORIGIN_AGENT = "agent"    # the model reported this
ORIGIN_SYSTEM = "system"  # Keel derived this from stored data

ORIGINS = (ORIGIN_AGENT, ORIGIN_SYSTEM)

# Keeps a single step readable in a prompt or a UI panel.
MAX_CONTENT_CHARS = 1200


def _clean(text: Any) -> str:
    """Normalises step content to a single trimmed string."""
    text = "" if text is None else str(text)
    text = " ".join(text.split())
    return text[:MAX_CONTENT_CHARS]


class ReasoningRecorder:
    """Builds an ordered reasoning chain, then writes it atomically."""

    def __init__(self, finding_id: Optional[int] = None):
        """Args:
            finding_id: The finding this chain explains. May be set later via
                `bind` when the finding is created after the chain is built.
        """
        self.finding_id = finding_id
        self.steps: List[Dict[str, Any]] = []

    def bind(self, finding_id: int) -> "ReasoningRecorder":
        """Attaches the chain to a finding id. Returns self for chaining."""
        self.finding_id = finding_id
        return self

    def step(
        self,
        stage: str,
        content: str,
        tool_used: Optional[str] = None,
        confidence_at_step: Optional[int] = None,
        origin: str = ORIGIN_SYSTEM,
    ) -> "ReasoningRecorder":
        """Appends one step. Returns self so calls can be chained.

        Args:
            stage: One of the STAGES constants.
            content: What happened at this step, in plain language.
            tool_used: The plugin or tool involved, if any.
            confidence_at_step: 0-100 confidence at this point in the chain.
            origin: ORIGIN_AGENT if the model reported it, ORIGIN_SYSTEM if
                Keel derived it.
        """
        if stage not in STAGES:
            raise ValueError(f"stage must be one of {STAGES}, got {stage!r}")
        if origin not in ORIGINS:
            raise ValueError(f"origin must be one of {ORIGINS}, got {origin!r}")

        content = _clean(content)
        if not content:
            # A step with nothing to say is worse than no step at all.
            return self

        self.steps.append({
            "stage": stage,
            "content": content,
            "tool_used": tool_used,
            "confidence_at_step": confidence_at_step,
            "origin": origin,
        })
        return self

    def extend(self, steps: Optional[List[Dict[str, Any]]]) -> "ReasoningRecorder":
        """Appends pre-built step dicts, keeping their order."""
        for step in steps or []:
            self.step(
                stage=step.get("stage"),
                content=step.get("content"),
                tool_used=step.get("tool_used"),
                confidence_at_step=step.get("confidence_at_step"),
                origin=step.get("origin", ORIGIN_SYSTEM),
            )
        return self

    def has_decision(self) -> bool:
        """True when the chain ends the way every chain must."""
        return any(s["stage"] == DECISION for s in self.steps)

    def __len__(self) -> int:
        return len(self.steps)

    def flush(self, conn=None, connection_string: str = None) -> int:
        """Writes the chain, assigning step_index in append order.

        Steps are upserted on (finding_id, step_index), so flushing the same
        chain twice leaves the same rows rather than duplicating them.

        Args:
            conn: An open connection to write through - pass the one that
                created the finding so the trace lands in the same transaction.
            connection_string: Used only when `conn` is not given.

        Returns:
            The number of steps written. 0 means nothing was written, which
            never raises: a missing trace must not break finding recording.
        """
        if not self.finding_id or not self.steps:
            return 0

        try:
            repo = ReasoningRepo(connection_string, conn=conn)
            for index, step in enumerate(self.steps):
                repo.upsert(
                    finding_id=self.finding_id,
                    step_index=index,
                    stage=step["stage"],
                    content=step["content"],
                    tool_used=step["tool_used"],
                    confidence_at_step=step["confidence_at_step"],
                    origin=step["origin"],
                )
            return len(self.steps)
        except Exception as e:
            logger.exception(f"Error writing reasoning trace for finding {self.finding_id}: {e}")
            return 0


# --- system-derived chain builders -----------------------------------------
# These turn data Keel already holds into honest trace steps. They never
# invent evidence: each one only restates something that is stored.


def trend_read_step(trends: Optional[Dict[str, Any]], risk_domain: str) -> Optional[Dict[str, Any]]:
    """Describes what the shipment's history said, or None if there is none."""
    trends = trends or {}
    if not trends.get("finding_count"):
        return None

    domain = (trends.get("domains") or {}).get(risk_domain) or {}
    parts = []

    if domain:
        path = " -> ".join(str(s) for s in (domain.get("severities") or []))
        parts.append(
            f"{domain.get('recurrence', 'new').upper()} {risk_domain}: "
            f"severity {domain.get('direction', 'flat')} ({path}) over "
            f"{domain.get('checks', 0)} prior check(s), peak {domain.get('peak_severity')}."
        )
    else:
        parts.append(f"No prior {risk_domain} findings for this shipment.")

    slips = trends.get("slip_events") or []
    if slips:
        moves = "; ".join(
            f"+{s['incremental_slip_days']}d on {(s.get('date') or '')[:10]}" for s in slips
        )
        total = trends.get("cumulative_slip_days", 0)
        parts.append(f"Schedule slips: {moves} ({total}d cumulative).")
    else:
        parts.append("No schedule slip recorded.")

    flags = trends.get("flags") or {}
    active = [name for name, value in flags.items() if value]
    parts.append(f"Flags: {', '.join(active) if active else 'none'}.")

    return {
        "stage": TREND_READ,
        "content": " ".join(parts),
        "tool_used": "TrendAnalyzer.analyze",
        "confidence_at_step": None,
        "origin": ORIGIN_SYSTEM,
    }


def feedback_step(
    profile: Optional[Dict[str, Any]],
    decision: Optional[Dict[str, Any]] = None,
) -> Optional[Dict[str, Any]]:
    """Names the human corrections that shifted this judgment.

    Returns None for a neutral profile - there is nothing to explain when
    feedback changed nothing.
    """
    profile = profile or {}
    stance = profile.get("suggested_stance")
    if not stance or stance == "neutral":
        return None

    dispositions = profile.get("dispositions") or {}
    counts = ", ".join(f"{n} {name}" for name, n in dispositions.items() if n)
    evidence = profile.get("evidence") or []
    delta = profile.get("suggested_confidence_delta", 0)

    inputs = (decision or {}).get("inputs") or {}
    parts = [
        f"Learned adjustment ({stance}): {profile.get('rationale')}",
        f"Based on human_feedback {evidence} ({counts}).",
    ]
    if delta:
        parts.append(
            f"Confidence adjusted {delta:+d} points, "
            f"{inputs.get('confidence_before_feedback')} -> "
            f"{inputs.get('effective_confidence')} "
            f"(reported {inputs.get('reported_confidence')} is unchanged)."
        )
    if inputs.get("feedback_guardrail_tripped"):
        parts.append(
            f"GUARDRAIL: new evidence outranks the adjustment - severity {inputs.get('severity')} "
            f"is above the {profile.get('baseline_severity')} last accepted, or the schedule "
            f"has slipped since, so the finding is not held back."
        )

    return {
        "stage": FEEDBACK,
        "content": " ".join(str(p) for p in parts),
        "tool_used": "FeedbackLearner.profile",
        "confidence_at_step": inputs.get("effective_confidence"),
        "origin": ORIGIN_SYSTEM,
    }


def materiality_step(
    finding: Dict[str, Any],
    trends: Optional[Dict[str, Any]] = None,
    why_material: Optional[str] = None,
    origin: str = ORIGIN_AGENT,
) -> Dict[str, Any]:
    """States the materiality call and what it rests on.

    When the agent supplied its own `why_material` line, that is used and the
    step is attributed to the agent. Otherwise the step restates the stored
    fields and stays system-derived.
    """
    is_material = bool(finding.get("is_material"))
    verdict = "MATERIAL" if is_material else "NOT MATERIAL"

    if why_material:
        return {
            "stage": MATERIALITY,
            "content": f"{verdict} to this delivery: {_clean(why_material)}",
            "tool_used": None,
            "confidence_at_step": finding.get("confidence"),
            "origin": origin,
        }

    latest_variance = (trends or {}).get("latest_variance_days")
    variance_note = (
        f" Schedule variance at this check: {latest_variance}d."
        if latest_variance is not None else ""
    )
    return {
        "stage": MATERIALITY,
        "content": (
            f"{verdict} to this delivery. Recorded severity {finding.get('severity')} "
            f"at confidence {finding.get('confidence')}, judged by the "
            f"{finding.get('source', 'agent')} path.{variance_note}"
        ),
        "tool_used": None,
        "confidence_at_step": finding.get("confidence"),
        "origin": ORIGIN_SYSTEM,
    }


def decision_step(decision: Dict[str, Any]) -> Dict[str, Any]:
    """Records the escalation outcome and the inputs the policy read."""
    inputs = decision.get("inputs") or {}

    detail = []
    if inputs:
        detail.append(
            f"Read: severity={inputs.get('severity')}, "
            f"confidence={inputs.get('effective_confidence')} "
            f"(reported {inputs.get('reported_confidence')}, "
            f"source {inputs.get('source')}), "
            f"material={'yes' if inputs.get('is_material') else 'no'}, "
            f"high_stakes={'yes' if inputs.get('high_stakes') else 'no'}."
        )
        flags = inputs.get("flags") or {}
        active = [name for name, value in flags.items() if value]
        detail.append(f"Trend flags: {', '.join(active) if active else 'none'};")
        detail.append(f"domain peak {inputs.get('domain_peak_severity')}.")
        prior = inputs.get("prior_human_review")
        detail.append(
            f"Prior human review: {prior}." if prior else "Prior human review: none."
        )
        if inputs.get("stakes_phrase"):
            detail.append(f"Stakes: {inputs['stakes_phrase']}.")

    return {
        "stage": DECISION,
        "content": (
            f"{decision.get('action', '').upper()} - {decision.get('reason_code')} "
            f"(priority {decision.get('priority')}). {decision.get('rationale')} "
            + " ".join(detail)
        ),
        "tool_used": "EscalationPolicy.decide",
        "confidence_at_step": inputs.get("effective_confidence"),
        "origin": ORIGIN_SYSTEM,
    }


def correlation_step(
    group: Dict[str, Any],
    base_priority: int,
    boost: int,
) -> Dict[str, Any]:
    """Records that a finding is part of a cross-shipment cluster.

    Written after the decision, because correlation never changes it: the
    step states the group, the priority bump and - explicitly - that the
    action is unchanged.
    """
    others = [s for s in (group.get("shipment_ids") or [])]
    effective = min(100, base_priority + boost)
    movement = (
        f"Queue priority raised {base_priority} -> {effective} (+{boost})"
        if effective > base_priority else
        f"Queue priority already at the {base_priority} ceiling, so the +{boost} "
        f"bump changes nothing"
    )
    return {
        "stage": CORRELATION,
        "content": (
            f"Part of a {group.get('shipment_count')}-shipment cluster: "
            f"{group.get('cause_label')} ({', '.join(others)}). "
            f"{group.get('headline')} "
            f"{movement} so the cluster surfaces together. The finding's action is "
            f"unchanged - correlation raises visibility only."
        ),
        "tool_used": "CorrelationEngine.analyze_run",
        "confidence_at_step": None,
        "origin": ORIGIN_SYSTEM,
    }


def fallback_evidence_step(finding: Dict[str, Any]) -> Dict[str, Any]:
    """The minimum EVIDENCE step, used when the agent reported none.

    It restates the agent's own verdict and says plainly that no structured
    evidence was supplied - it does not manufacture a source.
    """
    verdict = _clean(finding.get("verdict_text")) or "No verdict text was recorded."
    return {
        "stage": EVIDENCE,
        "content": (
            f"No structured evidence was supplied for this finding; "
            f"recorded verdict was: \"{verdict}\""
        ),
        "tool_used": None,
        "confidence_at_step": finding.get("confidence"),
        "origin": ORIGIN_SYSTEM,
    }


def agent_evidence_steps(
    evidence: Any,
    confidence: Optional[int] = None,
    origin: str = ORIGIN_AGENT,
) -> List[Dict[str, Any]]:
    """Converts an agent's optional `evidence` array into trace steps.

    Each entry may carry tool, source (url or publication) and snippet. A
    TOOL_SELECTED step is emitted for each distinct tool the agent names, then
    an EVIDENCE step per item. Anything unparseable is skipped rather than
    guessed at.
    """
    if not isinstance(evidence, list):
        return []

    steps = []
    tools_seen = []

    for item in evidence:
        if not isinstance(item, dict):
            continue

        tool = (item.get("tool") or "").strip() or None
        source = (item.get("source") or item.get("url") or item.get("title") or "").strip()
        snippet = _clean(item.get("snippet") or item.get("finding") or item.get("content"))
        if not snippet and not source:
            continue

        if tool and tool not in tools_seen:
            tools_seen.append(tool)
            steps.append({
                "stage": TOOL_SELECTED,
                "content": (
                    f"{'Agent' if origin == ORIGIN_AGENT else 'Keel'} used {tool} to "
                    f"gather evidence for this judgment."
                ),
                "tool_used": tool,
                "confidence_at_step": None,
                "origin": origin,
            })

        content = snippet or "(no snippet supplied)"
        if source:
            content = f"{content} [source: {source}]"
        steps.append({
            "stage": EVIDENCE,
            "content": content,
            "tool_used": tool,
            "confidence_at_step": confidence,
            "origin": origin,
        })

    return steps


def build_chain(
    finding: Dict[str, Any],
    decision: Dict[str, Any],
    trends: Optional[Dict[str, Any]] = None,
    evidence: Any = None,
    why_material: Optional[str] = None,
    adjustment_profile: Optional[Dict[str, Any]] = None,
    evidence_origin: str = ORIGIN_AGENT,
) -> List[Dict[str, Any]]:
    """Assembles the full system-side chain for one finding.

    Order: [TOOL_SELECTED, EVIDENCE]* -> TREND_READ -> [FEEDBACK] ->
    MATERIALITY -> DECISION. TRIAGE is prepended by the caller that knows why
    the shipment was promoted. FEEDBACK appears only when a learned adjustment
    actually applied.

    The chain is never empty and always ends in DECISION.
    """
    steps: List[Dict[str, Any]] = []

    evidence_steps = agent_evidence_steps(
        evidence, finding.get("confidence"), evidence_origin)
    steps.extend(evidence_steps or [fallback_evidence_step(finding)])

    trend_step = trend_read_step(trends, finding.get("risk_domain"))
    if trend_step:
        steps.append(trend_step)
    else:
        steps.append({
            "stage": TREND_READ,
            "content": (
                "No prior findings on record for this shipment, so there is no trend "
                "to weigh. This is a first check."
            ),
            "tool_used": "TrendAnalyzer.analyze",
            "confidence_at_step": None,
            "origin": ORIGIN_SYSTEM,
        })

    learned = feedback_step(adjustment_profile, decision)
    if learned:
        steps.append(learned)

    steps.append(materiality_step(finding, trends, why_material, evidence_origin))
    steps.append(decision_step(decision))
    return steps
