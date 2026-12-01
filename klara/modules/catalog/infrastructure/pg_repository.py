"""SQL against the `catalog` schema only (CLAUDE.md §2.5)."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection

from klara.modules.catalog.domain.availability import Availability
from klara.modules.catalog.domain.recording import Recording, RecordingStatus
from klara.modules.catalog.domain.track import Track

_TRACK_COLUMNS = """
    track_id, provider, external_id, recording_id, title, artist_text, duration_ms,
    isrc, playable, availability, failure_count, last_checked_at, url
"""


class PgTrackRepository:
    async def by_ids(self, conn: AsyncConnection[Any], track_ids: Sequence[UUID]) -> list[Track]:
        if not track_ids:
            return []
        async with conn.cursor() as cur:
            await cur.execute(
                f"SELECT {_TRACK_COLUMNS} FROM catalog.tracks WHERE track_id = ANY(%s)",
                (list(track_ids),),
            )
            rows = await cur.fetchall()
        by_id = {row["track_id"]: _track(row) for row in rows}
        return [by_id[track_id] for track_id in track_ids if track_id in by_id]

    async def by_external(
        self, conn: AsyncConnection[Any], *, provider: str, external_id: str
    ) -> Track | None:
        async with conn.cursor() as cur:
            await cur.execute(
                f"SELECT {_TRACK_COLUMNS} FROM catalog.tracks"
                " WHERE provider = %s AND external_id = %s",
                (provider, external_id),
            )
            row = await cur.fetchone()
        return _track(row) if row else None

    async def add(self, conn: AsyncConnection[Any], track: Track) -> Track:
        """Upsert, because two guilds can discover the same video at the same moment.

        `DO UPDATE` (not `DO NOTHING`) so the authoritative row always comes back.
        """
        async with conn.cursor() as cur:
            await cur.execute(
                f"""
                INSERT INTO catalog.tracks
                    (track_id, provider, external_id, recording_id, title, artist_text,
                     duration_ms, isrc, playable, availability, failure_count,
                     last_checked_at, url)
                VALUES (%(track_id)s, %(provider)s, %(external_id)s, %(recording_id)s,
                        %(title)s, %(artist_text)s, %(duration_ms)s, %(isrc)s, %(playable)s,
                        %(availability)s::catalog.availability, %(failure_count)s,
                        %(last_checked_at)s, %(url)s)
                ON CONFLICT (provider, external_id) DO UPDATE
                SET title = EXCLUDED.title, artist_text = EXCLUDED.artist_text
                RETURNING {_TRACK_COLUMNS}
                """,
                _track_params(track),
            )
            row = await cur.fetchone()
        assert row is not None  # noqa: S101 - RETURNING on an upsert always yields a row
        return _track(row)

    async def update(self, conn: AsyncConnection[Any], track: Track) -> None:
        await conn.execute(
            """
            UPDATE catalog.tracks
            SET title = %(title)s, artist_text = %(artist_text)s, duration_ms = %(duration_ms)s,
                isrc = %(isrc)s, playable = %(playable)s,
                availability = %(availability)s::catalog.availability,
                failure_count = %(failure_count)s, last_checked_at = %(last_checked_at)s,
                url = %(url)s
            WHERE track_id = %(track_id)s
            """,
            _track_params(track),
        )


class PgRecordingRepository:
    async def by_ids(
        self, conn: AsyncConnection[Any], recording_ids: Sequence[UUID]
    ) -> list[Recording]:
        if not recording_ids:
            return []
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT recording_id, artist, title, status, merged_into, mb_recording_id,"
                " isrc, duration_ms FROM catalog.recordings WHERE recording_id = ANY(%s)",
                (list(recording_ids),),
            )
            rows = await cur.fetchall()
        return [_recording(row) for row in rows]

    async def by_isrc(self, conn: AsyncConnection[Any], isrc: str) -> Recording | None:
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT recording_id, artist, title, status, merged_into, mb_recording_id,"
                " isrc, duration_ms FROM catalog.recordings"
                " WHERE isrc = %s AND status <> 'merged' LIMIT 1",
                (isrc,),
            )
            row = await cur.fetchone()
        return _recording(row) if row else None

    async def add(self, conn: AsyncConnection[Any], recording: Recording) -> None:
        await conn.execute(
            """
            INSERT INTO catalog.recordings
                (recording_id, artist, title, status, merged_into, mb_recording_id, isrc, duration_ms)
            VALUES (%(recording_id)s, %(artist)s, %(title)s,
                    %(status)s::catalog.recording_status, %(merged_into)s,
                    %(mb_recording_id)s, %(isrc)s, %(duration_ms)s)
            """,
            _recording_params(recording),
        )

    async def update(self, conn: AsyncConnection[Any], recording: Recording) -> None:
        await conn.execute(
            """
            UPDATE catalog.recordings
            SET artist = %(artist)s, title = %(title)s,
                status = %(status)s::catalog.recording_status,
                merged_into = %(merged_into)s, mb_recording_id = %(mb_recording_id)s,
                isrc = %(isrc)s, duration_ms = %(duration_ms)s
            WHERE recording_id = %(recording_id)s
            """,
            _recording_params(recording),
        )

    async def remove(self, conn: AsyncConnection[Any], recording_id: UUID) -> None:
        await conn.execute(
            "DELETE FROM catalog.recordings WHERE recording_id = %s", (recording_id,)
        )


def _track(row: dict[str, Any]) -> Track:
    return Track(
        track_id=row["track_id"],
        provider=row["provider"],
        external_id=row["external_id"],
        recording_id=row["recording_id"],
        title=row["title"],
        artist_text=row["artist_text"],
        duration_ms=row["duration_ms"],
        isrc=row["isrc"],
        playable=row["playable"],
        availability=Availability(row["availability"]),
        failure_count=row["failure_count"],
        last_checked_at=row["last_checked_at"],
        url=row["url"] or "",
    )


def _track_params(track: Track) -> dict[str, Any]:
    return {
        "track_id": track.track_id,
        "provider": track.provider,
        "external_id": track.external_id,
        "recording_id": track.recording_id,
        "title": track.title,
        "artist_text": track.artist_text,
        "duration_ms": track.duration_ms,
        "isrc": track.isrc,
        "playable": track.playable,
        "availability": str(track.availability),
        "failure_count": track.failure_count,
        "last_checked_at": track.last_checked_at,
        "url": track.url,
    }


def _recording(row: dict[str, Any]) -> Recording:
    return Recording(
        recording_id=row["recording_id"],
        artist=row["artist"],
        title=row["title"],
        status=RecordingStatus(row["status"]),
        merged_into=row["merged_into"],
        mb_recording_id=row["mb_recording_id"],
        isrc=row["isrc"],
        duration_ms=row["duration_ms"],
    )


def _recording_params(recording: Recording) -> dict[str, Any]:
    return {
        "recording_id": recording.recording_id,
        "artist": recording.artist,
        "title": recording.title,
        "status": str(recording.status),
        "merged_into": recording.merged_into,
        "mb_recording_id": recording.mb_recording_id,
        "isrc": recording.isrc,
        "duration_ms": recording.duration_ms,
    }
