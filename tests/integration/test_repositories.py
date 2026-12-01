"""Repositories against real PostgreSQL, and the migrations up and down."""

from __future__ import annotations

import psycopg
import pytest
from alembic import command
from psycopg.rows import dict_row

from klara.modules.catalog.domain.recording import Recording
from klara.modules.catalog.domain.track import Track
from klara.modules.catalog.infrastructure.pg_repository import (
    PgRecordingRepository,
    PgTrackRepository,
)
from klara.modules.guilds.domain.guild import Guild, GuildStatus
from klara.modules.guilds.domain.settings import GuildSettings, RepeatMode
from klara.modules.guilds.infrastructure.pg_repository import (
    PgGuildRepository,
    PgSettingsRepository,
)
from klara.modules.playback.domain.queue import QueueItem, QueueSource
from klara.modules.playback.domain.session import SessionEndReason, VoiceSession
from klara.modules.playback.infrastructure.pg_repository import (
    PgNowPlayingRepository,
    PgQueueRepository,
    PgVoiceSessionRepository,
)
from tests.fakes import at
from tests.integration.conftest import BRANCHES, alembic_config

pytestmark = pytest.mark.integration

GUILD = 123456789


async def connect(dsn: str) -> psycopg.AsyncConnection:
    return await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row)


async def test_catalog_upsert_is_idempotent(migrated: str) -> None:
    tracks, recordings = PgTrackRepository(), PgRecordingRepository()
    recording = Recording.provisional(artist="artist", title="song", duration_ms=1000)
    first = Track.discovered(
        provider="ytdlp",
        external_id="same-video",
        recording_id=recording.recording_id,
        title="song",
        artist_text="artist",
        duration_ms=1000,
        isrc=None,
        playable=True,
        url="https://test/1",
    )
    second = Track.discovered(
        provider="ytdlp",
        external_id="same-video",
        recording_id=recording.recording_id,
        title="song (remaster)",
        artist_text="artist",
        duration_ms=1000,
        isrc=None,
        playable=True,
        url="https://test/1",
    )

    conn = await connect(migrated)
    async with conn, conn.transaction():
        await recordings.add(conn, recording)
        stored = await tracks.add(conn, first)
        again = await tracks.add(conn, second)

        assert stored.track_id == again.track_id, "a second discovery reuses the row"
        assert again.title == "song (remaster)"

        found = await tracks.by_external(conn, provider="ytdlp", external_id="same-video")
        assert found is not None and found.track_id == stored.track_id
        assert [
            item.recording_id for item in await recordings.by_ids(conn, [recording.recording_id])
        ] == [recording.recording_id]


async def test_availability_round_trips_through_the_enum(migrated: str) -> None:
    tracks, recordings = PgTrackRepository(), PgRecordingRepository()
    recording = Recording.provisional(artist="a", title="t", duration_ms=None)
    track = Track.discovered(
        provider="ytdlp",
        external_id="failing",
        recording_id=recording.recording_id,
        title="t",
        artist_text="a",
        duration_ms=None,
        isrc=None,
        playable=True,
        url="https://test/2",
    )

    conn = await connect(migrated)
    async with conn, conn.transaction():
        await recordings.add(conn, recording)
        stored = await tracks.add(conn, track)
        stored.record_failure(at=at(0), permanent=True)
        await tracks.update(conn, stored)
        reloaded = (await tracks.by_ids(conn, [stored.track_id]))[0]
        assert str(reloaded.availability) == "unavailable"
        assert reloaded.failure_count == 5


async def test_guild_settings_persist_and_notify(migrated: str) -> None:
    guilds, settings = PgGuildRepository(), PgSettingsRepository()
    conn = await connect(migrated)
    async with conn, conn.transaction():
        await guilds.save(
            conn,
            Guild(
                guild_id=GUILD,
                name="test guild",
                icon_hash=None,
                status=GuildStatus.ACTIVE,
                joined_at=at(0),
            ),
        )
        await settings.save(conn, GuildSettings.defaults(GUILD))
        stored = await settings.by_guild(conn, GUILD)
        assert stored is not None and stored.repeat_mode is RepeatMode.OFF

        updated = stored.patched({"repeat_mode": "queue"}, expected_version=1, actor_id=1, at=at(1))
        await settings.save(conn, updated)
        await settings.notify_changed(conn, GUILD)
        again = await settings.by_guild(conn, GUILD)
        assert again is not None
        assert again.repeat_mode is RepeatMode.QUEUE
        assert again.version == 2


async def test_queue_now_playing_and_sessions(migrated: str) -> None:
    queues = PgQueueRepository()
    now_playing = PgNowPlayingRepository()
    sessions = PgVoiceSessionRepository()
    tracks, recordings = PgTrackRepository(), PgRecordingRepository()

    recording = Recording.provisional(artist="a", title="t", duration_ms=1000)
    track = Track.discovered(
        provider="ytdlp",
        external_id="queued",
        recording_id=recording.recording_id,
        title="t",
        artist_text="a",
        duration_ms=1000,
        isrc=None,
        playable=True,
        url="https://test/3",
    )
    conn = await connect(migrated)
    async with conn:
        async with conn.transaction():
            await recordings.add(conn, recording)
            stored_track = await tracks.add(conn, track)

        item = QueueItem.create(
            track_id=stored_track.track_id,
            recording_id=recording.recording_id,
            title="t",
            artist="a",
            duration_ms=1000,
            added_by=42,
            source=QueueSource.REQUEST,
        )
        async with conn.transaction():
            await queues.replace(conn, GUILD, [item])
            rows = await queues.load(conn, GUILD)
            assert [row.track_id for row in rows] == [stored_track.track_id]
            assert rows[0].added_by == 42

            # Replacing the queue keeps positions unique per guild.
            await queues.replace(conn, GUILD, [])
            assert await queues.load(conn, GUILD) == []

        session = VoiceSession.open(guild_id=GUILD, channel_id=4321, at=at(0))
        async with conn.transaction():
            await sessions.close_stale(conn, guild_id=GUILD, ended_at=at(0))
            await sessions.open(conn, session)
            await now_playing.upsert(
                conn,
                guild_id=GUILD,
                play_id=session.session_id,
                track_id=stored_track.track_id,
                state="playing",
                started_at=at(0),
                paused_ms=0,
                owner_instance="test",
            )
            await now_playing.upsert(
                conn,
                guild_id=GUILD,
                play_id=session.session_id,
                track_id=stored_track.track_id,
                state="paused",
                started_at=at(0),
                paused_ms=1500,
                owner_instance="test",
            )
            await sessions.close(
                conn,
                session_id=session.session_id,
                ended_at=at(30),
                end_reason=str(SessionEndReason.LEFT),
            )
            await now_playing.clear(conn, GUILD)

        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT end_reason FROM playback.voice_sessions WHERE session_id = %s",
                (session.session_id,),
            )
            row = await cur.fetchone()
        assert row is not None and row["end_reason"] == "left"


async def test_only_one_voice_session_can_be_open_per_guild(migrated: str) -> None:
    sessions = PgVoiceSessionRepository()
    conn = await connect(migrated)
    async with conn:
        async with conn.transaction():
            await sessions.close_stale(conn, guild_id=GUILD, ended_at=at(0))
            await sessions.open(conn, VoiceSession.open(guild_id=GUILD, channel_id=1, at=at(0)))
        with pytest.raises(psycopg.errors.UniqueViolation):
            async with conn.transaction():
                await sessions.open(conn, VoiceSession.open(guild_id=GUILD, channel_id=2, at=at(1)))


def test_migrations_go_down_and_up_again(migrated: str) -> None:
    config = alembic_config(migrated)
    for branch in BRANCHES:
        command.downgrade(config, f"{branch}@base")
    command.upgrade(config, "heads")
