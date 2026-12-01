"""Register a guild the bot is in, creating its settings row (06_states §9.9)."""

from __future__ import annotations

from klara.modules.guilds.application.ports import GuildRepository, SettingsRepository
from klara.modules.guilds.domain.guild import Guild, GuildStatus
from klara.modules.guilds.domain.settings import GuildSettings
from klara.modules.guilds.events import GuildJoined
from klara.platform.clock import Clock
from klara.platform.db.uow import UnitOfWorkFactory
from klara.platform.events.envelope import envelope_for


class RegisterGuild:
    def __init__(
        self,
        *,
        unit_of_work: UnitOfWorkFactory,
        guilds: GuildRepository,
        settings: SettingsRepository,
        clock: Clock,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._guilds = guilds
        self._settings = settings
        self._clock = clock

    async def execute(self, *, guild_id: int, name: str, icon_hash: str | None) -> GuildSettings:
        now = self._clock.now()
        async with self._unit_of_work() as uow:
            guild = await self._guilds.by_id(uow.connection, guild_id)
            if guild is None:
                guild = Guild(
                    guild_id=guild_id,
                    name=name,
                    icon_hash=icon_hash,
                    status=GuildStatus.ACTIVE,
                    joined_at=now,
                )
                uow.record(
                    envelope_for(GuildJoined(name=name), clock=self._clock, guild_id=guild_id)
                )
            else:
                guild.rejoin(name=name, icon_hash=icon_hash, at=now)
            await self._guilds.save(uow.connection, guild)

            settings = await self._settings.by_guild(uow.connection, guild_id)
            if settings is None:
                settings = GuildSettings.defaults(guild_id)
                await self._settings.save(uow.connection, settings)
        return settings
