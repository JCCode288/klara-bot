"""Open a voice session: at most one per guild (06_states §9.1)."""

from __future__ import annotations

from klara.modules.playback.application.ports import VoiceSessionRepository
from klara.modules.playback.domain.session import VoiceSession
from klara.modules.playback.events import SessionStarted
from klara.platform.clock import Clock
from klara.platform.context import Ctx
from klara.platform.db.write_session import WriteSessionFactory
from klara.platform.events.envelope import envelope_for


class OpenVoiceSession:
    def __init__(
        self,
        *,
        write_session: WriteSessionFactory,
        sessions: VoiceSessionRepository,
        clock: Clock,
    ) -> None:
        self._write_session = write_session
        self._sessions = sessions
        self._clock = clock

    async def execute(self, ctx: Ctx, *, guild_id: int, channel_id: int) -> VoiceSession:
        now = self._clock.now()
        session = VoiceSession.open(guild_id=guild_id, channel_id=channel_id, at=now)
        async with self._write_session() as write:
            if write.persists:
                # A crashed process can leave a session open; close it before opening ours.
                await self._sessions.close_stale(write.connection, guild_id=guild_id, ended_at=now)
                await self._sessions.open(write.connection, session)
            write.record(
                envelope_for(
                    SessionStarted(session_id=str(session.session_id), channel_id=channel_id),
                    clock=self._clock,
                    guild_id=guild_id,
                    user_id=ctx.user_id,
                    correlation_id=ctx.correlation_id,
                )
            )
        return session
