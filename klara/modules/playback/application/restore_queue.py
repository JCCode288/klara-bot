"""Rebuild a guild's queue after a restart.

Stored rows carry IDs only; the titles come from catalog's facade in one batched call
(API composition, 03_modules §6.6). On a database outage the actor starts empty and the
user is told persistence is temporarily unavailable (10.8).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from uuid import UUID

import structlog

from klara.modules.playback.application.ports import (
    CatalogGateway,
    QueueRepository,
    SourceHint,
)
from klara.modules.playback.domain.queue import QueueItem
from klara.platform.db.uow import UnitOfWorkFactory
from klara.platform.errors import PersistenceUnavailable

log = structlog.get_logger(module="playback")


@dataclass(frozen=True, slots=True)
class RestoredQueue:
    items: tuple[QueueItem, ...] = ()
    hints: dict[UUID, SourceHint] = field(default_factory=dict)


class RestoreQueue:
    def __init__(
        self,
        *,
        unit_of_work: UnitOfWorkFactory,
        queues: QueueRepository,
        catalog: CatalogGateway,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._queues = queues
        self._catalog = catalog

    async def execute(self, guild_id: int) -> RestoredQueue:
        try:
            async with self._unit_of_work() as uow:
                rows = await self._queues.load(uow.connection, guild_id)
            if not rows:
                return RestoredQueue()
            refs = {
                ref.track_id: ref
                for ref in await self._catalog.tracks([row.track_id for row in rows])
            }
        except PersistenceUnavailable as exc:
            log.warning("queue_restore_degraded", guild_id=guild_id, error=str(exc))
            return RestoredQueue()

        restored: list[QueueItem] = []
        for row in rows:
            ref = refs.get(row.track_id)
            if ref is None:
                continue
            restored.append(
                QueueItem(
                    item_id=row.item_id,
                    track_id=row.track_id,
                    recording_id=ref.recording_id,
                    title=ref.title,
                    artist=ref.artist,
                    duration_ms=ref.duration_ms,
                    added_by=row.added_by,
                    source=row.source,
                    position=row.position,
                    origin_track_id=row.origin_track_id,
                    playlist_id=row.playlist_id,
                )
            )
        return RestoredQueue(
            items=tuple(restored),
            hints={ref.track_id: ref.hint for ref in refs.values() if ref.hint is not None},
        )
