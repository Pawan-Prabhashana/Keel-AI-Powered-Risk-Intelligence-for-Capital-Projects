"""Monitoring passes."""

import asyncio
import logging
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from starlette.concurrency import run_in_threadpool

from api.deps import memory, protected
from services.memory_service import MemoryService
from services.monitor import PassInProgress

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/runs", tags=["runs"])


@router.get("")
def list_runs(limit: int = Query(50, ge=1, le=200),
              store: MemoryService = Depends(memory)) -> Dict[str, Any]:
    return {"runs": store.list_runs(limit=limit)}


@router.get("/{run_id}")
def get_run(run_id: int, store: MemoryService = Depends(memory)) -> Dict[str, Any]:
    run = store.get_run(run_id)
    if run is None:
        raise HTTPException(404, f"No run {run_id}.")
    return {**run, "findings": store.findings.list_for_run(run_id)}


@router.post("", status_code=202, dependencies=[Depends(protected)])
async def start_run(request: Request) -> Dict[str, Any]:
    """Starts a pass in the background. Poll GET /api/runs/{id} for the result."""
    monitor = request.app.state.monitor
    try:
        run_id = await run_in_threadpool(monitor.begin)
    except PassInProgress as error:
        raise HTTPException(409, str(error)) from error

    async def work() -> None:
        try:
            await run_in_threadpool(monitor.execute, run_id)
        except Exception:
            # Already logged and recorded on the run row.
            logger.info("Pass %s ended with an error", run_id)

    task = asyncio.create_task(work())
    request.app.state.tasks.add(task)
    task.add_done_callback(request.app.state.tasks.discard)
    return {"id": run_id, "status": "running"}
