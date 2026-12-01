"""playback → guilds, through guilds' facade only."""

from __future__ import annotations

from klara.modules.guilds.api import GuildsFacade
from klara.modules.playback.application.ports import SettingsView
from klara.platform.context import Ctx


class GuildsFacadeSettingsGateway:
    def __init__(self, facade: GuildsFacade) -> None:
        self._facade = facade

    async def settings(self, guild_id: int) -> SettingsView:
        settings = await self._facade.get_settings(guild_id)
        return SettingsView(
            repeat_mode=settings.repeat_mode,
            control_policy=settings.control_policy,
            dj_role_id=settings.dj_role_id,
            vote_skip_pct=settings.vote_skip_pct,
            idle_timeout_s=settings.idle_timeout_s,
            search_provider=settings.search_provider,
        )

    async def set_repeat_mode(self, ctx: Ctx, guild_id: int, mode: str) -> str:
        updated = await self._facade.update_settings(
            ctx, guild_id=guild_id, patch={"repeat_mode": mode}
        )
        return updated.repeat_mode
