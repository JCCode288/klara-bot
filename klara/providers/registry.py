"""URL routing as a Chain of Responsibility (04_player §7.2).

Order matters: metadata providers (Spotify, later) come before yt-dlp, and the direct
HTTP provider is the last link. Plain text queries go to the configured search provider.
"""

from __future__ import annotations

from collections.abc import Iterator

from klara.platform.errors import NothingResolved, ProviderError
from klara.providers.base import Capability, SourceProvider


class ProviderRegistry:
    def __init__(self, providers: tuple[SourceProvider, ...], *, search_provider_id: str) -> None:
        if not providers:
            raise ValueError("at least one provider is required")
        self._providers = providers
        self._by_id = {provider.id: provider for provider in providers}
        self._search_provider_id = search_provider_id

    def for_url(self, url: str) -> SourceProvider:
        for provider in self._providers:
            if provider.can_handle(url):
                return provider
        raise NothingResolved(f"no provider handles {url}")

    def for_search(self, provider_id: str | None = None) -> SourceProvider:
        provider = self._by_id.get(provider_id or self._search_provider_id)
        if provider is None or not provider.capabilities & Capability.SEARCH:
            raise ProviderError(
                provider_id or self._search_provider_id, "cannot search", permanent=True
            )
        return provider

    def by_id(self, provider_id: str) -> SourceProvider:
        provider = self._by_id.get(provider_id)
        if provider is None:
            raise ProviderError(provider_id, "unknown provider", permanent=True)
        return provider

    def __iter__(self) -> Iterator[SourceProvider]:
        return iter(self._providers)
