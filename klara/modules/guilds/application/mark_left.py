from __future__ import annotations

from klara.modules.guilds.application.ports import GuildRepository
from klara.modules.guilds.events import GuildLeft
from klara.platform.clock import Clock
from klara.platform.db.uow import UnitOfWorkFactory
from klara.platform.errors import NotFound
from klara.platform.events.envelope import envelope_for


class MarkGuildLeft:
    def __init__(
        self, *, unit_of_work: UnitOfWorkFactory, guilds: GuildRepository, clock: Clock
    ) -> None:
        self._unit_of_work = unit_of_work
        self._guilds = guilds
        self._clock = clock

    async def execute(self, guild_id: int) -> None:
        async with self._unit_of_work() as uow:
            guild = await self._guilds.by_id(uow.connection, guild_id)
            if guild is None:
                raise NotFound(f"guild {guild_id}")
            guild.mark_left(at=self._clock.now())
            await self._guilds.save(uow.connection, guild)
            uow.record(
                envelope_for(GuildLeft(name=guild.name), clock=self._clock, guild_id=guild_id)
            )
