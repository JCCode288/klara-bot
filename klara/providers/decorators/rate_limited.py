"""Provider politeness, part 2: a token bucket per provider (04_player §7.2)."""

from __future__ import annotations

import asyncio

from klara.platform.clock import Clock
from klara.providers.base import (
    Capability,
    ProviderRef,
    ResolvedItem,
    SourceProvider,
    StreamDescriptor,
    TrackCandidate,
)


class TokenBucket:
    def __init__(self, clock: Clock, *, rate_per_second: float, burst: int) -> None:
        self._clock = clock
        self._rate = rate_per_second
        self._capacity = float(burst)
        self._tokens = float(burst)
        self._updated_at = clock.monotonic()
        self._lock = asyncio.Lock()

    async def take(self) -> None:
        async with self._lock:
            while True:
                self._refill()
                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return
                await asyncio.sleep((1.0 - self._tokens) / self._rate)

    def _refill(self) -> None:
        now = self._clock.monotonic()
        self._tokens = min(self._capacity, self._tokens + (now - self._updated_at) * self._rate)
        self._updated_at = now


class RateLimited:
    def __init__(
        self, inner: SourceProvider, *, clock: Clock, rate_per_second: float, burst: int
    ) -> None:
        self._inner = inner
        self._bucket = TokenBucket(clock, rate_per_second=rate_per_second, burst=burst)

    @property
    def id(self) -> str:
        return self._inner.id

    @property
    def capabilities(self) -> Capability:
        return self._inner.capabilities

    def can_handle(self, url: str) -> bool:
        return self._inner.can_handle(url)

    async def search(self, query: str, limit: int) -> list[TrackCandidate]:
        await self._bucket.take()
        return await self._inner.search(query, limit)

    async def resolve(self, url: str) -> ResolvedItem:
        await self._bucket.take()
        return await self._inner.resolve(url)

    async def stream(self, ref: ProviderRef) -> StreamDescriptor:
        await self._bucket.take()
        return await self._inner.stream(ref)
