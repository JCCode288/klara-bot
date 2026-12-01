"""activity schema: event log, subscriptions, inbox, dead letters (05_data §8.4).

Revision ID: activity_0001
Revises:
"""

from __future__ import annotations

from datetime import date, timedelta

from alembic import op

revision = "activity_0001"
down_revision = None
branch_labels = ("activity",)
depends_on = None


def upgrade() -> None:
    op.execute("CREATE SCHEMA IF NOT EXISTS activity")
    op.execute(
        """
        CREATE TABLE activity.events (
            position       bigint      GENERATED ALWAYS AS IDENTITY,
            tx_id          xid8        NOT NULL DEFAULT pg_current_xact_id(),
            recorded_at    timestamptz NOT NULL DEFAULT now(),
            event_id       uuid        NOT NULL,
            type           text        NOT NULL,
            version        smallint    NOT NULL,
            producer       text        NOT NULL,
            guild_id       bigint,
            user_id        bigint,
            occurred_at    timestamptz NOT NULL,
            correlation_id uuid,
            payload        jsonb       NOT NULL,
            PRIMARY KEY (recorded_at, position)
        ) PARTITION BY RANGE (recorded_at)
        """
    )
    op.execute("CREATE INDEX events_tx_position_idx ON activity.events (tx_id, position)")
    op.execute("CREATE INDEX events_guild_occurred_idx ON activity.events (guild_id, occurred_at)")
    op.execute("CREATE INDEX events_type_idx ON activity.events (type)")

    for start in _months(date.today(), count=3):
        end = _next_month(start)
        op.execute(
            f"CREATE TABLE activity.events_{start:%Y%m} PARTITION OF activity.events"
            f" FOR VALUES FROM ('{start:%Y-%m-%d}') TO ('{end:%Y-%m-%d}')"
        )

    op.execute(
        """
        CREATE TABLE activity.subscriptions (
            name        text     NOT NULL,
            partition   smallint NOT NULL,
            cursor_tx   xid8     NOT NULL DEFAULT '0',
            cursor_pos  bigint   NOT NULL DEFAULT 0,
            lease_owner text,
            lease_until timestamptz,
            PRIMARY KEY (name, partition)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE activity.inbox (
            subscription text NOT NULL,
            event_id     uuid NOT NULL,
            applied_at   timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (subscription, event_id)
        )
        """
    )
    op.execute(
        """
        CREATE TABLE activity.dead_letters (
            subscription text NOT NULL,
            event_id     uuid NOT NULL,
            error        text NOT NULL,
            attempts     int  NOT NULL,
            at           timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (subscription, event_id)
        )
        """
    )


def downgrade() -> None:
    op.execute("DROP SCHEMA IF EXISTS activity CASCADE")


def _months(today: date, *, count: int) -> list[date]:
    start = today.replace(day=1)
    months = [start]
    for _ in range(count - 1):
        start = _next_month(start)
        months.append(start)
    return months


def _next_month(start: date) -> date:
    return (start + timedelta(days=32)).replace(day=1)
