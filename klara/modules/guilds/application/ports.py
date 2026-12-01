from __future__ import annotations

from typing import Any, Protocol

from psycopg import AsyncConnection

from klara.modules.guilds.domain.guild import Guild
from klara.modules.guilds.domain.settings import GuildSettings


class GuildRepository(Protocol):
    async def by_id(self, conn: AsyncConnection[Any], guild_id: int) -> Guild | None: ...

    async def save(self, conn: AsyncConnection[Any], guild: Guild) -> None: ...


class SettingsRepository(Protocol):
    async def by_guild(self, conn: AsyncConnection[Any], guild_id: int) -> GuildSettings | None: ...

    async def save(self, conn: AsyncConnection[Any], settings: GuildSettings) -> None: ...

    async def notify_changed(self, conn: AsyncConnection[Any], guild_id: int) -> None: ...
