"""Add resolved tracks to a guild's queue (07_runtime_patterns §10.1 step 7)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal

from klara.modules.playback.application.ports import QueueRepository, TrackRef
from klara.modules.playback.domain.queue import Queue, QueueItem, QueueSource
from klara.modules.playback.events import QueueChanged, SongRequested
from klara.platform.clock import Clock
from klara.platform.context import Ctx
from klara.platform.db.write_session import WriteSessionFactory
from klara.platform.events.envelope import envelope_for

Mode = Literal["append", "next", "replace"]


class EnqueueTracks:
    def __init__(
        self, *, write_session: WriteSessionFactory, queues: QueueRepository, clock: Clock
    ) -> None:
        self._write_session = write_session
        self._queues = queues
        self._clock = clock

    async def execute(
        self,
        ctx: Ctx,
        *,
        guild_id: int,
        queue: Queue,
        refs: Sequence[TrackRef],
        source: QueueSource,
        mode: Mode = "append",
    ) -> tuple[QueueItem, ...]:
        if mode == "replace":
            queue.clear()
        added: list[QueueItem] = []
        for ref in refs if mode != "next" else reversed(list(refs)):
            item = QueueItem.create(
                track_id=ref.track_id,
                recording_id=ref.recording_id,
                title=ref.title,
                artist=ref.artist,
                duration_ms=ref.duration_ms,
                added_by=ctx.user_id,
                source=source,
                origin_track_id=ref.origin_track_id,
                playlist_id=ref.playlist_id,
            )
            added.append(queue.insert_next(item) if mode == "next" else queue.append(item))

        async with self._write_session() as session:
            if session.persists:
                await self._queues.replace(session.connection, guild_id, queue.items)
            for item in added:
                session.record(
                    envelope_for(
                        SongRequested(
                            track_id=str(item.track_id),
                            recording_id=str(item.recording_id),
                            source=str(item.source),
                            origin_track_id=str(item.origin_track_id)
                            if item.origin_track_id
                            else None,
                            playlist_id=str(item.playlist_id) if item.playlist_id else None,
                        ),
                        clock=self._clock,
                        guild_id=guild_id,
                        user_id=ctx.user_id,
                        correlation_id=ctx.correlation_id,
                    )
                )
            session.record(
                envelope_for(
                    QueueChanged(
                        op=mode,
                        item_ids=tuple(str(item.item_id) for item in added),
                        size=len(queue),
                    ),
                    clock=self._clock,
                    guild_id=guild_id,
                    user_id=ctx.user_id,
                    correlation_id=ctx.correlation_id,
                )
            )
        return tuple(added)
