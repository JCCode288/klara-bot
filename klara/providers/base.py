"""Provider contract (04_player §7.2). Frozen DTOs only; no provider payloads."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from enum import Flag, auto
from typing import Protocol


class Capability(Flag):
    SEARCH = auto()
    URL = auto()
    COLLECTION = auto()
    STREAM = auto()
    METADATA_ONLY = auto()


@dataclass(frozen=True, slots=True)
class ProviderRef:
    provider: str
    external_id: str
    url: str


@dataclass(frozen=True, slots=True)
class TrackCandidate:
    provider: str
    external_id: str
    title: str
    artists: tuple[str, ...]
    duration_ms: int | None
    isrc: str | None
    url: str
    thumbnail: str | None = None
    is_live: bool = False

    @property
    def ref(self) -> ProviderRef:
        return ProviderRef(provider=self.provider, external_id=self.external_id, url=self.url)

    @property
    def artist_text(self) -> str:
        return ", ".join(self.artists)


@dataclass(frozen=True, slots=True)
class ResolvedItem:
    """A single track or a collection (playlist, album) from one provider."""

    tracks: tuple[TrackCandidate, ...]
    collection_title: str | None = None
    collection_id: str | None = None

    @property
    def is_collection(self) -> bool:
        return self.collection_id is not None


@dataclass(frozen=True, slots=True)
class StreamDescriptor:
    url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    codec: str | None = None
    expires_at: datetime | None = None
    is_live: bool = False

    @property
    def is_opus(self) -> bool:
        return (self.codec or "").lower() == "opus"


class SourceProvider(Protocol):
    # Read-only members, so a class attribute (`id = "ytdlp"`) and a decorator's
    # delegating property both satisfy the contract.
    @property
    def id(self) -> str: ...

    @property
    def capabilities(self) -> Capability: ...

    def can_handle(self, url: str) -> bool: ...

    async def search(self, query: str, limit: int) -> list[TrackCandidate]: ...

    async def resolve(self, url: str) -> ResolvedItem: ...

    async def stream(self, ref: ProviderRef) -> StreamDescriptor: ...
