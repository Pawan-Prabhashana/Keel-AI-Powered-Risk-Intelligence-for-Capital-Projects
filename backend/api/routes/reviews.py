"""The human side: escalations, decisions and what Keel learned from them."""

from typing import Any, Dict, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.deps import memory, protected
from services.memory_service import MemoryService

router = APIRouter(prefix="/api", tags=["reviews"])


class Feedback(BaseModel):
    decision: Literal["approved", "overridden", "dismissed"]
    reviewer_note: Optional[str] = Field(default=None, max_length=2000)
    corrected_is_material: Optional[bool] = None


@router.get("/escalations")
def get_escalations(limit: int = Query(50, ge=1, le=200),
                    store: MemoryService = Depends(memory)) -> Dict[str, Any]:
    return {"escalations": store.get_open_escalations(limit=limit)}


@router.get("/findings/{finding_id}")
def get_finding(finding_id: int, store: MemoryService = Depends(memory)) -> Dict[str, Any]:
    """A finding with its policy decision and full reasoning chain."""
    panel = store.get_escalation_with_reasoning(finding_id)
    if panel is None:
        raise HTTPException(404, f"No finding {finding_id}.")
    return panel


@router.post("/findings/{finding_id}/feedback", dependencies=[Depends(protected)])
def submit_feedback(finding_id: int, feedback: Feedback,
                    store: MemoryService = Depends(memory)) -> Dict[str, Any]:
    result = store.record_feedback(
        finding_id, feedback.decision, reviewer_note=feedback.reviewer_note,
        corrected_is_material=None if feedback.corrected_is_material is None
        else int(feedback.corrected_is_material))
    if result is None:
        raise HTTPException(404, f"No finding {finding_id}.")
    return result


@router.get("/learning")
def get_learning(store: MemoryService = Depends(memory)) -> Dict[str, Any]:
    return {**store.get_learning_summary(), "agreement": store.get_review_agreement()}
