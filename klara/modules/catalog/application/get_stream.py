"""Lazy stream resolution with early refresh (06_states §9.5)."""

from __future__ import annotations

from uuid import UUID

from klara.modules.catalog.application.ports import SourceGateway, TrackRepository
from klara.modules.catalog.domain.errors import TrackNotFound, TrackNotPlayable
from klara.platform.db.uow import UnitOfWorkFactory
from klara.providers.base import ProviderRef, StreamDescriptor


class GetStream:
    def __init__(
        self,
        *,
        unit_of_work: UnitOfWorkFactory,
        tracks: TrackRepository,
        gateway: SourceGateway,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._tracks = tracks
        self._gateway = gateway

    async def execute(self, track_id: UUID, *, force_refresh: bool = False) -> StreamDescriptor:
        async with self._unit_of_work() as uow:
            found = await self._tracks.by_ids(uow.connection, [track_id])
        if not found:
            raise TrackNotFound(str(track_id))
        track = found[0]
        if not track.playable:
            raise TrackNotPlayable(track.title)
        ref = ProviderRef(provider=track.provider, external_id=track.external_id, url=track.url)
        return await self._gateway.stream(ref, force_refresh=force_refresh)

    async def from_source(
        self, *, provider: str, external_id: str, url: str, force_refresh: bool = False
    ) -> StreamDescriptor:
        """No database read: this path keeps music flowing during an outage (10.8)."""
        ref = ProviderRef(provider=provider, external_id=external_id, url=url)
        return await self._gateway.stream(ref, force_refresh=force_refresh)
