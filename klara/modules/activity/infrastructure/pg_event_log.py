"""SQL for the event log. Only this file touches the `activity` schema."""

from __future__ import annotations

import json
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection, sql

from klara.modules.activity.application.ports import Lease, StoredEvent
from klara.modules.activity.domain.cursor import Cursor
from klara.platform.events.envelope import EventEnvelope

NOTIFY_CHANNEL = "events_new"

_INSERT = """
INSERT INTO activity.events
    (event_id, type, version, producer, guild_id, user_id, occurred_at, correlation_id, payload)
VALUES (%(event_id)s, %(type)s, %(version)s, %(producer)s, %(guild_id)s, %(user_id)s,
        %(occurred_at)s, %(correlation_id)s, %(payload)s)
"""

# Readers must not see transactions that may still commit an earlier position (05_data §8.4).
_FETCH = """
SELECT tx_id::text AS tx_id, position, event_id, type, version, producer,
       guild_id, user_id, occurred_at, recorded_at, correlation_id, payload
FROM activity.events
WHERE (tx_id, position) > (%(cursor_tx)s::xid8, %(cursor_pos)s)
  AND tx_id < pg_snapshot_xmin(pg_current_snapshot())
  AND (%(partitions)s = 1
       OR abs(hashint8(coalesce(guild_id, 0))) %% %(partitions)s = %(partition)s)
ORDER BY tx_id, position
LIMIT %(limit)s
"""

_ENSURE_SUBSCRIPTION = """
INSERT INTO activity.subscriptions (name, partition)
VALUES (%(name)s, %(partition)s)
ON CONFLICT (name, partition) DO NOTHING
"""

_LOAD_CURSOR = """
SELECT cursor_tx::text AS cursor_tx, cursor_pos
FROM activity.subscriptions
WHERE name = %(name)s AND partition = %(partition)s
"""

_SAVE_CURSOR = """
UPDATE activity.subscriptions
SET cursor_tx = %(cursor_tx)s::xid8, cursor_pos = %(cursor_pos)s
WHERE name = %(name)s AND partition = %(partition)s
"""

_REMEMBER_APPLIED = """
INSERT INTO activity.inbox (subscription, event_id)
VALUES (%(subscription)s, %(event_id)s)
ON CONFLICT (subscription, event_id) DO NOTHING
"""

_DEAD_LETTER = """
INSERT INTO activity.dead_letters (subscription, event_id, error, attempts, at)
VALUES (%(subscription)s, %(event_id)s, %(error)s, %(attempts)s, now())
ON CONFLICT (subscription, event_id)
DO UPDATE SET error = EXCLUDED.error, attempts = EXCLUDED.attempts, at = EXCLUDED.at
"""

_ACQUIRE_LEASE = """
INSERT INTO activity.subscriptions (name, partition, lease_owner, lease_until)
VALUES (%(name)s, %(partition)s, %(owner)s, now() + make_interval(secs => %(seconds)s))
ON CONFLICT (name, partition) DO UPDATE
SET lease_owner = EXCLUDED.lease_owner,
    lease_until = EXCLUDED.lease_until
WHERE activity.subscriptions.lease_until IS NULL
   OR activity.subscriptions.lease_until < now()
   OR activity.subscriptions.lease_owner = EXCLUDED.lease_owner
RETURNING lease_owner, lease_until
"""

_RELEASE_LEASE = """
UPDATE activity.subscriptions
SET lease_owner = NULL, lease_until = NULL
WHERE name = %(name)s AND partition = %(partition)s AND lease_owner = %(owner)s
"""

_LAG = """
SELECT extract(epoch FROM now() - min(e.recorded_at)) AS lag_seconds
FROM activity.events e
JOIN activity.subscriptions s ON s.name = %(name)s
WHERE (e.tx_id, e.position) > (s.cursor_tx, s.cursor_pos)
  AND e.tx_id < pg_snapshot_xmin(pg_current_snapshot())
"""


class PgEventLog:
    async def append(self, conn: AsyncConnection[Any], events: Sequence[EventEnvelope]) -> None:
        if not events:
            return
        async with conn.cursor() as cur:
            # Duplicate publication (an outbox replayed after a successful commit) is
            # absorbed by the per-subscription inbox, not prevented here.
            await cur.executemany(_INSERT, [_row(event) for event in events])
            await cur.execute("SELECT pg_notify(%s, %s)", (NOTIFY_CHANNEL, ""))

    async def fetch(
        self,
        conn: AsyncConnection[Any],
        *,
        cursor: Cursor,
        partitions: int,
        partition: int,
        limit: int,
    ) -> list[StoredEvent]:
        async with conn.cursor() as cur:
            await cur.execute(
                _FETCH,
                {
                    "cursor_tx": str(cursor.tx_id),
                    "cursor_pos": cursor.position,
                    "partitions": partitions,
                    "partition": partition,
                    "limit": limit,
                },
            )
            rows = await cur.fetchall()
        return [_stored_event(row) for row in rows]

    async def load_cursor(
        self, conn: AsyncConnection[Any], *, subscription: str, partition: int
    ) -> Cursor:
        params = {"name": subscription, "partition": partition}
        async with conn.cursor() as cur:
            await cur.execute(_ENSURE_SUBSCRIPTION, params)
            await cur.execute(_LOAD_CURSOR, params)
            row = await cur.fetchone()
        if row is None:
            return Cursor.start()
        return Cursor(tx_id=int(row["cursor_tx"]), position=row["cursor_pos"])

    async def save_cursor(
        self, conn: AsyncConnection[Any], *, subscription: str, partition: int, cursor: Cursor
    ) -> None:
        await conn.execute(
            _SAVE_CURSOR,
            {
                "name": subscription,
                "partition": partition,
                "cursor_tx": str(cursor.tx_id),
                "cursor_pos": cursor.position,
            },
        )

    async def remember_applied(
        self, conn: AsyncConnection[Any], *, subscription: str, event_id: UUID
    ) -> bool:
        async with conn.cursor() as cur:
            await cur.execute(
                _REMEMBER_APPLIED, {"subscription": subscription, "event_id": event_id}
            )
            return cur.rowcount == 1

    async def dead_letter(
        self,
        conn: AsyncConnection[Any],
        *,
        subscription: str,
        event_id: UUID,
        error: str,
        attempts: int,
    ) -> None:
        await conn.execute(
            _DEAD_LETTER,
            {
                "subscription": subscription,
                "event_id": event_id,
                "error": error[:2000],
                "attempts": attempts,
            },
        )

    async def acquire_lease(
        self,
        conn: AsyncConnection[Any],
        *,
        subscription: str,
        partition: int,
        owner: str,
        seconds: int,
    ) -> Lease | None:
        async with conn.cursor() as cur:
            await cur.execute(
                _ACQUIRE_LEASE,
                {
                    "name": subscription,
                    "partition": partition,
                    "owner": owner,
                    "seconds": seconds,
                },
            )
            row = await cur.fetchone()
        if row is None:
            return None
        return Lease(
            subscription=subscription, partition=partition, owner=owner, until=row["lease_until"]
        )

    async def release_lease(
        self, conn: AsyncConnection[Any], *, subscription: str, partition: int, owner: str
    ) -> None:
        await conn.execute(
            _RELEASE_LEASE, {"name": subscription, "partition": partition, "owner": owner}
        )

    async def ensure_partitions(
        self, conn: AsyncConnection[Any], *, months_ahead: int
    ) -> list[str]:
        created: list[str] = []
        month = _month_start(datetime.now(UTC))
        for _ in range(months_ahead + 1):
            following = _next_month(month)
            name = f"events_{month:%Y%m}"
            statement = sql.SQL(
                "CREATE TABLE IF NOT EXISTS activity.{} PARTITION OF activity.events"
                " FOR VALUES FROM ({}) TO ({})"
            ).format(
                sql.Identifier(name),
                sql.Literal(month.date().isoformat()),
                sql.Literal(following.date().isoformat()),
            )
            await conn.execute(statement)
            created.append(name)
            month = following
        return created

    async def dead_letter_count(self, conn: AsyncConnection[Any]) -> int:
        async with conn.cursor() as cur:
            await cur.execute("SELECT count(*) AS count FROM activity.dead_letters")
            row = await cur.fetchone()
        return int(row["count"]) if row else 0

    async def lag_seconds(self, conn: AsyncConnection[Any], *, subscription: str) -> float | None:
        async with conn.cursor() as cur:
            await cur.execute(_LAG, {"name": subscription})
            row = await cur.fetchone()
        value = row["lag_seconds"] if row else None
        return float(value) if value is not None else None


def _row(event: EventEnvelope) -> dict[str, Any]:
    return {
        "event_id": event.event_id,
        "type": event.type,
        "version": event.version,
        "producer": event.producer,
        "guild_id": event.guild_id,
        "user_id": event.user_id,
        "occurred_at": event.occurred_at,
        "correlation_id": event.correlation_id,
        "payload": json.dumps(event.payload, separators=(",", ":")),
    }


def _stored_event(row: dict[str, Any]) -> StoredEvent:
    return StoredEvent(
        envelope=EventEnvelope(
            event_id=row["event_id"],
            type=row["type"],
            version=row["version"],
            occurred_at=row["occurred_at"],
            producer=row["producer"],
            payload=row["payload"],
            guild_id=row["guild_id"],
            user_id=row["user_id"],
            correlation_id=row["correlation_id"],
        ),
        cursor=Cursor(tx_id=int(row["tx_id"]), position=row["position"]),
        recorded_at=row["recorded_at"],
    )


def _month_start(moment: datetime) -> datetime:
    return moment.replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _next_month(month: datetime) -> datetime:
    return _month_start(month + timedelta(days=32))
