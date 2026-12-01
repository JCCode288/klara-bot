"""Close a play: listeners, played time, end reason, and the queue it left behind."""

from __future__ import annotations

from collections.abc import Sequence

from klara.modules.playback.application.ports import NowPlayingRepository, QueueRepository
from klara.modules.playback.domain.exposure import Exposure
from klara.modules.playback.domain.play import Play
from klara.modules.playback.domain.queue import Queue
from klara.modules.playback.events import Listener, PlayEnded
from klara.platform.clock import Clock
from klara.platform.context import Ctx
from klara.platform.db.write_session import WriteSessionFactory
from klara.platform.events.envelope import envelope_for


class EndPlay:
    def __init__(
        self,
        *,
        write_session: WriteSessionFactory,
        now_playing: NowPlayingRepository,
        queues: QueueRepository,
        clock: Clock,
    ) -> None:
        self._write_session = write_session
        self._now_playing = now_playing
        self._queues = queues
        self._clock = clock

    async def execute(
        self,
        ctx: Ctx,
        *,
        guild_id: int,
        play: Play,
        played_ms: int,
        listeners: Sequence[Exposure],
        queue: Queue,
    ) -> None:
        async with self._write_session() as write:
            if write.persists:
                await self._now_playing.clear(write.connection, guild_id)
                await self._queues.replace(write.connection, guild_id, queue.items)
            write.record(
                envelope_for(
                    PlayEnded(
                        play_id=str(play.play_id),
                        session_id=str(play.session_id),
                        track_id=str(play.item.track_id),
                        recording_id=str(play.item.recording_id),
                        played_ms=played_ms,
                        end_reason=str(play.end_reason),
                        loop_index=play.loop_index,
                        listeners=tuple(
                            Listener(user_id=item.user_id, exposure_ms=item.exposure_ms)
                            for item in listeners
                        ),
                        skipped_by=play.skipped_by,
                    ),
                    clock=self._clock,
                    guild_id=guild_id,
                    user_id=play.item.added_by,
                    correlation_id=ctx.correlation_id,
                )
            )
