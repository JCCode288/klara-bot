"""Provider RED metrics: call counts, errors by type, duration per operation."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TypeVar

from klara.platform.observability.metrics import Metrics
from klara.providers.base import (
    Capability,
    ProviderRef,
    ResolvedItem,
    SourceProvider,
    StreamDescriptor,
    TrackCandidate,
)

R = TypeVar("R")


class MeteredProvider:
    def __init__(self, inner: SourceProvider, *, metrics: Metrics) -> None:
        self._inner = inner
        self._metrics = metrics

    @property
    def id(self) -> str:
        return self._inner.id

    @property
    def capabilities(self) -> Capability:
        return self._inner.capabilities

    def can_handle(self, url: str) -> bool:
        return self._inner.can_handle(url)

    async def search(self, query: str, limit: int) -> list[TrackCandidate]:
        return await self._measure("search", lambda: self._inner.search(query, limit))

    async def resolve(self, url: str) -> ResolvedItem:
        return await self._measure("resolve", lambda: self._inner.resolve(url))

    async def stream(self, ref: ProviderRef) -> StreamDescriptor:
        return await self._measure("stream", lambda: self._inner.stream(ref))

    async def _measure(self, operation: str, call: Callable[[], Awaitable[R]]) -> R:
        labels = {"provider": self.id, "operation": operation}
        self._metrics.increment("klara_provider_calls", labels)
        try:
            with self._metrics.latency("klara_provider_duration_seconds", labels):
                return await call()
        except Exception as exc:
            self._metrics.increment(
                "klara_provider_errors", {**labels, "error": type(exc).__name__}
            )
            raise
