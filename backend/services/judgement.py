"""Applies the escalation policy to a judgment and explains the outcome.

A judgment is what a risk agent or the forecaster concluded about one shipment
in one domain. This module decides what happens to it (escalate, report or
close) and assembles the reasoning chain that is stored next to it.
"""

from typing import Any, Dict, List, Optional

from services.escalation_policy import decide
from services.reasoning_recorder import ORIGIN_AGENT, build_chain


def judge(
    finding: Dict[str, Any],
    trends: Optional[Dict[str, Any]] = None,
    profile: Optional[Dict[str, Any]] = None,
    evidence: Optional[List[Dict[str, Any]]] = None,
    why_material: Optional[str] = None,
    evidence_origin: str = ORIGIN_AGENT,
) -> Dict[str, Any]:
    """Returns the finding with its status, policy reason and reasoning steps.

    Args:
        finding: shipment_id, risk_domain, severity, confidence, is_material,
            verdict_text and source.
        trends: TrendAnalyzer output for the shipment.
        profile: What past human feedback taught Keel about this domain.
        evidence: Items with tool, source and snippet.
        evidence_origin: Who produced the evidence, the model or Keel itself.
    """
    decision = decide(finding, trends or {}, adjustment_profile=profile)
    return {
        **finding,
        "status": decision["status"],
        "escalation_reason": decision["reason_code"],
        "escalation_rationale": decision["rationale"],
        "escalation_priority": decision["priority"],
        "reasoning_steps": build_chain(
            finding, decision, trends,
            evidence=evidence,
            why_material=why_material,
            adjustment_profile=profile,
            evidence_origin=evidence_origin,
        ),
    }
