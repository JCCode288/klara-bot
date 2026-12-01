"""SQL against the `guilds` schema only."""

from __future__ import annotations

from typing import Any

from psycopg import AsyncConnection

from klara.modules.guilds.domain.guild import Guild, GuildStatus
from klara.modules.guilds.domain.settings import (
    ControlPolicy,
    GuildSettings,
    RepeatMode,
    StatsVisibility,
)

NOTIFY_CHANNEL = "settings_changed"


class PgGuildRepository:
    async def by_id(self, conn: AsyncConnection[Any], guild_id: int) -> Guild | None:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT guild_id, name, icon_hash, status, joined_at, left_at"
                " FROM guilds.guilds WHERE guild_id = %s",
                (guild_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return Guild(
            guild_id=row["guild_id"],
            name=row["name"],
            icon_hash=row["icon_hash"],
            status=GuildStatus(row["status"]),
            joined_at=row["joined_at"],
            left_at=row["left_at"],
        )

    async def save(self, conn: AsyncConnection[Any], guild: Guild) -> None:
        await conn.execute(
            """
            INSERT INTO guilds.guilds (guild_id, name, icon_hash, status, joined_at, left_at)
            VALUES (%(guild_id)s, %(name)s, %(icon_hash)s, %(status)s::guilds.guild_status,
                    %(joined_at)s, %(left_at)s)
            ON CONFLICT (guild_id) DO UPDATE
            SET name = EXCLUDED.name, icon_hash = EXCLUDED.icon_hash,
                status = EXCLUDED.status, joined_at = EXCLUDED.joined_at,
                left_at = EXCLUDED.left_at
            """,
            {
                "guild_id": guild.guild_id,
                "name": guild.name,
                "icon_hash": guild.icon_hash,
                "status": str(guild.status),
                "joined_at": guild.joined_at,
                "left_at": guild.left_at,
            },
        )


class PgSettingsRepository:
    async def by_guild(self, conn: AsyncConnection[Any], guild_id: int) -> GuildSettings | None:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT guild_id, repeat_mode, control_policy, dj_role_id, vote_skip_pct,"
                " idle_timeout_s, stats_visibility, search_provider, version, updated_by,"
                " updated_at FROM guilds.guild_settings WHERE guild_id = %s",
                (guild_id,),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return GuildSettings(
            guild_id=row["guild_id"],
            repeat_mode=RepeatMode(row["repeat_mode"]),
            control_policy=ControlPolicy(row["control_policy"]),
            dj_role_id=row["dj_role_id"],
            vote_skip_pct=row["vote_skip_pct"],
            idle_timeout_s=row["idle_timeout_s"],
            stats_visibility=StatsVisibility(row["stats_visibility"]),
            search_provider=row["search_provider"],
            version=row["version"],
            updated_by=row["updated_by"],
            updated_at=row["updated_at"],
        )

    async def save(self, conn: AsyncConnection[Any], settings: GuildSettings) -> None:
        await conn.execute(
            """
            INSERT INTO guilds.guild_settings
                (guild_id, repeat_mode, control_policy, dj_role_id, vote_skip_pct,
                 idle_timeout_s, stats_visibility, search_provider, version, updated_by, updated_at)
            VALUES (%(guild_id)s, %(repeat_mode)s::guilds.repeat_mode,
                    %(control_policy)s::guilds.control_policy, %(dj_role_id)s, %(vote_skip_pct)s,
                    %(idle_timeout_s)s, %(stats_visibility)s::guilds.stats_visibility,
                    %(search_provider)s, %(version)s, %(updated_by)s, %(updated_at)s)
            ON CONFLICT (guild_id) DO UPDATE
            SET repeat_mode = EXCLUDED.repeat_mode,
                control_policy = EXCLUDED.control_policy,
                dj_role_id = EXCLUDED.dj_role_id,
                vote_skip_pct = EXCLUDED.vote_skip_pct,
                idle_timeout_s = EXCLUDED.idle_timeout_s,
                stats_visibility = EXCLUDED.stats_visibility,
                search_provider = EXCLUDED.search_provider,
                version = EXCLUDED.version,
                updated_by = EXCLUDED.updated_by,
                updated_at = EXCLUDED.updated_at
            """,
            {
                "guild_id": settings.guild_id,
                "repeat_mode": str(settings.repeat_mode),
                "control_policy": str(settings.control_policy),
                "dj_role_id": settings.dj_role_id,
                "vote_skip_pct": settings.vote_skip_pct,
                "idle_timeout_s": settings.idle_timeout_s,
                "stats_visibility": str(settings.stats_visibility),
                "search_provider": settings.search_provider,
                "version": settings.version,
                "updated_by": settings.updated_by,
                "updated_at": settings.updated_at,
            },
        )

    async def notify_changed(self, conn: AsyncConnection[Any], guild_id: int) -> None:
        await conn.execute("SELECT pg_notify(%s, %s)", (NOTIFY_CHANNEL, str(guild_id)))
