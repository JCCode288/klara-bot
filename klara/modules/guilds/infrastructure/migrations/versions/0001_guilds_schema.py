"""guilds schema: guilds, guild_settings, audit_entries (05_data §8.3).

`audit_entries` is created now with its final shape so P2 (audit log) needs no migration.

Revision ID: guilds_0001
Revises:
"""

from __future__ import annotations

from alembic import op

revision = "guilds_0001"
down_revision = None
branch_labels = ("guilds",)
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS guilds")
    op.execute("CREATE TYPE guilds.guild_status AS ENUM ('active', 'left', 'purged')")
    op.execute("CREATE TYPE guilds.repeat_mode AS ENUM ('off', 'one', 'queue')")
    op.execute("CREATE TYPE guilds.control_policy AS ENUM ('anyone', 'dj_role', 'vote_skip')")
    op.execute("CREATE TYPE guilds.stats_visibility AS ENUM ('members', 'admins', 'off')")

    op.execute(
        """
        CREATE TABLE guilds.guilds (
            guild_id  bigint PRIMARY KEY,
            name      text NOT NULL,
            icon_hash text,
            status    guilds.guild_status NOT NULL DEFAULT 'active',
            joined_at timestamptz NOT NULL DEFAULT now(),
            left_at   timestamptz,
            CONSTRAINT left_has_timestamp CHECK ((status = 'left') = (left_at IS NOT NULL))
        )
        """
    )
    op.execute(
        """
        CREATE TABLE guilds.guild_settings (
            guild_id         bigint PRIMARY KEY REFERENCES guilds.guilds (guild_id) ON DELETE CASCADE,
            repeat_mode      guilds.repeat_mode NOT NULL DEFAULT 'off',
            control_policy   guilds.control_policy NOT NULL DEFAULT 'anyone',
            dj_role_id       bigint,
            vote_skip_pct    smallint NOT NULL DEFAULT 50 CHECK (vote_skip_pct BETWEEN 1 AND 100),
            idle_timeout_s   int NOT NULL DEFAULT 300 CHECK (idle_timeout_s BETWEEN 30 AND 3600),
            stats_visibility guilds.stats_visibility NOT NULL DEFAULT 'members',
            search_provider  text NOT NULL DEFAULT 'ytdlp',
            version          int NOT NULL DEFAULT 1,
            updated_by       bigint,
            updated_at       timestamptz
        )
        """
    )
    op.execute(
        """
        CREATE TABLE guilds.audit_entries (
            audit_id uuid PRIMARY KEY,
            guild_id bigint NOT NULL REFERENCES guilds.guilds (guild_id) ON DELETE CASCADE,
            actor_id bigint,
            action   text NOT NULL,
            before   jsonb,
            after    jsonb,
            at       timestamptz NOT NULL DEFAULT now()
        )
        """
    )
    op.execute("CREATE INDEX audit_guild_at_idx ON guilds.audit_entries (guild_id, at DESC)")


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS guilds CASCADE")
