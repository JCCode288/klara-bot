"""catalog ports.

`SourceGateway` is the seam to `klara.providers`: those DTOs are the provider contract
from 04_player §7.2 and are the only external shapes allowed past the ACL.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol
from uuid import UUID

from psycopg import AsyncConnection

from klara.modules.catalog.domain.recording import Recording
from klara.modules.catalog.domain.track import Track
from klara.providers.base import ProviderRef, ResolvedItem, StreamDescriptor, TrackCandidate


class TrackRepository(Protocol):
    async def by_ids(
        self, conn: AsyncConnection[object], track_ids: Sequence[UUID]
    ) -> list[Track]: ...

    async def by_external(
        self, conn: AsyncConnection[object], *, provider: str, external_id: str
    ) -> Track | None: ...

    async def add(self, conn: AsyncConnection[object], track: Track) -> Track: ...

    async def update(self, conn: AsyncConnection[object], track: Track) -> None: ...


class RecordingRepository(Protocol):
    async def by_ids(
        self, conn: AsyncConnection[object], recording_ids: Sequence[UUID]
    ) -> list[Recording]: ...

    async def by_isrc(self, conn: AsyncConnection[object], isrc: str) -> Recording | None: ...

    async def add(self, conn: AsyncConnection[object], recording: Recording) -> None: ...

    async def update(self, conn: AsyncConnection[object], recording: Recording) -> None: ...

    async def remove(self, conn: AsyncConnection[object], recording_id: UUID) -> None: ...


class SourceGateway(Protocol):
    async def search(
        self, query: str, *, limit: int, provider_id: str | None = None
    ) -> list[TrackCandidate]: ...

    async def resolve_url(self, url: str) -> ResolvedItem: ...

    async def stream(
        self, ref: ProviderRef, *, force_refresh: bool = False
    ) -> StreamDescriptor: ...

    def is_playable(self, provider_id: str) -> bool: ...
