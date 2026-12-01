"""❤️ / 👎 on the now-playing message. history owns the table; playback only publishes."""

from __future__ import annotations

from uuid import UUID

from klara.modules.playback.events import ReactionChanged
from klara.platform.clock import Clock
from klara.platform.context import Ctx
from klara.platform.db.write_session import WriteSessionFactory
from klara.platform.events.envelope import envelope_for


class RecordReaction:
    def __init__(self, *, write_session: WriteSessionFactory, clock: Clock) -> None:
        self._write_session = write_session
        self._clock = clock

    async def execute(
        self, ctx: Ctx, *, guild_id: int, play_id: UUID, recording_id: UUID, value: int
    ) -> None:
        if value not in (-1, 1):
            raise ValueError("a reaction is -1 or 1")
        async with self._write_session() as write:
            write.record(
                envelope_for(
                    ReactionChanged(
                        play_id=str(play_id), recording_id=str(recording_id), value=value
                    ),
                    clock=self._clock,
                    guild_id=guild_id,
                    user_id=ctx.user_id,
                    correlation_id=ctx.correlation_id,
                )
            )
