"""Persist the queue after the actor changed it (remove, move, clear, requeue)."""

from __future__ import annotations

from klara.modules.playback.application.ports import QueueRepository
from klara.modules.playback.domain.queue import Queue
from klara.modules.playback.events import QueueChanged
from klara.platform.clock import Clock
from klara.platform.context import Ctx
from klara.platform.db.write_session import WriteSessionFactory
from klara.platform.events.envelope import envelope_for


class EditQueue:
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
        op: str,
        item_ids: tuple[str, ...] = (),
    ) -> None:
        async with self._write_session() as session:
            if session.persists:
                await self._queues.replace(session.connection, guild_id, queue.items)
            session.record(
                envelope_for(
                    QueueChanged(op=op, item_ids=item_ids, size=len(queue)),
                    clock=self._clock,
                    guild_id=guild_id,
                    user_id=ctx.user_id,
                    correlation_id=ctx.correlation_id,
                )
            )
