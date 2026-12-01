"""guilds facade. Settings are cached in-process per guild and invalidated by NOTIFY."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

import structlog

from klara.modules.guilds.application.mark_left import MarkGuildLeft
from klara.modules.guilds.application.ports import SettingsRepository
from klara.modules.guilds.application.register_guild import RegisterGuild
from klara.modules.guilds.application.update_settings import UpdateSettings
from klara.modules.guilds.domain.settings import GuildSettings
from klara.platform.context import Ctx
from klara.platform.db.uow import UnitOfWorkFactory
from klara.platform.observability.metrics import Metrics, timed

log = structlog.get_logger(module="guilds")


@dataclass(frozen=True, slots=True)
class GuildSettingsDTO:
    guild_id: int
    repeat_mode: str
    control_policy: str
    dj_role_id: int | None
    vote_skip_pct: int
    idle_timeout_s: int
    stats_visibility: str
    search_provider: str
    version: int


class GuildsFacade:
    def __init__(
        self,
        *,
        register: RegisterGuild,
        mark_left: MarkGuildLeft,
        update: UpdateSettings,
        settings: SettingsRepository,
        unit_of_work: UnitOfWorkFactory,
        metrics: Metrics,
    ) -> None:
        self._register = register
        self._mark_left = mark_left
        self._update = update
        self._settings = settings
        self._unit_of_work = unit_of_work
        self._metrics = metrics
        self._cache: dict[int, GuildSettings] = {}

    async def register_guild(
        self, *, guild_id: int, name: str, icon_hash: str | None = None
    ) -> GuildSettingsDTO:
        with timed(self._metrics, "guilds", "register_guild"):
            settings = await self._register.execute(
                guild_id=guild_id, name=name, icon_hash=icon_hash
            )
        self._cache[guild_id] = settings
        return _dto(settings)

    async def mark_guild_left(self, guild_id: int) -> None:
        with timed(self._metrics, "guilds", "mark_guild_left"):
            await self._mark_left.execute(guild_id)
        self._cache.pop(guild_id, None)

    async def get_settings(self, guild_id: int) -> GuildSettingsDTO:
        cached = self._cache.get(guild_id)
        if cached is not None:
            return _dto(cached)
        with timed(self._metrics, "guilds", "get_settings"):
            async with self._unit_of_work() as uow:
                stored = await self._settings.by_guild(uow.connection, guild_id)
        settings = stored or GuildSettings.defaults(guild_id)
        self._cache[guild_id] = settings
        return _dto(settings)

    async def update_settings(
        self,
        ctx: Ctx,
        *,
        guild_id: int,
        patch: Mapping[str, Any],
        expected_version: int | None = None,
    ) -> GuildSettingsDTO:
        with timed(self._metrics, "guilds", "update_settings"):
            settings = await self._update.execute(
                ctx, guild_id=guild_id, patch=patch, expected_version=expected_version
            )
        self._cache[guild_id] = settings
        return _dto(settings)

    def invalidate(self, guild_id: int | None = None) -> None:
        """Called when `settings_changed` arrives from another process."""
        if guild_id is None:
            self._cache.clear()
        else:
            self._cache.pop(guild_id, None)

    def cached_settings(self, guild_id: int) -> GuildSettingsDTO | None:
        """Degraded mode reads the last known settings instead of failing (10.8)."""
        cached = self._cache.get(guild_id)
        return _dto(cached) if cached else None


def _dto(settings: GuildSettings) -> GuildSettingsDTO:
    return GuildSettingsDTO(
        guild_id=settings.guild_id,
        repeat_mode=str(settings.repeat_mode),
        control_policy=str(settings.control_policy),
        dj_role_id=settings.dj_role_id,
        vote_skip_pct=settings.vote_skip_pct,
        idle_timeout_s=settings.idle_timeout_s,
        stats_visibility=str(settings.stats_visibility),
        search_provider=settings.search_provider,
        version=settings.version,
    )
