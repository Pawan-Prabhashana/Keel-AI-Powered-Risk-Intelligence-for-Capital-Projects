"""Shared request dependencies: services, access control and rate limiting."""

import secrets
import threading
import time
from collections import defaultdict, deque
from typing import Deque, Dict

from fastapi import Depends, HTTPException, Request

from config.settings import Settings
from services.forecasting import ForecastService
from services.memory_service import MemoryService


def settings(request: Request) -> Settings:
    return request.app.state.settings


def memory(config: Settings = Depends(settings)) -> MemoryService:
    return MemoryService(str(config.db_path))


def forecaster(config: Settings = Depends(settings)) -> ForecastService:
    return ForecastService(str(config.db_path))


class RateLimiter:
    """Sliding one-minute window per client, in memory."""

    def __init__(self, per_minute: int):
        self.per_minute = per_minute
        self._hits: Dict[str, Deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def check(self, client: str) -> float:
        """Records a request. Returns seconds to wait, or 0 when allowed."""
        now = time.monotonic()
        with self._lock:
            hits = self._hits[client]
            while hits and hits[0] <= now - 60:
                hits.popleft()
            if len(hits) >= self.per_minute:
                return 60 - (now - hits[0])
            hits.append(now)
            if len(self._hits) > 10_000:
                for key in [k for k, v in self._hits.items() if not v or v[-1] <= now - 60]:
                    del self._hits[key]
            return 0


def metered(request: Request, config: Settings = Depends(settings)) -> None:
    """Checks the API key, if one is set, and the caller's request rate."""
    if config.keel_api_key:
        scheme, _, token = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not secrets.compare_digest(
                token.encode(), config.keel_api_key.encode()):
            raise HTTPException(401, "Missing or wrong API key.",
                                headers={"WWW-Authenticate": "Bearer"})
    wait = request.app.state.limiter.check(request.client.host if request.client else "unknown")
    if wait:
        raise HTTPException(429, "Too many requests. Try again shortly.",
                            headers={"Retry-After": str(int(wait) + 1)})


def protected(request: Request, config: Settings = Depends(settings)) -> None:
    """Guards every endpoint that changes shared data."""
    if config.read_only:
        raise HTTPException(403, "This is a read-only demo.")
    metered(request, config)
