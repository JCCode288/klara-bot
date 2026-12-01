"""Playback failures feed the availability machine (06_states §9.4)."""

from __future__ import annotations

from uuid import UUID

import structlog

from klara.modules.catalog.application.ports import TrackRepository
from klara.modules.catalog.domain.availability import Availability
from klara.modules.catalog.domain.errors import TrackNotFound
from klara.modules.catalog.events import TrackAvailabilityChanged
from klara.platform.clock import Clock
from klara.platform.db.uow import UnitOfWorkFactory
from klara.platform.events.envelope import envelope_for

log = structlog.get_logger(module="catalog")


class ReportPlaybackFailure:
    def __init__(
        self, *, unit_of_work: UnitOfWorkFactory, tracks: TrackRepository, clock: Clock
    ) -> None:
        self._unit_of_work = unit_of_work
        self._tracks = tracks
        self._clock = clock

    async def execute(
        self, track_id: UUID, *, reason: str, permanent: bool = False
    ) -> Availability:
        async with self._unit_of_work() as uow:
            found = await self._tracks.by_ids(uow.connection, [track_id])
            if not found:
                raise TrackNotFound(str(track_id))
            track = found[0]
            before = track.availability
            after = track.record_failure(at=self._clock.now(), permanent=permanent)
            await self._tracks.update(uow.connection, track)
            if after is not before:
                uow.record(
                    envelope_for(
                        TrackAvailabilityChanged(
                            track_id=str(track.track_id),
                            availability=str(after),
                            reason=reason[:200],
                        ),
                        clock=self._clock,
                    )
                )
        log.info(
            "track_failure", track_id=str(track_id), availability=str(after), permanent=permanent
        )
        return after
