"""Provider politeness: caching, rate limiting, breaker, SSRF guard (04_player §7.2)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from klara.platform.clock import FrozenClock
from klara.platform.config import ProviderSettings
from klara.platform.errors import ProviderError, ProviderUnavailable
from klara.providers.base import (
    Capability,
    ProviderRef,
    ResolvedItem,
    StreamDescriptor,
    TrackCandidate,
)
from klara.providers.decorators.caching import Caching
from klara.providers.decorators.circuit_breaker import BreakerState, CircuitBreaker
from klara.providers.decorators.rate_limited import TokenBucket
from klara.providers.http_direct import HttpDirectProvider
from klara.providers.registry import ProviderRegistry

SETTINGS = ProviderSettings(
    resolver_pool_size=2,
    search_ttl_s=100,
    metadata_ttl_s=1000,
    negative_ttl_s=10,
    descriptor_margin_s=300,
    rate_per_second=2.0,
    rate_burst=2,
    breaker_failures=3,
    breaker_window_s=60.0,
    breaker_probe_after_s=30.0,
    search_result_limit=5,
    max_duration_s=3600,
    allowed_url_schemes=("http", "https"),
)


class StubProvider:
    id = "stub"
    capabilities = Capability.SEARCH | Capability.URL | Capability.STREAM

    def __init__(self, *, error: Exception | None = None, expires_in_s: int | None = None) -> None:
        self.searches = 0
        self.streams = 0
        self.error = error
        self.expires_in_s = expires_in_s

    def can_handle(self, url: str) -> bool:
        return True

    async def search(self, query: str, limit: int) -> list[TrackCandidate]:
        self.searches += 1
        if self.error is not None:
            raise self.error
        return [
            TrackCandidate(
                provider=self.id,
                external_id="x",
                title=query,
                artists=(),
                duration_ms=None,
                isrc=None,
                url="https://test/x",
            )
        ]

    async def resolve(self, url: str) -> ResolvedItem:
        return ResolvedItem(tracks=())

    async def stream(self, ref: ProviderRef) -> StreamDescriptor:
        self.streams += 1
        if self.error is not None:
            raise self.error
        expires_at = (
            datetime(2026, 11, 29, tzinfo=UTC) + timedelta(seconds=self.expires_in_s)
            if self.expires_in_s is not None
            else None
        )
        return StreamDescriptor(url="https://cdn/x", codec="opus", expires_at=expires_at)


def clock() -> FrozenClock:
    return FrozenClock(datetime(2026, 11, 29, tzinfo=UTC))


async def test_a_search_is_cached_until_its_ttl_expires() -> None:
    inner = StubProvider()
    frozen = clock()
    provider = Caching(inner, settings=SETTINGS, clock=frozen)

    await provider.search("tabun", 5)
    await provider.search("TABUN", 5)
    assert inner.searches == 1, "the cache key is case-insensitive"

    frozen.advance(SETTINGS.search_ttl_s + 1)
    await provider.search("tabun", 5)
    assert inner.searches == 2


async def test_a_failure_is_cached_briefly_and_then_retried() -> None:
    inner = StubProvider(error=ProviderError("stub", "boom"))
    frozen = clock()
    provider = Caching(inner, settings=SETTINGS, clock=frozen)

    for _ in range(3):
        with pytest.raises(ProviderError):
            await provider.search("q", 5)
    assert inner.searches == 1

    frozen.advance(SETTINGS.negative_ttl_s + 1)
    with pytest.raises(ProviderError):
        await provider.search("q", 5)
    assert inner.searches == 2


async def test_a_descriptor_is_dropped_before_it_expires() -> None:
    inner = StubProvider(expires_in_s=SETTINGS.descriptor_margin_s + 60)
    frozen = clock()
    provider = Caching(inner, settings=SETTINGS, clock=frozen)
    ref = ProviderRef(provider="stub", external_id="x", url="https://test/x")

    await provider.stream(ref)
    await provider.stream(ref)
    assert inner.streams == 1

    frozen.advance(61)  # inside the 5-minute safety margin
    await provider.stream(ref)
    assert inner.streams == 2


async def test_invalidating_a_descriptor_forces_a_fresh_resolve() -> None:
    inner = StubProvider(expires_in_s=10_000)
    provider = Caching(inner, settings=SETTINGS, clock=clock())
    ref = ProviderRef(provider="stub", external_id="x", url="https://test/x")

    await provider.stream(ref)
    provider.invalidate_stream(ref)
    await provider.stream(ref)
    assert inner.streams == 2


async def test_the_breaker_opens_then_probes() -> None:
    inner = StubProvider(error=ProviderError("stub", "boom"))
    frozen = clock()
    breaker = CircuitBreaker(
        inner,
        clock=frozen,
        failures=SETTINGS.breaker_failures,
        window_s=SETTINGS.breaker_window_s,
        probe_after_s=SETTINGS.breaker_probe_after_s,
    )

    for _ in range(SETTINGS.breaker_failures):
        with pytest.raises(ProviderError):
            await breaker.search("q", 1)
    assert breaker.state is BreakerState.OPEN

    with pytest.raises(ProviderUnavailable):
        await breaker.search("q", 1)
    assert inner.searches == SETTINGS.breaker_failures, "an open breaker calls nobody"

    frozen.advance(SETTINGS.breaker_probe_after_s + 1)
    assert breaker.state is BreakerState.HALF_OPEN
    inner.error = None
    await breaker.search("q", 1)
    assert breaker.state is BreakerState.CLOSED


async def test_a_permanently_gone_video_does_not_open_the_breaker() -> None:
    inner = StubProvider(error=ProviderError("stub", "video unavailable", permanent=True))
    breaker = CircuitBreaker(inner, clock=clock(), failures=2, window_s=60.0, probe_after_s=30.0)
    for _ in range(5):
        with pytest.raises(ProviderError):
            await breaker.search("q", 1)
    assert breaker.state is BreakerState.CLOSED


async def test_the_token_bucket_limits_the_rate() -> None:
    frozen = clock()
    bucket = TokenBucket(frozen, rate_per_second=2.0, burst=2)
    await bucket.take()
    await bucket.take()
    frozen.advance(1.0)  # one second refills two tokens
    await bucket.take()


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/stream.mp3",
        "http://localhost/stream.mp3",
        "http://10.0.0.5/stream.mp3",
        "http://169.254.1.1/stream.mp3",
        "file:///etc/passwd",
    ],
)
async def test_private_and_non_http_targets_are_blocked(url: str) -> None:
    provider = HttpDirectProvider()
    with pytest.raises(ProviderError):
        await provider.resolve(url)


def test_the_registry_routes_a_url_to_the_first_provider_that_handles_it() -> None:
    http_direct = HttpDirectProvider()
    stub = StubProvider()
    registry = ProviderRegistry((stub, http_direct), search_provider_id="stub")
    assert registry.for_url("https://example.com/song.mp3") is stub
    assert registry.for_search() is stub
    assert registry.by_id("http") is http_direct
