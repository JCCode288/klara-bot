"""catalog schema: recordings, tracks, track_matches (05_data §8.3).

Revision ID: catalog_0001
Revises:
"""

from __future__ import annotations

from alembic import op

revision = "catalog_0001"
down_revision = None
branch_labels = ("catalog",)
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS catalog")
    op.execute(
        "CREATE TYPE catalog.recording_status AS ENUM ('provisional', 'identified', 'merged')"
    )
    op.execute("CREATE TYPE catalog.availability AS ENUM ('available', 'degraded', 'unavailable')")
    op.execute("CREATE TYPE catalog.match_method AS ENUM ('isrc', 'score', 'user_pick')")

    op.execute(
        """
        CREATE TABLE catalog.recordings (
            recording_id    uuid PRIMARY KEY,
            status          catalog.recording_status NOT NULL DEFAULT 'provisional',
            merged_into     uuid REFERENCES catalog.recordings (recording_id),
            mb_recording_id uuid UNIQUE,
            isrc            text,
            artist          text NOT NULL,
            title           text NOT NULL,
            duration_ms     int,
            CONSTRAINT merged_points_somewhere
                CHECK ((status = 'merged') = (merged_into IS NOT NULL))
        )
        """
    )
    op.execute(
        "CREATE INDEX recordings_isrc_idx ON catalog.recordings (isrc) WHERE isrc IS NOT NULL"
    )

    op.execute(
        """
        CREATE TABLE catalog.tracks (
            track_id        uuid PRIMARY KEY,
            provider        text NOT NULL,
            external_id     text NOT NULL,
            recording_id    uuid NOT NULL REFERENCES catalog.recordings (recording_id),
            title           text NOT NULL,
            artist_text     text NOT NULL DEFAULT '',
            duration_ms     int,
            isrc            text,
            playable        bool NOT NULL DEFAULT true,
            availability    catalog.availability NOT NULL DEFAULT 'available',
            failure_count   int NOT NULL DEFAULT 0,
            last_checked_at timestamptz,
            url             text NOT NULL DEFAULT '',
            created_at      timestamptz NOT NULL DEFAULT now(),
            UNIQUE (provider, external_id)
        )
        """
    )
    op.execute("CREATE INDEX tracks_recording_idx ON catalog.tracks (recording_id)")

    op.execute(
        """
        CREATE TABLE catalog.track_matches (
            source_track_id   uuid PRIMARY KEY REFERENCES catalog.tracks (track_id),
            playable_track_id uuid NOT NULL REFERENCES catalog.tracks (track_id),
            method            catalog.match_method NOT NULL,
            score             real,
            matched_at        timestamptz NOT NULL DEFAULT now()
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS catalog CASCADE")
