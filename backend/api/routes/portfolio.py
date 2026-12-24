"""Shipments, their forecasts and their mitigation options."""

from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Response

from api.deps import forecaster, memory, settings
from config.settings import Settings
from repositories import PortfolioRepo
from services.brief import build_brief
from services.forecasting import ForecastService, today
from services.memory_service import MemoryService
from services.precedents import PrecedentIndex

router = APIRouter(prefix="/api", tags=["portfolio"])

DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _rows(service: ForecastService, store: MemoryService):
    summaries = service.summaries()
    worst: Dict[str, int] = {}
    waiting: Dict[str, int] = {}
    for finding in store.findings.list_current():
        shipment_id = finding["shipment_id"]
        worst[shipment_id] = max(worst.get(shipment_id, 0), finding["severity"])
    for item in store.get_open_escalations(limit=500):
        waiting[item["shipment_id"]] = waiting.get(item["shipment_id"], 0) + 1
    return [
        {**item["shipment"], "forecast": summaries[shipment_id],
         "peak_severity": worst.get(shipment_id, 0),
         "open_escalations": waiting.get(shipment_id, 0)}
        for shipment_id, item in service.states().items()
    ]


@router.get("/portfolio")
def get_portfolio(service: ForecastService = Depends(forecaster),
                  store: MemoryService = Depends(memory)) -> Dict[str, Any]:
    """Everything the overview screen shows, in one call."""
    view = store.get_portfolio_view()
    return {**view, "risk": service.portfolio_risk(), "shipments": _rows(service, store)}


@router.get("/shipments")
def list_shipments(service: ForecastService = Depends(forecaster),
                   store: MemoryService = Depends(memory)) -> Dict[str, Any]:
    return {"shipments": _rows(service, store)}


def _detail(shipment_id: str, service: ForecastService, store: MemoryService) -> Dict[str, Any]:
    item = service.states().get(shipment_id)
    if item is None:
        raise HTTPException(404, f"No active shipment {shipment_id}.")
    findings = store.findings.list_current(shipment_id=shipment_id)
    web = next((f for f in findings if f["risk_domain"] != "schedule"), None)
    precedents = PrecedentIndex(service.db_path).search(
        web["verdict_text"], limit=3, risk_domain=web["risk_domain"],
        exclude_shipment=shipment_id) if web else []
    decided = {f["id"]: store.feedback.latest_for_finding(f["id"]) for f in findings}
    return {
        "shipment": item["shipment"],
        "milestones": item["milestones"],
        "forecast": service.detail(shipment_id),
        "findings": [{**f, "human_decision": decided[f["id"]]} for f in findings],
        "trends": store.get_shipment_trends(shipment_id),
        "correlations": [g for g in store.get_correlation_groups()
                         if shipment_id in g["shipment_ids"]],
        "precedents": precedents,
    }


@router.get("/shipments/{shipment_id}")
def get_shipment(shipment_id: str, service: ForecastService = Depends(forecaster),
                 store: MemoryService = Depends(memory)) -> Dict[str, Any]:
    return _detail(shipment_id, service, store)


@router.get("/shipments/{shipment_id}/mitigations")
def get_mitigations(shipment_id: str,
                    service: ForecastService = Depends(forecaster)) -> Dict[str, Any]:
    result = service.mitigations(shipment_id)
    if result is None:
        raise HTTPException(404, f"No active shipment {shipment_id}.")
    return result


@router.get("/shipments/{shipment_id}/brief.docx", response_class=Response)
def get_brief(shipment_id: str, service: ForecastService = Depends(forecaster),
              store: MemoryService = Depends(memory)) -> Response:
    """A one-page risk brief as a Word document."""
    detail = _detail(shipment_id, service, store)
    return Response(
        build_brief(detail, service.mitigations(shipment_id)), media_type=DOCX,
        headers={"Content-Disposition":
                 f'attachment; filename="{shipment_id}-risk-brief-{today()}.docx"'})


@router.get("/suppliers")
def get_suppliers(config: Settings = Depends(settings)) -> Dict[str, Any]:
    return {"suppliers": PortfolioRepo(str(config.db_path)).supplier_scorecards(today())}
