"""Turns a risk agent's chat output into finding rows.

The risk agents are asked (see agent_definitions) to close their response with
a fenced block:

    ```finding_json
    {"findings": [
      {"shipment_id": "123456", "severity": 72, "confidence": 80,
       "is_material": true, "verdict": "One sentence."}
    ]}
    ```

When that block is missing or malformed - an older prompt, a truncated
response, a model that ignored the instruction - `extract_findings` falls back
to a keyword heuristic so the memory path still records something for every
shipment in the pass.

A finding's status is not chosen here: `extract_findings` hands each parsed
judgment, together with the shipment's trend picture, to
`services.escalation_policy.decide`, and stores the action, reason code,
rationale and priority that come back. Findings the agent did not structure
are tagged `source: "heuristic"`, which the policy treats as inherently less
trustworthy.
"""

import json
import re
from typing import Any, Dict, List, Optional

from services.escalation_policy import decide
from services.memory_service import AGENT_RISK_DOMAINS
from services.reasoning_recorder import build_chain

_FINDING_BLOCK = re.compile(r"```finding_json\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)
_ANY_JSON_BLOCK = re.compile(r"```json\s*(.*?)\s*```", re.DOTALL | re.IGNORECASE)

# Fallback severity bands, keyed by the risk labels the agents already emit.
_HEURISTIC_BANDS = [
    (("high risk", "critical", "severe", "significant delay"), 70),
    (("medium risk", "moderate", "elevated"), 45),
    (("low risk", "minimal", "no material", "unaffected"), 20),
]
_DEFAULT_SEVERITY = 30
_HEURISTIC_CONFIDENCE = 50

# Severity at which the keyword fallback guesses a finding is material. Only
# ever applied to heuristic findings - a structured agent finding says so
# itself - and the policy discounts heuristic confidence regardless.
_MATERIAL_SEVERITY_GUESS = 60

_VERDICT_CHARS = 600


def _clamp(value: Any, default: int = 0) -> int:
    """Coerces a model-supplied score into a 0-100 int."""
    try:
        return max(0, min(100, int(round(float(value)))))
    except (TypeError, ValueError):
        return default


def _apply_policy(
    finding: Dict[str, Any],
    trends: Optional[Dict[str, Any]],
    evidence: Any = None,
    why_material: Optional[str] = None,
    adjustment_profile: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Runs the escalation policy over a finding and folds the result in.

    Also assembles the finding's reasoning chain - the agent's evidence if it
    supplied any, then the trend read, materiality call and the decision
    itself. The steps ride along on the finding as `reasoning_steps`; the
    caller flushes them once the finding has an id.
    """
    decision = decide(finding, trends or {}, adjustment_profile=adjustment_profile)
    finding["status"] = decision["status"]
    finding["action"] = decision["action"]
    finding["escalation_reason"] = decision["reason_code"]
    finding["escalation_rationale"] = decision["rationale"]
    finding["escalation_priority"] = decision["priority"]

    try:
        finding["reasoning_steps"] = build_chain(
            finding, decision, trends,
            evidence=evidence,
            why_material=why_material,
            adjustment_profile=adjustment_profile,
        )
    except Exception as e:
        # A missing trace must never cost us the finding.
        print(f"Error building reasoning chain: {e}")
        finding["reasoning_steps"] = []

    return finding


def _clean_verdict(text: str) -> str:
    """Trims an agent response down to a storable verdict."""
    text = re.sub(r"```.*?```", "", text or "", flags=re.DOTALL).strip()
    text = re.sub(r"^[A-Z_]+_AGENT\s*>\s*", "", text).strip()
    text = re.sub(r"\s+", " ", text)
    return text[:_VERDICT_CHARS]


def _heuristic_finding(content: str, shipment_id: str, risk_domain: str) -> Dict[str, Any]:
    """Builds a placeholder finding when the agent emitted no finding_json."""
    lowered = (content or "").lower()
    severity = _DEFAULT_SEVERITY
    for keywords, band in _HEURISTIC_BANDS:
        if any(k in lowered for k in keywords):
            severity = band
            break

    return {
        "shipment_id": shipment_id,
        "risk_domain": risk_domain,
        "severity": severity,
        "confidence": _HEURISTIC_CONFIDENCE,
        "verdict_text": _clean_verdict(content),
        "is_material": 1 if severity >= _MATERIAL_SEVERITY_GUESS else 0,
        "source": "heuristic",
    }


def _parse_block(content: str) -> Optional[List[Dict[str, Any]]]:
    """Pulls the findings list out of a finding_json block, or returns None."""
    match = _FINDING_BLOCK.search(content or "")
    if not match:
        # Some models drop the custom fence and use a plain ```json block.
        for candidate in _ANY_JSON_BLOCK.finditer(content or ""):
            if '"findings"' in candidate.group(1):
                match = candidate
                break
    if not match:
        return None

    try:
        payload = json.loads(match.group(1))
    except Exception as e:
        print(f"Error parsing finding_json block: {e}")
        return None

    findings = payload.get("findings") if isinstance(payload, dict) else payload
    return findings if isinstance(findings, list) else None


def extract_findings(
    agent_name: str,
    content: str,
    shipment_ids: List[str],
    trends_by_shipment: Optional[Dict[str, Dict[str, Any]]] = None,
    profile_lookup: Optional[Any] = None,
) -> List[Dict[str, Any]]:
    """Maps one risk agent's response onto finding rows.

    Args:
        agent_name: e.g. POLITICAL_RISK_AGENT; sets the risk_domain.
        content: The agent's full response text.
        shipment_ids: Shipments this pass covered. Used to fan the heuristic
            fallback out, and to filter ids the agent invented.
        trends_by_shipment: {shipment_id: TrendAnalyzer.analyze(...)} so the
            escalation policy can weigh recurrence and trajectory. Missing
            entries are treated as "no history", which is correct for a first
            check.
        profile_lookup: Callable (shipment_id, risk_domain) -> adjustment
            profile, usually MemoryService.get_feedback_profile. Omit it and
            no learned adjustment is applied.

    Returns:
        A list of dicts ready for MemoryService.record_findings(), each
        carrying status, action, escalation_reason, escalation_rationale and
        escalation_priority from the policy.
    """
    risk_domain = AGENT_RISK_DOMAINS.get(agent_name)
    if not risk_domain:
        print(f"No risk domain mapped for {agent_name}, skipping")
        return []

    known = {str(s) for s in shipment_ids}
    trends_by_shipment = trends_by_shipment or {}
    parsed = _parse_block(content)

    def _profile(shipment_id: str) -> Optional[Dict[str, Any]]:
        """Looks up the learned adjustment, degrading to none on any failure."""
        if not profile_lookup:
            return None
        try:
            return profile_lookup(shipment_id, risk_domain)
        except Exception as e:
            print(f"Error reading feedback profile for {shipment_id}/{risk_domain}: {e}")
            return None

    if parsed:
        findings = []
        for item in parsed:
            if not isinstance(item, dict):
                continue
            shipment_id = str(item.get("shipment_id") or item.get("equipment_code") or "").strip()
            if not shipment_id:
                continue
            if known and shipment_id not in known:
                print(f"Ignoring finding for unknown shipment {shipment_id}")
                continue

            severity = _clamp(item.get("severity"), _DEFAULT_SEVERITY)
            confidence = _clamp(item.get("confidence"), _HEURISTIC_CONFIDENCE)
            is_material = 1 if item.get("is_material") in (True, 1, "true", "True", "yes") else 0
            findings.append(_apply_policy(
                {
                    "shipment_id": shipment_id,
                    "risk_domain": risk_domain,
                    "severity": severity,
                    "confidence": confidence,
                    "verdict_text": _clean_verdict(
                        item.get("verdict") or item.get("verdict_text") or ""
                    ),
                    "is_material": is_material,
                    "source": "agent",
                },
                trends_by_shipment.get(shipment_id),
                # Both optional: the chain falls back to system-derived steps.
                evidence=item.get("evidence"),
                why_material=item.get("why_material"),
                adjustment_profile=_profile(shipment_id),
            ))
        if findings:
            return findings
        print(f"{agent_name} finding_json block held no usable findings, falling back")

    # No usable structured output - record one placeholder per shipment.
    return [
        _apply_policy(
            _heuristic_finding(content, shipment_id, risk_domain),
            trends_by_shipment.get(shipment_id),
            adjustment_profile=_profile(shipment_id),
        )
        for shipment_id in shipment_ids
    ]
