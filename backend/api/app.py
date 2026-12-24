"""Application factory.

    uvicorn api.app:create_app --factory
"""

import asyncio
import contextlib
import logging
import time
import uuid
from typing import AsyncIterator, Optional

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from agents.assistant import Assistant
from agents.panel import RiskPanel
from api.deps import RateLimiter
from api.routes import assistant, plans, portfolio, reviews, runs, system
from config.settings import Settings, get_settings
from demo.seed import seed
from services.monitor import MonitorService, PassInProgress
from utils.db import ensure_database

logger = logging.getLogger("keel")


def _prepare(settings: Settings, monitor: MonitorService) -> None:
    created = ensure_database(str(settings.db_path))
    if created and settings.load_demo_data:
        logger.info("Building the demo portfolio")
        seed(settings)
    interrupted = monitor.recover()
    if interrupted:
        logger.warning("Closed %s interrupted run(s)", interrupted)
    # The first simulation is the slow one; do it before traffic arrives.
    monitor.forecaster.summaries()


async def _schedule(monitor: MonitorService, hours: float) -> None:
    while True:
        await asyncio.sleep(hours * 3600)
        try:
            await run_in_threadpool(monitor.run)
        except PassInProgress:
            logger.info("Skipped a scheduled pass: one is already running")
        except Exception:
            logger.exception("A scheduled pass failed")


def create_app(settings: Optional[Settings] = None) -> FastAPI:
    settings = settings or get_settings()
    logging.basicConfig(level=settings.log_level.upper(),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    monitor = MonitorService(settings, RiskPanel(settings) if settings.llm_enabled else None)

    @contextlib.asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await run_in_threadpool(_prepare, settings, monitor)
        if settings.monitor_interval_hours and not settings.read_only:
            app.state.tasks.add(asyncio.create_task(
                _schedule(monitor, settings.monitor_interval_hours)))
        yield
        for task in list(app.state.tasks):
            task.cancel()

    app = FastAPI(title="Keel", version="2.0.0", lifespan=lifespan,
                  description="Delivery risk intelligence for capital projects.")
    app.state.settings = settings
    app.state.monitor = monitor
    app.state.assistant = Assistant(settings)
    app.state.limiter = RateLimiter(settings.requests_per_minute)
    app.state.tasks = set()

    if settings.allowed_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.allowed_origins,
                           allow_methods=["GET", "POST"],
                           allow_headers=["Authorization", "Content-Type"])

    @app.middleware("http")
    async def observe(request: Request, call_next):
        request_id = uuid.uuid4().hex[:12]
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled error on %s %s [%s]", request.method, request.url.path,
                             request_id)
            response = JSONResponse(
                {"detail": f"Something went wrong on the server. Reference: {request_id}."}, 500)
        if request.url.path not in ("/health", "/ready"):
            logger.info("%s %s %s %.0fms [%s]", request.method, request.url.path,
                        response.status_code, 1000 * (time.perf_counter() - started), request_id)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    for module in (system, portfolio, reviews, runs, plans, assistant):
        app.include_router(module.router)
    return app
