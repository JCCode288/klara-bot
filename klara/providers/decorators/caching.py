"""Provider politeness, part 1: cache everything with the TTLs from 04_player §7.2.

Search 24 h, resolved metadata 30 d, stream descriptors until `expires_at − margin`,
negative results 10 min.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, cast

from klara.platform.clock import Clock
from klara.platform.config import ProviderSettings
from klara.platform.errors import ProviderError
from klara.providers.base import (
    Capability,
    ProviderRef,
    ResolvedItem,
    SourceProvider,
    StreamDescriptor,
    TrackCandidate,
)


@dataclass(slots=True)
class _Entry[T]:
    value: T | None
    error: str | None
    expires_at_monotonic: float


class _Cache:
    def __init__(self, clock: Clock, *, max_entries: int = 4096) -> None:
        self._clock = clock
        self._entries: dict[str, _Entry[Any]] = {}
        self._max_entries = max_entries

    def get(self, key: str) -> _Entry[Any] | None:
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry.expires_at_monotonic <= self._clock.monotonic():
            del self._entries[key]
            return None
        return entry

    def put(self, key: str, *, value: Any = None, error: str | None = None, ttl_s: float) -> None:
        if len(self._entries) >= self._max_entries:
            self._evict_expired()
        self._entries[key] = _Entry(
            value=value, error=error, expires_at_monotonic=self._clock.monotonic() + ttl_s
        )

    def drop(self, key: str) -> None:
        self._entries.pop(key, None)

    def _evict_expired(self) -> None:
        now = self._clock.monotonic()
        stale = [key for key, entry in self._entries.items() if entry.expires_at_monotonic <= now]
        for key in stale:
            del self._entries[key]
        if not stale:
            self._entries.clear()


class Caching:
    def __init__(self, inner: SourceProvider, *, settings: ProviderSettings, clock: Clock) -> None:
        self._inner = inner
        self._settings = settings
        self._clock = clock
        self._cache = _Cache(clock)

    @property
    def id(self) -> str:
        return self._inner.id

    @property
    def capabilities(self) -> Capability:
        return self._inner.capabilities

    def can_handle(self, url: str) -> bool:
        return self._inner.can_handle(url)

    async def search(self, query: str, limit: int) -> list[TrackCandidate]:
        key = f"search:{limit}:{query.casefold()}"
        return await self._through(
            key, self._settings.search_ttl_s, lambda: self._inner.search(query, limit)
        )

    async def resolve(self, url: str) -> ResolvedItem:
        return await self._through(
            f"resolve:{url}", self._settings.metadata_ttl_s, lambda: self._inner.resolve(url)
        )

    async def stream(self, ref: ProviderRef) -> StreamDescriptor:
        key = f"stream:{ref.provider}:{ref.external_id}"
        cached = self._cache.get(key)
        if cached is not None:
            if cached.error is not None:
                raise ProviderError(self.id, cached.error)
            return cast(StreamDescriptor, cached.value)
        try:
            descriptor = await self._inner.stream(ref)
        except ProviderError as exc:
            self._cache.put(key, error=str(exc), ttl_s=self._settings.negative_ttl_s)
            raise
        self._cache.put(key, value=descriptor, ttl_s=self._descriptor_ttl_s(descriptor))
        return descriptor

    def invalidate_stream(self, ref: ProviderRef) -> None:
        """A 403 on open means the descriptor is dead before its stated expiry (§9.5)."""
        self._cache.drop(f"stream:{ref.provider}:{ref.external_id}")

    def _descriptor_ttl_s(self, descriptor: StreamDescriptor) -> float:
        if descriptor.expires_at is None:
            return float(self._settings.descriptor_margin_s)
        remaining = descriptor.expires_at - self._clock.now()
        usable = remaining - timedelta(seconds=self._settings.descriptor_margin_s)
        return max(usable.total_seconds(), 0.0)

    async def _through(self, key: str, ttl_s: float, call: Callable[[], Awaitable[Any]]) -> Any:
        cached = self._cache.get(key)
        if cached is not None:
            if cached.error is not None:
                raise ProviderError(self.id, cached.error)
            return cached.value
        try:
            value = await call()
        except ProviderError as exc:
            self._cache.put(key, error=str(exc), ttl_s=self._settings.negative_ttl_s)
            raise
        self._cache.put(key, value=value, ttl_s=ttl_s)
        return value
