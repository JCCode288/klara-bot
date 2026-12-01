"""SQL against the `playback` schema only.

The queue is rewritten wholesale: it is small (hundreds of rows at most), the actor is
its only writer, and one statement keeps positions contiguous without juggling deltas.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection

from klara.modules.playback.application.ports import StoredQueueRow
from klara.modules.playback.domain.queue import QueueItem, QueueSource
from klara.modules.playback.domain.session import VoiceSession


class PgQueueRepository:
    async def load(self, conn: AsyncConnection[Any], guild_id: int) -> list[StoredQueueRow]:
        """Titles are not stored here: they belong to catalog and are fetched through its
        facade (API composition, 03_modules §6.6). Joining `catalog.tracks` would break
        schema isolation (fitness function F3)."""
        async with conn.cursor() as cur:
            await cur.execute(
                """
                SELECT item_id, track_id, origin_track_id, added_by, source, playlist_id, position
                FROM playback.queue_items
                WHERE guild_id = %s
                ORDER BY position
                """,
                (guild_id,),
            )
            rows = await cur.fetchall()
        return [
            StoredQueueRow(
                item_id=row["item_id"],
                track_id=row["track_id"],
                origin_track_id=row["origin_track_id"],
                added_by=row["added_by"],
                source=QueueSource(row["source"]),
                playlist_id=row["playlist_id"],
                position=row["position"],
            )
            for row in rows
        ]

    async def replace(
        self, conn: AsyncConnection[Any], guild_id: int, items: Sequence[QueueItem]
    ) -> None:
        async with conn.cursor() as cur:
            await cur.execute("DELETE FROM playback.queue_items WHERE guild_id = %s", (guild_id,))
            if not items:
                return
            await cur.executemany(
                """
                INSERT INTO playback.queue_items
                    (item_id, guild_id, position, track_id, origin_track_id, added_by,
                     source, playlist_id)
                VALUES (%(item_id)s, %(guild_id)s, %(position)s, %(track_id)s,
                        %(origin_track_id)s, %(added_by)s, %(source)s::playback.queue_source,
                        %(playlist_id)s)
                """,
                [
                    {
                        "item_id": item.item_id,
                        "guild_id": guild_id,
                        "position": item.position,
                        "track_id": item.track_id,
                        "origin_track_id": item.origin_track_id,
                        "added_by": item.added_by,
                        "source": str(item.source),
                        "playlist_id": item.playlist_id,
                    }
                    for item in items
                ],
            )


class PgNowPlayingRepository:
    async def upsert(
        self,
        conn: AsyncConnection[Any],
        *,
        guild_id: int,
        play_id: UUID,
        track_id: UUID,
        state: str,
        started_at: datetime,
        paused_ms: int,
        owner_instance: str,
    ) -> None:
        await conn.execute(
            """
            INSERT INTO playback.now_playing
                (guild_id, play_id, track_id, state, started_at, paused_ms, owner_instance,
                 updated_at)
            VALUES (%(guild_id)s, %(play_id)s, %(track_id)s, %(state)s::playback.play_state,
                    %(started_at)s, %(paused_ms)s, %(owner_instance)s, now())
            ON CONFLICT (guild_id) DO UPDATE
            SET play_id = EXCLUDED.play_id, track_id = EXCLUDED.track_id,
                state = EXCLUDED.state, started_at = EXCLUDED.started_at,
                paused_ms = EXCLUDED.paused_ms, owner_instance = EXCLUDED.owner_instance,
                updated_at = now()
            """,
            {
                "guild_id": guild_id,
                "play_id": play_id,
                "track_id": track_id,
                "state": state,
                "started_at": started_at,
                "paused_ms": paused_ms,
                "owner_instance": owner_instance,
            },
        )

    async def clear(self, conn: AsyncConnection[Any], guild_id: int) -> None:
        await conn.execute("DELETE FROM playback.now_playing WHERE guild_id = %s", (guild_id,))


class PgVoiceSessionRepository:
    async def open(self, conn: AsyncConnection[Any], session: VoiceSession) -> None:
        await conn.execute(
            """
            INSERT INTO playback.voice_sessions (session_id, guild_id, channel_id, started_at)
            VALUES (%s, %s, %s, %s)
            """,
            (session.session_id, session.guild_id, session.channel_id, session.started_at),
        )

    async def close(
        self,
        conn: AsyncConnection[Any],
        *,
        session_id: UUID,
        ended_at: datetime,
        end_reason: str,
    ) -> None:
        await conn.execute(
            """
            UPDATE playback.voice_sessions
            SET ended_at = %s, end_reason = %s::playback.session_end_reason
            WHERE session_id = %s AND ended_at IS NULL
            """,
            (ended_at, end_reason, session_id),
        )

    async def close_stale(
        self, conn: AsyncConnection[Any], *, guild_id: int, ended_at: datetime
    ) -> None:
        await conn.execute(
            """
            UPDATE playback.voice_sessions
            SET ended_at = %s, end_reason = 'crash'
            WHERE guild_id = %s AND ended_at IS NULL
            """,
            (ended_at, guild_id),
        )
