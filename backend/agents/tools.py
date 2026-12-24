"""Read-only tools shared by the assistant and its offline fallback.

Each tool is a function with a pydantic input model. The model gives the JSON
schema the LLM sees and validates whatever it sends back.
"""

import logging
import re
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Literal, Optional, Type

from pydantic import BaseModel, Field, ValidationError

from repositories import PortfolioRepo
from services.forecasting import ForecastService, today
from services.memory_service import MemoryService
from services.precedents import PrecedentIndex

logger = logging.getLogger(__name__)


MONEY = re.compile(r"cost|saving|net_benefit")
CHANCE = re.compile(r"^p_|^chance_")
# Inputs and prices, which are exact.
EXACT = {"cost", "budget", "delay_cost_per_day_usd"}


def rounded(value: Any, key: str = "") -> Any:
    """Rounds simulated figures to a precision the simulation can support."""
    if isinstance(value, dict):
        return {k: rounded(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [rounded(v, key) for v in value]
    if not isinstance(value, float) or key in EXACT:
        return value
    if CHANCE.search(key):
        # A simulated near-certainty is not a certainty.
        return min(max(round(value, 2), 0.01), 0.99) if 0 < value < 1 else value
    if MONEY.search(key):
        return int(round(value, -3 if abs(value) >= 10_000 else -2))
    return round(value) if key == "expected_days_late" else value


class NoInput(BaseModel):
    pass


class ShipmentInput(BaseModel):
    shipment_id: str = Field(description="Shipment id, for example KL-1001")


class EscalationInput(BaseModel):
    limit: int = Field(default=10, ge=1, le=30)


class PlanInput(BaseModel):
    budget_usd: float = Field(ge=0, le=1e9, description="Money available for mitigation, in USD")


class SearchInput(BaseModel):
    query: str = Field(min_length=2, max_length=300,
                       description="What to look for, in plain words")
    risk_domain: Optional[Literal["political", "tariff", "logistics", "schedule"]] = None


@dataclass(frozen=True)
class Tool:
    name: str
    description: str
    input_model: Type[BaseModel]
    run: Callable[[Any], Any]

    def schema(self) -> Dict[str, Any]:
        schema = self.input_model.model_json_schema()
        schema.pop("title", None)
        return {"name": self.name, "description": self.description, "input_schema": schema}


class Toolbox:
    def __init__(self, db_path: str):
        self.db_path = str(db_path)
        self.forecaster = ForecastService(self.db_path)
        self.memory = MemoryService(self.db_path)
        self.portfolio = PortfolioRepo(self.db_path)
        self.precedents = PrecedentIndex(self.db_path)
        self.tools: Dict[str, Tool] = {t.name: t for t in (
            Tool("get_portfolio",
                 "Every active shipment with its forecast, plus total portfolio risk. Start here "
                 "for questions about priorities, totals or comparisons.",
                 NoInput, self._portfolio),
            Tool("get_shipment",
                 "One shipment in depth: route, milestones, simulated delivery dates, what drives "
                 "the delay, open findings and human decisions.",
                 ShipmentInput, self._shipment),
            Tool("compare_mitigations",
                 "Simulated effect, cost and net benefit of each action available for a shipment.",
                 ShipmentInput, self._mitigations),
            Tool("plan_budget",
                 "The set of mitigation actions with the highest net benefit within a budget.",
                 PlanInput, self._plan),
            Tool("get_escalations",
                 "Findings waiting for a human decision, most urgent first.",
                 EscalationInput, self._escalations),
            Tool("search_findings",
                 "Search past findings by meaning, with what humans decided about them. Use it for "
                 "precedents: has this happened before, and how was it handled?",
                 SearchInput, self._search),
            Tool("get_suppliers",
                 "Delivery record of every supplier over the last 12 months.",
                 NoInput, self._suppliers),
        )}

    def schemas(self) -> List[Dict[str, Any]]:
        return [tool.schema() for tool in self.tools.values()]

    def call(self, name: str, arguments: Dict[str, Any]) -> Dict[str, Any]:
        """Runs a tool. Problems come back as {"error": ...} for the model."""
        tool = self.tools.get(name)
        if tool is None:
            return {"error": f"There is no tool called {name}."}
        try:
            return rounded(tool.run(tool.input_model.model_validate(arguments or {})))
        except ValidationError as error:
            first = error.errors()[0]
            return {"error": f"{'.'.join(str(p) for p in first['loc'])}: {first['msg']}"}
        except Exception:
            logger.exception("Tool %s failed", name)
            return {"error": f"{name} failed. Tell the user this part is unavailable."}

    # -- implementations ----------------------------------------------------

    def _unknown(self, shipment_id: str) -> Dict[str, Any]:
        return {"error": f"No active shipment {shipment_id}.",
                "active_shipments": sorted(self.forecaster.states())}

    def _portfolio(self, _: NoInput) -> Dict[str, Any]:
        states, summaries = self.forecaster.states(), self.forecaster.summaries()
        return {
            "as_of": today(),
            "portfolio_risk_usd": self.forecaster.portfolio_risk(),
            "shipments": [
                {
                    "id": shipment_id,
                    "equipment": states[shipment_id]["shipment"]["equipment"],
                    "project": states[shipment_id]["shipment"]["project_name"],
                    "supplier": states[shipment_id]["shipment"]["supplier_name"],
                    "needed_on": f["needed_on"], "supplier_forecast": f["forecast_on"],
                    "chance_of_missing_need_date": f["p_miss"], "p80_delivery": f["p80_on"],
                    "expected_days_late": f["expected_days_late"],
                    "expected_delay_cost_usd": f["expected_cost"],
                }
                for shipment_id, f in sorted(
                    summaries.items(), key=lambda kv: -kv[1]["expected_cost"])
            ],
        }

    def _shipment(self, args: ShipmentInput) -> Dict[str, Any]:
        shipment_id = args.shipment_id.strip().upper()
        item = self.forecaster.states().get(shipment_id)
        if item is None:
            return self._unknown(shipment_id)
        row, detail = item["shipment"], self.forecaster.detail(shipment_id)
        return {
            "id": shipment_id, "equipment": row["equipment"], "project": row["project_name"],
            "supplier": row["supplier_name"], "mode": row["mode"],
            "route": f"{row['origin_port']} to {row['destination_port']}",
            "value_usd": row["value_usd"], "delay_cost_per_day_usd": row["delay_cost_per_day"],
            "needed_on": detail["needed_on"], "supplier_forecast": detail["forecast_on"],
            "chance_of_missing_need_date": detail["p_miss"],
            "p50_delivery": detail["p50_on"], "p80_delivery": detail["p80_on"],
            "p95_delivery": detail["p95_on"],
            "expected_days_late": detail["expected_days_late"],
            "expected_delay_cost_usd": detail["expected_cost"],
            "delay_drivers_days": {d["label"]: round(d["days"], 1) for d in detail["drivers"]},
            "late_handover_model": {
                "probability": round(detail["model"]["p_late"], 3),
                "strongest_inputs": [c["label"] for c in detail["model"]["contributions"][:3]],
            },
            "milestones": [
                {k: m[k] for k in ("name", "planned_on", "forecast_on", "actual_on")}
                for m in item["milestones"]
            ],
            "open_findings": [
                {k: f[k] for k in ("id", "risk_domain", "severity", "confidence", "status",
                                   "verdict_text", "escalation_rationale")}
                for f in self.memory.findings.list_current(shipment_id=shipment_id)
            ],
            "history": self.memory.summarize_history(shipment_id),
        }

    def _mitigations(self, args: ShipmentInput) -> Dict[str, Any]:
        shipment_id = args.shipment_id.strip().upper()
        return self.forecaster.mitigations(shipment_id) or self._unknown(shipment_id)

    def _plan(self, args: PlanInput) -> Dict[str, Any]:
        return self.forecaster.plan(args.budget_usd)

    def _escalations(self, args: EscalationInput) -> Dict[str, Any]:
        queue = self.memory.get_open_escalations(limit=args.limit)
        return {"waiting": len(queue), "escalations": [
            {k: e[k] for k in ("finding_id", "shipment_id", "risk_domain", "severity",
                               "confidence", "effective_priority", "rationale", "verdict_text")}
            for e in queue
        ]}

    def _search(self, args: SearchInput) -> Dict[str, Any]:
        return {"matches": self.precedents.search(args.query, risk_domain=args.risk_domain)}

    def _suppliers(self, _: NoInput) -> Dict[str, Any]:
        return {"window": "last 12 months", "suppliers": [
            {**s, "late_rate": round(s["late_rate"], 3),
             "mean_days_late": round(s["mean_days_late"], 1)}
            for s in self.portfolio.supplier_scorecards(today())
        ]}
