"""SourceGateway implementation over the provider registry.

Only the caching decorator can drop a dead descriptor, so the composition root passes the
cache of each provider in; a forced refresh is routed there (06_states §9.5).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Protocol

from klara.providers.base import (
    Capability,
    ProviderRef,
    ResolvedItem,
    StreamDescriptor,
    TrackCandidate,
)
from klara.providers.registry import ProviderRegistry


class StreamCache(Protocol):
    def invalidate_stream(self, ref: ProviderRef) -> None: ...


class RegistrySourceGateway:
    def __init__(
        self, registry: ProviderRegistry, *, caches: Mapping[str, StreamCache] | None = None
    ) -> None:
        self._registry = registry
        self._caches = caches or {}

    async def search(
        self, query: str, *, limit: int, provider_id: str | None = None
    ) -> list[TrackCandidate]:
        provider = self._registry.for_search(provider_id)
        return await provider.search(query, limit)

    async def resolve_url(self, url: str) -> ResolvedItem:
        provider = self._registry.for_url(url)
        return await provider.resolve(url)

    async def stream(self, ref: ProviderRef, *, force_refresh: bool = False) -> StreamDescriptor:
        provider = self._registry.by_id(ref.provider)
        if force_refresh:
            cache = self._caches.get(ref.provider)
            if cache is not None:
                cache.invalidate_stream(ref)
        return await provider.stream(ref)

    def is_playable(self, provider_id: str) -> bool:
        provider = self._registry.by_id(provider_id)
        return bool(provider.capabilities & Capability.STREAM)
