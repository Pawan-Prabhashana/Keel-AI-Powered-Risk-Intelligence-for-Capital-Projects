"""The monitoring pass: look at every shipment, judge, remember, escalate.

A pass has two sources of judgments:

  * The forecaster, which always runs. It turns each simulated delivery into a
    schedule finding.
  * The risk panel, web-searching agents for political, tariff and logistics
    risk. It runs when an Anthropic key is configured and looks at the
    shipments with the most to lose.

Both go through the same escalation policy and leave the same reasoning trace.
"""

import logging
import threading
from datetime import date
from typing import Any, Callable, Dict, List, Optional

from agents.errors import explain
from config.settings import Settings
from ml.schedule import drivers
from repositories import FindingsRepo, ForecastRepo
from services.forecasting import ForecastService, today
from services.judgement import judge
from services.memory_service import MemoryService
from services.reasoning_recorder import ORIGIN_AGENT, ORIGIN_SYSTEM, TRIAGE

logger = logging.getLogger(__name__)

# A forecast more likely than not to miss the need date threatens the delivery.
MATERIAL_P_MISS = 0.5

Judgment = Dict[str, Any]
Panel = Callable[[List[Dict[str, Any]]], List[Judgment]]


class PassInProgress(RuntimeError):
    """Raised when a pass is requested while another one is running."""


def _day(iso: str) -> str:
    moment = date.fromisoformat(iso)
    return f"{moment.day} {moment:%B %Y}"


def schedule_judgment(forecast: Dict[str, Any], detail_drivers: List[Dict[str, Any]],
                      prediction: Dict[str, Any]) -> Judgment:
    """Reads a simulated delivery as a schedule finding."""
    p, days = forecast["p_miss"], forecast["expected_days_late"]
    severity = round(100 * (0.6 * p + 0.4 * min(days / 30.0, 1.0)))
    # A coin-flip forecast is the least certain one. Inputs the model has not
    # seen before make it less certain still.
    confidence = round(max(90 - 30 * 4 * p * (1 - p) - 5 * len(prediction["out_of_range"]), 40))
    variance = forecast["variance_days"]
    position = (
        f"{variance} days after" if variance > 0
        else f"{-variance} days before" if variance < 0 else "on"
    )
    main = f" Largest driver: {detail_drivers[0]['label'].lower()}." if detail_drivers else ""
    return {
        "shipment_id": forecast["shipment_id"],
        "risk_domain": "schedule",
        "severity": severity,
        "confidence": confidence,
        "is_material": int(p >= MATERIAL_P_MISS),
        "source": "forecast",
        "schedule_variance_days": variance,
        "verdict_text": (
            f"{p:.0%} chance of missing the need date of {_day(forecast['needed_on'])}. The "
            f"supplier forecasts {_day(forecast['forecast_on'])}, {position} it. In the "
            f"simulation, 80% of outcomes arrive by {_day(forecast['p80_on'])}.{main}"
        ),
        "why_material": (
            f"expected lateness is {days:.1f} days, worth about "
            f"USD {forecast['expected_cost']:,.0f}."
        ),
        "evidence": [
            {"tool": "DelayModel", "snippet": (
                f"Learned chance of a late handover: {prediction['p_late']:.0%}. Strongest input: "
                f"{prediction['contributions'][0]['label'].lower()}.")},
            {"tool": "ScheduleSimulation", "snippet": "; ".join(
                f"{d['label']}: {d['days']:.1f} days" for d in detail_drivers[:3])
                or "No single cause adds measurable delay."},
        ],
        "evidence_origin": ORIGIN_SYSTEM,
    }


class MonitorService:
    # One pass at a time per process.
    _running = threading.Lock()

    def __init__(self, settings: Settings, panel: Optional[Panel] = None):
        self.settings = settings
        self.db_path = str(settings.db_path)
        self.memory = MemoryService(self.db_path)
        self.forecaster = ForecastService(self.db_path)
        self.forecasts = ForecastRepo(self.db_path)
        self.panel = panel

    # -- lifecycle ----------------------------------------------------------

    def recover(self) -> int:
        """Closes runs a crashed or restarted process left open."""
        stale = self.memory.runs.list(status="running", limit=100)
        for run in stale:
            self.memory.finish_run(run["id"], status="failed",
                                   notes="Interrupted before it finished.")
        return len(stale)

    def begin(self, notes: Optional[str] = None, started_at: Optional[str] = None) -> int:
        """Claims the pass slot and opens a run. Follow with `execute`."""
        if not self._running.acquire(blocking=False):
            raise PassInProgress("A monitoring pass is already running.")
        try:
            return self.memory.start_run(notes=notes, started_at=started_at)
        except Exception:
            self._running.release()
            raise

    def execute(self, run_id: int, as_of: Optional[str] = None,
                judgments: Optional[List[Judgment]] = None,
                at: Optional[str] = None, notes: Optional[str] = None) -> int:
        """Runs a pass opened by `begin`.

        Args:
            as_of: The day to look at the portfolio from. Defaults to today.
            judgments: Use these instead of calling the risk panel.
            at: Timestamp for everything written. Defaults to now.
        """
        try:
            return self._execute(run_id, as_of or today(), judgments, at, notes)
        except Exception as error:
            logger.exception("Monitoring pass %s failed", run_id)
            self.memory.finish_run(
                run_id, status="failed", finished_at=at,
                notes=f"Failed: {type(error).__name__}. See the server log.")
            raise
        finally:
            self._running.release()

    def run(self, **kwargs: Any) -> int:
        run_id = self.begin(started_at=kwargs.get("at"))
        return self.execute(run_id, **kwargs)

    # -- the pass -----------------------------------------------------------

    def _execute(self, run_id: int, as_of: str, judgments: Optional[List[Judgment]],
                 at: Optional[str], notes: Optional[str]) -> int:
        note_parts = [notes] if notes else []

        if judgments is None and self.panel is not None:
            before = self.forecaster.summaries(as_of, run_id)
            targets = sorted(before.values(), key=lambda f: -f["expected_cost"])
            targets = targets[: self.settings.agent_shipments_per_pass]
            states = self.forecaster.states(as_of, run_id)
            try:
                judgments = self.panel([
                    {**states[f["shipment_id"]]["shipment"], "forecast": f} for f in targets])
                note_parts.append(f"Web agents returned {len(judgments)} finding(s) on "
                                  f"{len(targets)} shipment(s).")
            except Exception as error:
                # Forecasts do not depend on the web, so the pass goes on.
                logger.exception("The risk panel failed")
                note_parts.append(f"Forecast only: the web agents failed. {explain(error)}")
        elif judgments is None:
            note_parts.append("Forecast only: no Anthropic key, so the web agents did not run.")

        for judgment in judgments or []:
            self._record(run_id, judgment, at, "Selected for a web risk check.")

        # Clusters decide which events the simulation treats as shared, and
        # schedule findings can form clusters of their own, so correlate on
        # both sides of the forecast.
        self.memory.analyze_correlations(run_id)
        summaries = self.forecaster.summaries(as_of, run_id)
        states = self.forecaster.states(as_of, run_id)
        for shipment_id, forecast in summaries.items():
            self.forecasts.save(run_id, forecast)
            self._record(
                run_id,
                schedule_judgment(forecast, drivers(states[shipment_id]["state"], draws=4000),
                                  states[shipment_id]["prediction"]),
                at, "Checked in every pass.")
        self.memory.analyze_correlations(run_id)

        escalated = sum(
            1 for f in FindingsRepo(self.db_path).list_for_run(run_id)
            if f["status"] == "escalated")
        self.memory.finish_run(
            run_id, shipments_checked=len(summaries), items_promoted=escalated,
            finished_at=at, notes=" ".join(note_parts) or None)
        return run_id

    def _record(self, run_id: int, judgment: Judgment, at: Optional[str], reason: str) -> int:
        shipment_id, domain = judgment["shipment_id"], judgment["risk_domain"]
        judged = judge(
            {k: judgment[k] for k in ("shipment_id", "risk_domain", "severity", "confidence",
                                      "is_material", "verdict_text", "source")},
            trends=self.memory.get_shipment_trends(shipment_id),
            profile=self.memory.get_feedback_profile(shipment_id, domain),
            evidence=judgment.get("evidence"),
            why_material=judgment.get("why_material"),
            evidence_origin=judgment.get("evidence_origin", ORIGIN_AGENT),
        )
        triage = {"stage": TRIAGE, "content": reason, "tool_used": None,
                  "confidence_at_step": None, "origin": ORIGIN_SYSTEM}
        return self.memory.record_finding(
            run_id, shipment_id, domain, judged["severity"], judged["confidence"],
            verdict_text=judged["verdict_text"], is_material=judged["is_material"],
            status=judged["status"],
            schedule_variance_days=judgment.get("schedule_variance_days"),
            escalation_reason=judged["escalation_reason"],
            escalation_rationale=judged["escalation_rationale"],
            escalation_priority=judged["escalation_priority"],
            reasoning_steps=[triage, *judged["reasoning_steps"]],
            created_at=at,
        )
