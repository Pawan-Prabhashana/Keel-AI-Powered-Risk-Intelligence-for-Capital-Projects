"""Health, status and the model card."""

import sqlite3
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from api.deps import memory, settings
from config.settings import Settings
from ml import predictor
from ml.mitigation import ASSUMPTIONS
from ml.schedule import ACTIVITY_SIGMA, EVENT_IMPACT_DAYS, SUPPLIER_CORRELATION
from services.memory_service import MemoryService

router = APIRouter(tags=["system"])


@router.get("/health")
def health() -> Dict[str, str]:
    """The process is up."""
    return {"status": "ok"}


@router.get("/ready")
def ready(store: MemoryService = Depends(memory)) -> Dict[str, str]:
    """The database and the model can both be read."""
    try:
        store.runs.count()
        predictor.get_model()
    except (sqlite3.Error, OSError, RuntimeError) as error:
        raise HTTPException(503, f"Not ready: {type(error).__name__}") from error
    return {"status": "ready"}


@router.get("/api/status")
def status(config: Settings = Depends(settings),
           store: MemoryService = Depends(memory)) -> Dict[str, Any]:
    """What the console header needs, cheap enough to poll."""
    return {
        "assistant": config.anthropic_model if config.llm_enabled else "offline",
        "web_agents": config.llm_enabled,
        "read_only": config.read_only,
        "open_escalations": len(store.get_open_escalations(limit=200)),
        "latest_run": store.runs.latest(),
    }


@router.get("/api/model")
def model_card() -> Dict[str, Any]:
    return {
        "metrics": predictor.get_metrics(),
        "simulation": {
            "activity_sigma": ACTIVITY_SIGMA, "event_impact_days": EVENT_IMPACT_DAYS,
            "supplier_correlation": SUPPLIER_CORRELATION,
        },
        "mitigation_assumptions": ASSUMPTIONS,
    }
