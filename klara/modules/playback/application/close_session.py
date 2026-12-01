from __future__ import annotations

from klara.modules.playback.application.ports import (
    NowPlayingRepository,
    VoiceSessionRepository,
)
from klara.modules.playback.domain.session import SessionEndReason, VoiceSession
from klara.modules.playback.events import SessionEnded
from klara.platform.clock import Clock
from klara.platform.context import Ctx
from klara.platform.db.write_session import WriteSessionFactory
from klara.platform.events.envelope import envelope_for


class CloseVoiceSession:
    def __init__(
        self,
        *,
        write_session: WriteSessionFactory,
        sessions: VoiceSessionRepository,
        now_playing: NowPlayingRepository,
        clock: Clock,
    ) -> None:
        self._write_session = write_session
        self._sessions = sessions
        self._now_playing = now_playing
        self._clock = clock

    async def execute(self, ctx: Ctx, *, session: VoiceSession, reason: SessionEndReason) -> None:
        now = self._clock.now()
        session.close(at=now, reason=reason)
        async with self._write_session() as write:
            if write.persists:
                await self._sessions.close(
                    write.connection,
                    session_id=session.session_id,
                    ended_at=now,
                    end_reason=str(reason),
                )
                await self._now_playing.clear(write.connection, session.guild_id)
            write.record(
                envelope_for(
                    SessionEnded(
                        session_id=str(session.session_id),
                        channel_id=session.channel_id,
                        end_reason=str(reason),
                    ),
                    clock=self._clock,
                    guild_id=session.guild_id,
                    user_id=ctx.user_id,
                    correlation_id=ctx.correlation_id,
                )
            )
