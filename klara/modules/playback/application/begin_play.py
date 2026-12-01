"""Record that a song is on air: `now_playing` row + `play.started` (07_runtime §10.1)."""

from __future__ import annotations

from klara.modules.playback.application.ports import NowPlayingRepository, QueueRepository
from klara.modules.playback.domain.play import Play
from klara.modules.playback.domain.queue import Queue
from klara.modules.playback.events import PlayStarted
from klara.platform.clock import Clock
from klara.platform.context import Ctx
from klara.platform.db.write_session import WriteSessionFactory
from klara.platform.events.envelope import envelope_for


class BeginPlay:
    def __init__(
        self,
        *,
        write_session: WriteSessionFactory,
        now_playing: NowPlayingRepository,
        queues: QueueRepository,
        clock: Clock,
        instance: str,
    ) -> None:
        self._write_session = write_session
        self._now_playing = now_playing
        self._queues = queues
        self._clock = clock
        self._instance = instance

    async def execute(self, ctx: Ctx, *, guild_id: int, play: Play, queue: Queue) -> None:
        async with self._write_session() as write:
            if write.persists:
                await self._now_playing.upsert(
                    write.connection,
                    guild_id=guild_id,
                    play_id=play.play_id,
                    track_id=play.item.track_id,
                    state="playing",
                    started_at=play.started_at,
                    paused_ms=0,
                    owner_instance=self._instance,
                )
                await self._queues.replace(write.connection, guild_id, queue.items)
            write.record(
                envelope_for(
                    PlayStarted(
                        play_id=str(play.play_id),
                        session_id=str(play.session_id),
                        track_id=str(play.item.track_id),
                        recording_id=str(play.item.recording_id),
                        source=str(play.item.source),
                        requested_by=play.item.added_by,
                        loop_index=play.loop_index,
                    ),
                    clock=self._clock,
                    guild_id=guild_id,
                    user_id=play.item.added_by,
                    correlation_id=ctx.correlation_id,
                )
            )
