"""Settings update: optimistic lock, event, and a NOTIFY so the bot cache refreshes
within a second (07_runtime_patterns §10.7).
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from klara.modules.guilds.application.ports import SettingsRepository
from klara.modules.guilds.domain.settings import GuildSettings
from klara.modules.guilds.events import SettingsChanged
from klara.platform.clock import Clock
from klara.platform.context import Ctx
from klara.platform.db.uow import UnitOfWorkFactory
from klara.platform.events.envelope import envelope_for


class UpdateSettings:
    def __init__(
        self, *, unit_of_work: UnitOfWorkFactory, settings: SettingsRepository, clock: Clock
    ) -> None:
        self._unit_of_work = unit_of_work
        self._settings = settings
        self._clock = clock

    async def execute(
        self,
        ctx: Ctx,
        *,
        guild_id: int,
        patch: Mapping[str, Any],
        expected_version: int | None = None,
    ) -> GuildSettings:
        async with self._unit_of_work() as uow:
            current = await self._settings.by_guild(uow.connection, guild_id)
            if current is None:
                current = GuildSettings.defaults(guild_id)
                await self._settings.save(uow.connection, current)
            updated = current.patched(
                patch,
                expected_version=expected_version,
                actor_id=ctx.user_id,
                at=self._clock.now(),
            )
            await self._settings.save(uow.connection, updated)
            await self._settings.notify_changed(uow.connection, guild_id)
            uow.record(
                envelope_for(
                    SettingsChanged(
                        changed=tuple(sorted(patch)),
                        version=updated.version,
                        actor_id=ctx.user_id,
                    ),
                    clock=self._clock,
                    guild_id=guild_id,
                    user_id=ctx.user_id,
                    correlation_id=ctx.correlation_id,
                )
            )
        return updated
