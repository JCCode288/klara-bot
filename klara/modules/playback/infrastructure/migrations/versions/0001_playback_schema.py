"""playback schema: queue_items, now_playing, voice_sessions (05_data §8.3).

Track and recording identifiers are references by ID across schemas, so they carry no
foreign key (fitness function F3).

Revision ID: playback_0001
Revises:
"""

from __future__ import annotations

from alembic import op

revision = "playback_0001"
down_revision = None
branch_labels = ("playback",)
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS playback")
    op.execute(
        "CREATE TYPE playback.queue_source AS ENUM ('request', 'playlist', 'recommendation')"
    )
    op.execute("CREATE TYPE playback.play_state AS ENUM ('playing', 'paused')")
    op.execute(
        "CREATE TYPE playback.session_end_reason AS ENUM"
        " ('left', 'idle', 'empty_channel', 'disconnected', 'crash')"
    )

    op.execute(
        """
        CREATE TABLE playback.queue_items (
            item_id         uuid PRIMARY KEY,
            guild_id        bigint NOT NULL,
            position        int NOT NULL CHECK (position >= 0),
            track_id        uuid NOT NULL,
            origin_track_id uuid,
            added_by        bigint,
            source          playback.queue_source NOT NULL DEFAULT 'request',
            playlist_id     uuid,
            added_at        timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute(
        "CREATE UNIQUE INDEX queue_items_guild_position_idx"
        " ON playback.queue_items (guild_id, position)"
    )

    op.execute(
        """
        CREATE TABLE playback.now_playing (
            guild_id       bigint PRIMARY KEY,
            play_id        uuid NOT NULL,
            track_id       uuid NOT NULL,
            state          playback.play_state NOT NULL DEFAULT 'playing',
            started_at     timestamptz NOT NULL,
            paused_ms      int NOT NULL DEFAULT 0 CHECK (paused_ms >= 0),
            owner_instance text NOT NULL,
            updated_at     timestamptz NOT NULL DEFAULT now()
        )
        """
    )

    op.execute(
        """
        CREATE TABLE playback.voice_sessions (
            session_id uuid PRIMARY KEY,
            guild_id   bigint NOT NULL,
            channel_id bigint NOT NULL,
            started_at timestamptz NOT NULL,
            ended_at   timestamptz,
            end_reason playback.session_end_reason,
            CONSTRAINT ended_has_reason CHECK ((ended_at IS NULL) = (end_reason IS NULL))
        )
        """
    )
    op.execute(
        "CREATE INDEX voice_sessions_guild_started_idx"
        " ON playback.voice_sessions (guild_id, started_at DESC)"
    )
    # At most one open session per guild (06_states §9.1 invariant).
    op.execute(
        "CREATE UNIQUE INDEX voice_sessions_one_open_per_guild"
        " ON playback.voice_sessions (guild_id) WHERE ended_at IS NULL"
    )


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS playback CASCADE")
