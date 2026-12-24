"""Agent-facing memory service.

Wraps the Phase 1 repositories in the handful of operations the agent loop
actually needs:

    run_id = memory.start_run()                       # a pass begins
    memory.get_shipment_history("123456")             # read before judging
    memory.summarize_history("123456")                # ... as plain text
    memory.record_finding(run_id, "123456", ...)      # write after judging
    memory.finish_run(run_id, checked, promoted)      # a pass ends

Everything here is plain SQLite through the repositories - no LLM calls - so
the memory path can be exercised in a dry run.
"""

from datetime import datetime
from typing import Any, Dict, List, Optional

from repositories import FeedbackRepo, FindingsRepo, ReasoningRepo, RunsRepo
from services.correlation_engine import CorrelationEngine
from services.feedback_learner import FeedbackLearner
from services.trend_analyzer import TrendAnalyzer

# Agent name -> risk_domain, so managers can map a responding agent to a row.
AGENT_RISK_DOMAINS = {
    "POLITICAL_RISK_AGENT": "political",
    "TARIFF_RISK_AGENT": "tariff",
    "LOGISTICS_RISK_AGENT": "logistics",
    "SCHEDULER_AGENT": "schedule",
}

# Fields handed back to agents; keeps verdicts readable in a prompt.
_VERDICT_PREVIEW_CHARS = 400


def _short_date(timestamp: str) -> str:
    """Formats an ISO timestamp as "Jul 06", falling back to the raw date."""
    try:
        return datetime.strptime(timestamp[:10], "%Y-%m-%d").strftime("%b %d")
    except (TypeError, ValueError):
        return (timestamp or "")[:10]


class MemoryService:
    """Read-before-judge / write-after-judge memory for the agent loop."""

    def __init__(self, connection_string: str = None):
        """Args:
            connection_string: SQLite path handed to the repositories.
        """
        self.connection_string = connection_string
        self.runs = RunsRepo(connection_string)
        self.findings = FindingsRepo(connection_string)
        self.reasoning = ReasoningRepo(connection_string)
        self.feedback = FeedbackRepo(connection_string)
        self.trends = TrendAnalyzer(connection_string)
        self.learner = FeedbackLearner(connection_string)
        self.correlations = CorrelationEngine(connection_string)

    # -- run lifecycle ------------------------------------------------------

    def start_run(self, notes: Optional[str] = None) -> int:
        """Opens a monitor_run row and returns its id."""
        run_id = self.runs.create(status="running", notes=notes)
        print(f"[memory] monitor_run {run_id} started")
        return run_id

    def finish_run(
        self,
        run_id: int,
        shipments_checked: Optional[int] = None,
        items_promoted: Optional[int] = None,
        status: str = "complete",
        notes: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Closes a run and returns the finished row.

        Args:
            run_id: The run to close.
            shipments_checked: Shipments the pass looked at.
            items_promoted: Findings the pass escalated.
            status: complete or failed.
            notes: Free-text summary of the pass.
        """
        self.runs.finish(
            run_id,
            status=status,
            shipments_checked=shipments_checked,
            items_promoted=items_promoted,
            notes=notes,
        )
        run = self.runs.get(run_id)
        print(
            f"[memory] monitor_run {run_id} {status} "
            f"(checked={run['shipments_checked']}, promoted={run['items_promoted']})"
        )
        return run

    def get_run(self, run_id: int) -> Optional[Dict[str, Any]]:
        """Returns one run row, or None."""
        return self.runs.get(run_id)

    def list_runs(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Returns recent monitor runs, newest first, each with its finding count.

        This is the activity/audit trail view - every full agent pass, whether
        it recorded anything or not.
        """
        runs = []
        for row in self.runs.list(limit=limit):
            runs.append({
                "id": row["id"],
                "started_at": row["started_at"],
                "finished_at": row["finished_at"],
                "status": row["status"],
                "shipments_checked": row["shipments_checked"],
                "items_promoted": row["items_promoted"],
                "notes": row["notes"],
                "findings": self.count_findings_for_run(row["id"]),
                "correlation_groups": len(self.get_correlation_groups(row["id"])),
            })
        return runs

    # -- read before judging ------------------------------------------------

    def get_shipment_history(self, shipment_id: str, limit: int = 10) -> List[Dict[str, Any]]:
        """Returns a shipment's recent findings, most recent first.

        Each dict is the finding plus any human decision recorded against it,
        with the verdict truncated so it can be dropped into a prompt.
        """
        history = []
        for row in self.findings.list_for_shipment(shipment_id, limit=limit):
            verdict = row.get("verdict_text") or ""
            if len(verdict) > _VERDICT_PREVIEW_CHARS:
                verdict = verdict[:_VERDICT_PREVIEW_CHARS].rstrip() + "..."

            review = self.feedback.latest_for_finding(row["id"])
            history.append({
                "finding_id": row["id"],
                "shipment_id": row["shipment_id"],
                "monitor_run_id": row["monitor_run_id"],
                "risk_domain": row["risk_domain"],
                "severity": row["severity"],
                "confidence": row["confidence"],
                "is_material": row["is_material"],
                "status": row["status"],
                "verdict_text": verdict,
                "schedule_variance_days": row.get("schedule_variance_days"),
                "created_at": row["created_at"],
                "human_decision": review["decision"] if review else None,
                "human_note": review["reviewer_note"] if review else None,
                "human_corrected_is_material": (
                    review["corrected_is_material"] if review else None
                ),
            })
        return history

    def get_shipment_trends(self, shipment_id: str) -> Dict[str, Any]:
        """Returns the computed trend picture for a shipment.

        See services.trend_analyzer for the direction and acceleration rules.
        """
        return self.trends.analyze(shipment_id)

    def summarize_history(self, shipment_id: str, limit: int = 10) -> str:
        """Returns a short plain-text trend summary an agent can read.

        Built entirely from TrendAnalyzer output, so every number in it comes
        from a stored numeric column. Nothing is scraped from verdict prose.
        """
        trends = self.trends.analyze(shipment_id)

        if not trends["finding_count"]:
            return f"Shipment {shipment_id}: no prior findings on record. This is a first check."

        parts = [
            f"Shipment {shipment_id}: {trends['finding_count']} finding(s) across "
            f"{trends['run_count']} check(s), "
            f"{_short_date(trends['first_seen'])} to {_short_date(trends['last_seen'])}."
        ]

        # Most-active domains first so the important line leads.
        ordered_domains = sorted(
            trends["domains"].items(),
            key=lambda kv: (-kv[1]["peak_severity"], kv[0]),
        )
        for name, domain in ordered_domains:
            label = domain["recurrence"].upper()
            if domain["checks"] == 1:
                parts.append(
                    f"{label} {name}: severity {domain['latest_severity']} "
                    f"on the only check so far."
                )
                continue

            path = " -> ".join(str(s) for s in domain["severities"])
            parts.append(
                f"{label} {name}: severity {domain['direction']} "
                f"({path}) over {domain['checks']} check(s)."
            )

        parts.append(self._describe_slips(trends))

        flags = trends["flags"]
        if flags["risk_accelerating"]:
            names = trends["accelerating_domains"]
            accelerating = names[0] if len(names) == 1 else (
                " and ".join([", ".join(names[:-1]), names[-1]])
            )
            verb = "is" if len(names) == 1 else "are"
            parts.append(
                f"ACCELERATING: {accelerating} {verb} at the highest severity "
                f"recorded and still rising."
            )
        if flags["chronic"]:
            parts.append(f"CHRONIC: flagged in {trends['run_count']} separate checks.")

        parts.extend(self._describe_reviews(trends))

        return " ".join(p for p in parts if p)

    def _describe_slips(self, trends: Dict[str, Any]) -> str:
        """Renders the slip history as a sentence, or a no-slip note."""
        slips = trends["slip_events"]
        if not slips:
            if trends["variance_observations"] < 2:
                return "No schedule variance history yet."

            baseline = trends["baseline_variance_days"]
            latest = trends["latest_variance_days"]
            observations = trends["variance_observations"]
            if latest < baseline:
                return (
                    f"No schedule slip: variance improved from {baseline}d to {latest}d "
                    f"over {observations} observation(s)."
                )
            return (
                f"No schedule slip: variance steady at {latest}d across "
                f"{observations} observation(s)."
            )

        described = []
        for i, slip in enumerate(slips):
            prefix = "" if i == 0 else "+"
            described.append(
                f"{prefix}{slip['incremental_slip_days']}d on {_short_date(slip['date'])}"
            )

        word = {1: "once", 2: "twice"}.get(len(slips), f"{len(slips)} times")
        return (
            f"Slipped {word} ({'; '.join(described)}; "
            f"{trends['cumulative_slip_days']}d cumulative)."
        )

    def _describe_reviews(self, trends: Dict[str, Any]) -> List[str]:
        """Renders human decisions, loudest (overrides) first."""
        lines = []
        reviews = trends["human_reviews"]

        overridden = [
            r for r in reviews
            if r["decision"] == "overridden" and r["corrected_is_material"] == 0
        ]
        for review in overridden:
            lines.append(
                f"A human overrode a prior {review['risk_domain']} finding as NOT material "
                f"- do not re-escalate it without new evidence."
            )

        dismissed = [r for r in reviews if r["decision"] == "dismissed"]
        for review in dismissed:
            lines.append(
                f"A human dismissed a prior {review['risk_domain']} finding "
                f"- do not raise it again unless the situation changed."
            )

        approved = [r for r in reviews if r["decision"] == "approved"]
        if approved:
            domains = ", ".join(sorted({r["risk_domain"] for r in approved}))
            lines.append(f"A human confirmed a prior {domains} escalation as correct.")

        other_overrides = [
            r for r in reviews
            if r["decision"] == "overridden" and r["corrected_is_material"] != 0
        ]
        if other_overrides:
            lines.append(f"{len(other_overrides)} prior finding(s) overridden by a human.")

        return lines

    def has_history(self, shipment_id: str) -> bool:
        """True when the shipment has at least one prior finding."""
        return self.findings.count(shipment_id=shipment_id) > 0

    # -- write after judging ------------------------------------------------

    def record_finding(
        self,
        run_id: Optional[int],
        shipment_id: str,
        risk_domain: str,
        severity: int,
        confidence: int,
        verdict_text: str = None,
        is_material: int = 0,
        status: str = "informational",
        schedule_variance_days: Optional[int] = None,
        escalation_reason: Optional[str] = None,
        escalation_rationale: Optional[str] = None,
        escalation_priority: int = 0,
    ) -> int:
        """Persists one agent judgment and returns the finding id.

        Args:
            schedule_variance_days: Forecast-minus-planned days at the time of
                this check. Recording it is what lets later runs compute real
                slip deltas instead of guessing from text.
            escalation_reason: Reason code from the escalation policy.
            escalation_rationale: One sentence explaining that decision.
            escalation_priority: 0-100 ordering score for the human queue.
        """
        finding_id = self.findings.create(
            shipment_id=shipment_id,
            risk_domain=risk_domain,
            severity=severity,
            confidence=confidence,
            verdict_text=verdict_text,
            is_material=is_material,
            status=status,
            monitor_run_id=run_id,
            schedule_variance_days=schedule_variance_days,
            escalation_reason=escalation_reason,
            escalation_rationale=escalation_rationale,
            escalation_priority=escalation_priority,
        )
        print(
            f"[memory] finding {finding_id} recorded: {shipment_id}/{risk_domain} "
            f"sev={severity} conf={confidence} material={int(bool(is_material))} status={status}"
        )
        return finding_id

    def record_findings(self, run_id: Optional[int], findings: List[Dict[str, Any]]) -> List[int]:
        """Persists a batch of judgments; returns the new finding ids.

        Args:
            findings: Dicts shaped like record_finding's keyword arguments
                (shipment_id, risk_domain, severity, confidence, verdict_text,
                is_material, status).
        """
        return [
            self.record_finding(
                run_id=run_id,
                shipment_id=f["shipment_id"],
                risk_domain=f["risk_domain"],
                severity=f.get("severity", 0),
                confidence=f.get("confidence", 0),
                verdict_text=f.get("verdict_text"),
                is_material=f.get("is_material", 0),
                status=f.get("status", "informational"),
                schedule_variance_days=f.get("schedule_variance_days"),
                escalation_reason=f.get("escalation_reason"),
                escalation_rationale=f.get("escalation_rationale"),
                escalation_priority=f.get("escalation_priority", 0),
            )
            for f in findings
        ]

    # -- the human's queue --------------------------------------------------

    def get_open_escalations(
        self,
        run_id: Optional[int] = None,
        latest_run_only: bool = True,
        limit: int = 50,
    ) -> List[Dict[str, Any]]:
        """Returns the findings awaiting a human decision, most urgent first.

        This is the approval queue: everything the escalation policy sent to a
        human, ordered by priority, each carrying the reason code and the
        one-sentence rationale for why it needs a decision.

        Args:
            run_id: Restrict to a specific pass.
            latest_run_only: When no run_id is given, limit to the most recent
                run (the default). Set False to see every open escalation.
            limit: Maximum items to return.
        """
        if run_id is None and latest_run_only:
            latest = self.runs.latest()
            if not latest:
                return []
            run_id = latest["id"]

        queue = []
        for row in self.findings.list_escalations(monitor_run_id=run_id, limit=limit):
            queue.append({
                "finding_id": row["id"],
                "shipment_id": row["shipment_id"],
                "monitor_run_id": row["monitor_run_id"],
                "risk_domain": row["risk_domain"],
                "severity": row["severity"],
                "confidence": row["confidence"],
                "is_material": row["is_material"],
                "priority": row.get("escalation_priority") or 0,
                "correlation_boost": row.get("correlation_boost") or 0,
                "effective_priority": row.get("effective_priority") or min(100, (
                    (row.get("escalation_priority") or 0)
                    + (row.get("correlation_boost") or 0)
                )),
                "reason_code": row.get("escalation_reason"),
                "rationale": row.get("escalation_rationale"),
                "verdict_text": row["verdict_text"],
                "schedule_variance_days": row.get("schedule_variance_days"),
                "created_at": row["created_at"],
            })
        return queue

    # -- human feedback and what the system learns from it ------------------

    def record_feedback(
        self,
        finding_id: int,
        decision: str,
        reviewer_note: Optional[str] = None,
        corrected_is_material: Optional[int] = None,
    ) -> Optional[Dict[str, Any]]:
        """Records a human's decision on a finding and returns the new state.

        Args:
            finding_id: The finding being reviewed.
            decision: approved, overridden or dismissed.
            reviewer_note: Why they decided that way.
            corrected_is_material: 0/1 when the human is correcting the
                agent's materiality call; None when they left it alone.

        Returns:
            The finding with its feedback and the adjustment profile that now
            applies to its domain, or None if the finding does not exist.
        """
        finding = self.findings.get(finding_id)
        if not finding:
            print(f"Cannot record feedback: finding {finding_id} not found")
            return None

        feedback_id = self.feedback.create(
            finding_id=finding_id,
            decision=decision,
            reviewer_note=reviewer_note,
            corrected_is_material=corrected_is_material,
        )
        print(
            f"[memory] feedback {feedback_id} recorded: finding {finding_id} "
            f"{decision} (corrected_is_material={corrected_is_material})"
        )

        profile = self.get_feedback_profile(
            finding["shipment_id"], finding["risk_domain"]
        )
        return {
            "feedback_id": feedback_id,
            "finding_id": finding_id,
            "shipment_id": finding["shipment_id"],
            "risk_domain": finding["risk_domain"],
            "severity": finding["severity"],
            "confidence": finding["confidence"],
            "is_material": finding["is_material"],
            "status": finding["status"],
            "decision": decision,
            "reviewer_note": reviewer_note,
            "corrected_is_material": corrected_is_material,
            "adjustment_profile": profile,
        }

    def get_feedback_profile(self, shipment_id: str, domain: str) -> Dict[str, Any]:
        """Returns the learned adjustment profile for a shipment and domain.

        Always returns a profile; a domain with no feedback is neutral.
        """
        return self.learner.profile(shipment_id, domain)

    def get_learning_summary(self) -> Dict[str, Any]:
        """Returns everything the system has learned from human feedback.

        Each entry is a non-neutral profile with its one-sentence rationale
        and the feedback ids it rests on - delete those rows and the entry
        disappears.
        """
        profiles = self.learner.active_profiles()
        by_stance: Dict[str, int] = {}
        for profile in profiles:
            stance = profile["suggested_stance"]
            by_stance[stance] = by_stance.get(stance, 0) + 1

        return {
            "active_profile_count": len(profiles),
            "by_stance": by_stance,
            "profiles": profiles,
        }

    # -- cross-shipment correlation -----------------------------------------

    def analyze_correlations(self, run_id: int) -> List[Dict[str, Any]]:
        """Detects and stores the correlation groups for one pass."""
        return self.correlations.analyze_run(run_id)

    def get_correlation_groups(self, run_id: Optional[int] = None) -> List[Dict[str, Any]]:
        """Returns a run's correlation groups, most severe first.

        Args:
            run_id: The pass to look at. Defaults to the most recent run.
        """
        if run_id is None:
            latest = self.runs.latest()
            if not latest:
                return []
            run_id = latest["id"]
        return self.correlations.groups_for_run(run_id)

    def get_correlation_for_shipment(self, shipment_id: str) -> List[Dict[str, Any]]:
        """Returns the correlation groups a shipment belongs to, newest first."""
        groups = []
        for row in self.correlations.groups_for_shipment(shipment_id):
            members = self.correlations.correlations.list_members(row["id"])
            groups.append({
                "correlation_group_id": row["id"],
                "monitor_run_id": row.get("monitor_run_id"),
                "cause_type": row["cause_type"],
                "cause_label": row["cause_label"],
                "shipment_count": row["shipment_count"],
                "severity": row["max_severity"],
                "created_at": row["created_at"],
                "other_shipments": sorted({
                    str(m["shipment_id"]) for m in members
                    if str(m["shipment_id"]) != str(shipment_id)
                }),
            })
        return groups

    def get_portfolio_view(self, run_id: Optional[int] = None) -> Dict[str, Any]:
        """The portfolio at a glance for the latest (or given) pass.

        Correlation groups, the escalation queue and the headline counts,
        in the shape a portfolio screen needs.
        """
        run = self.runs.get(run_id) if run_id else self.runs.latest()
        if not run:
            return {
                "run": None, "correlation_groups": [], "escalations": [],
                "counts": {"correlation_groups": 0, "correlated_shipments": 0,
                           "escalations": 0, "findings": 0},
            }

        groups = self.get_correlation_groups(run["id"])
        escalations = self.get_open_escalations(run_id=run["id"])
        correlated_shipments = sorted({
            shipment_id for group in groups for shipment_id in group["shipment_ids"]
        })

        return {
            "run": {
                "id": run["id"],
                "started_at": run["started_at"],
                "finished_at": run["finished_at"],
                "status": run["status"],
                "shipments_checked": run["shipments_checked"],
                "items_promoted": run["items_promoted"],
            },
            "correlation_groups": groups,
            "escalations": escalations,
            "counts": {
                "correlation_groups": len(groups),
                "correlated_shipments": len(correlated_shipments),
                "escalations": len(escalations),
                "findings": self.count_findings_for_run(run["id"]),
            },
            "correlated_shipments": correlated_shipments,
        }

    # -- the "why" behind a finding -----------------------------------------

    def get_finding_reasoning(self, finding_id: int) -> List[Dict[str, Any]]:
        """Returns a finding's reasoning chain, in step order.

        Each step is {step_index, stage, content, tool_used,
        confidence_at_step, origin}. `origin` is "agent" when the model
        reported the step and "system" when Keel derived it from stored data -
        a UI must not present the second as the first.
        """
        steps = []
        for row in self.reasoning.list_for_finding(finding_id):
            steps.append({
                "step_index": row["step_index"],
                "stage": row["stage"],
                "content": row["content"],
                "tool_used": row["tool_used"],
                "confidence_at_step": row["confidence_at_step"],
                "origin": row.get("origin") or "system",
                "created_at": row["created_at"],
            })
        return steps

    def get_escalation_with_reasoning(self, finding_id: int) -> Optional[Dict[str, Any]]:
        """Everything a "why did this escalate?" panel needs, in one call.

        Returns the finding, its escalation decision, the human review on
        record (if any) and the full reasoning chain. None if the finding does
        not exist.
        """
        finding = self.findings.get(finding_id)
        if not finding:
            return None

        review = self.feedback.latest_for_finding(finding_id)
        return {
            "finding_id": finding["id"],
            "shipment_id": finding["shipment_id"],
            "monitor_run_id": finding["monitor_run_id"],
            "risk_domain": finding["risk_domain"],
            "severity": finding["severity"],
            "confidence": finding["confidence"],
            "is_material": finding["is_material"],
            "status": finding["status"],
            "verdict_text": finding["verdict_text"],
            "schedule_variance_days": finding.get("schedule_variance_days"),
            "created_at": finding["created_at"],
            "decision": {
                "reason_code": finding.get("escalation_reason"),
                "rationale": finding.get("escalation_rationale"),
                "priority": finding.get("escalation_priority") or 0,
                "status": finding["status"],
            },
            "human_review": {
                "decision": review["decision"],
                "reviewer_note": review["reviewer_note"],
                "corrected_is_material": review["corrected_is_material"],
                "created_at": review["created_at"],
            } if review else None,
            "correlation": {
                "boost": finding.get("correlation_boost") or 0,
                "effective_priority": min(100, (
                    (finding.get("escalation_priority") or 0)
                    + (finding.get("correlation_boost") or 0)
                )),
                "groups": self.get_correlation_for_shipment(finding["shipment_id"]),
            },
            "reasoning": self.get_finding_reasoning(finding_id),
        }

    def count_findings_for_run(self, run_id: int) -> int:
        """How many findings a given pass produced."""
        return len(self.findings.list_for_run(run_id))
