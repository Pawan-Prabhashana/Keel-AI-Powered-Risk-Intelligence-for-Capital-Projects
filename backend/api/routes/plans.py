"""Mitigation planning. Keel proposes, a person decides."""

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.deps import forecaster, protected
from repositories import PlanRepo
from services.forecasting import ForecastService

router = APIRouter(prefix="/api/plans", tags=["plans"])


class PlanRequest(BaseModel):
    budget: float = Field(gt=0, le=1e9)


class PlanDecision(BaseModel):
    status: Literal["approved", "rejected"]
    note: Optional[str] = Field(default=None, max_length=2000)


@router.get("")
def list_plans(service: ForecastService = Depends(forecaster)) -> Dict[str, Any]:
    return {"plans": PlanRepo(service.db_path).list()}


@router.get("/frontier")
def get_frontier(service: ForecastService = Depends(forecaster)) -> Dict[str, Any]:
    """Best expected saving at increasing budgets."""
    return {"points": service.frontier(), "risk": service.portfolio_risk()}


@router.get("/preview")
def preview_plan(budget: float = Query(ge=0, le=1e9),
                 service: ForecastService = Depends(forecaster)) -> Dict[str, Any]:
    return service.plan(budget)


@router.post("", status_code=201, dependencies=[Depends(protected)])
def propose_plan(body: PlanRequest,
                 service: ForecastService = Depends(forecaster)) -> Dict[str, Any]:
    plan = service.plan(body.budget)
    if not plan["actions"]:
        raise HTTPException(422, "No action pays for itself within this budget.")
    repo = PlanRepo(service.db_path)
    return repo.get(repo.create(plan["budget"], plan["cost"], plan["expected_saving"],
                                plan["actions"]))


@router.post("/{plan_id}/decision", dependencies=[Depends(protected)])
def decide_plan(plan_id: int, body: PlanDecision,
                service: ForecastService = Depends(forecaster)) -> Dict[str, Any]:
    repo = PlanRepo(service.db_path)
    if repo.get(plan_id) is None:
        raise HTTPException(404, f"No plan {plan_id}.")
    if not repo.decide(plan_id, body.status, body.note):
        raise HTTPException(409, "This plan has already been decided.")
    return repo.get(plan_id)
