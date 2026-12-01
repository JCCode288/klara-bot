"""Breaker: open after 5 failures in 60 s, half-open probe after 30 s (04_player §7.2).

While open, `/play` gets "source temporarily unavailable" instead of a 30 s wait.
"""

from __future__ import annotations

from collections import deque
from collections.abc import Awaitable, Callable
from enum import StrEnum
from typing import TypeVar

import structlog

from klara.platform.clock import Clock
from klara.platform.errors import ProviderError, ProviderUnavailable
from klara.providers.base import (
    Capability,
    ProviderRef,
    ResolvedItem,
    SourceProvider,
    StreamDescriptor,
    TrackCandidate,
)

log = structlog.get_logger(module="providers.breaker")

R = TypeVar("R")


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitBreaker:
    def __init__(
        self,
        inner: SourceProvider,
        *,
        clock: Clock,
        failures: int,
        window_s: float,
        probe_after_s: float,
    ) -> None:
        self._inner = inner
        self._clock = clock
        self._failures = failures
        self._window_s = window_s
        self._probe_after_s = probe_after_s
        self._recent: deque[float] = deque(maxlen=failures)
        self._opened_at: float | None = None

    @property
    def id(self) -> str:
        return self._inner.id

    @property
    def capabilities(self) -> Capability:
        return self._inner.capabilities

    @property
    def state(self) -> BreakerState:
        if self._opened_at is None:
            return BreakerState.CLOSED
        if self._clock.monotonic() - self._opened_at >= self._probe_after_s:
            return BreakerState.HALF_OPEN
        return BreakerState.OPEN

    def can_handle(self, url: str) -> bool:
        return self._inner.can_handle(url)

    async def search(self, query: str, limit: int) -> list[TrackCandidate]:
        return await self._guard(lambda: self._inner.search(query, limit))

    async def resolve(self, url: str) -> ResolvedItem:
        return await self._guard(lambda: self._inner.resolve(url))

    async def stream(self, ref: ProviderRef) -> StreamDescriptor:
        return await self._guard(lambda: self._inner.stream(ref))

    async def _guard(self, call: Callable[[], Awaitable[R]]) -> R:
        if self.state is BreakerState.OPEN:
            raise ProviderUnavailable(self.id, "source temporarily unavailable")
        try:
            result = await call()
        except ProviderError as exc:
            # A permanently gone video is not evidence that the provider is broken.
            if not exc.permanent:
                self._record_failure()
            raise
        self._record_success()
        return result

    def _record_failure(self) -> None:
        now = self._clock.monotonic()
        self._recent.append(now)
        within_window = [at for at in self._recent if now - at <= self._window_s]
        if len(within_window) >= self._failures:
            self._opened_at = now
            self._recent.clear()
            log.warning("breaker_open", provider=self.id)

    def _record_success(self) -> None:
        if self._opened_at is not None:
            log.info("breaker_closed", provider=self.id)
        self._opened_at = None
        self._recent.clear()
