"""Keep the `now_playing` row in step with pause/resume (05_data §8.3)."""

from __future__ import annotations

from klara.modules.playback.application.ports import NowPlayingRepository
from klara.modules.playback.domain.play import Play
from klara.platform.clock import Clock
from klara.platform.db.write_session import WriteSessionFactory


class UpdateNowPlaying:
    def __init__(
        self,
        *,
        write_session: WriteSessionFactory,
        now_playing: NowPlayingRepository,
        clock: Clock,
        instance: str,
    ) -> None:
        self._write_session = write_session
        self._now_playing = now_playing
        self._clock = clock
        self._instance = instance

    async def execute(self, *, guild_id: int, play: Play, state: str) -> None:
        async with self._write_session() as write:
            if not write.persists:
                return
            await self._now_playing.upsert(
                write.connection,
                guild_id=guild_id,
                play_id=play.play_id,
                track_id=play.item.track_id,
                state=state,
                started_at=play.started_at,
                paused_ms=int(play.paused_total.total_seconds() * 1000),
                owner_instance=self._instance,
            )
