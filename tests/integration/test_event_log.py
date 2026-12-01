"""The event log on real PostgreSQL: round trip, ordering, the gap test, idempotency."""

from __future__ import annotations

import psycopg
import pytest
from psycopg.rows import dict_row

from klara.modules.activity.domain.cursor import Cursor
from klara.modules.activity.infrastructure.pg_event_log import PgEventLog
from klara.modules.playback.events import QueueChanged
from klara.platform.clock import SystemClock
from klara.platform.events.envelope import EventEnvelope, envelope_for

pytestmark = pytest.mark.integration

GUILD = 99


def event(op: str) -> EventEnvelope:
    return envelope_for(
        QueueChanged(op=op, item_ids=(), size=0), clock=SystemClock(), guild_id=GUILD
    )


async def connect(dsn: str) -> psycopg.AsyncConnection:
    return await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row)


@pytest.fixture(autouse=True)
async def clean(migrated: str) -> None:
    conn = await connect(migrated)
    async with conn:
        await conn.execute("DELETE FROM activity.events")
        await conn.execute("DELETE FROM activity.inbox")
        await conn.execute("DELETE FROM activity.dead_letters")
        await conn.execute("DELETE FROM activity.subscriptions")
        await conn.commit()


async def test_an_event_survives_a_round_trip(migrated: str) -> None:
    log = PgEventLog()
    conn = await connect(migrated)
    async with conn:
        async with conn.transaction():
            await log.append(conn, [event("append")])
        stored = await log.fetch(conn, cursor=Cursor.start(), partitions=1, partition=0, limit=10)

    assert len(stored) == 1
    assert stored[0].envelope.type == "queue.changed"
    assert stored[0].envelope.payload["op"] == "append"
    assert stored[0].envelope.guild_id == GUILD
    assert stored[0].cursor.tx_id > 0


async def test_a_slow_transaction_does_not_create_a_gap(migrated: str) -> None:
    """The reason the cursor is `(tx_id, position)` and not `position` (05_data §8.4).

    The slow transaction takes the lower position but commits last; a reader that saw the
    later event first would skip the earlier one forever.
    """
    log = PgEventLog()
    slow = await connect(migrated)
    fast = await connect(migrated)
    reader = await connect(migrated)

    try:
        slow_tx = slow.transaction()
        await slow_tx.__aenter__()
        await log.append(slow, [event("slow")])  # position N, not committed yet

        async with fast.transaction():
            await log.append(fast, [event("fast")])  # position N+1, committed first

        visible = await log.fetch(
            reader, cursor=Cursor.start(), partitions=1, partition=0, limit=10
        )
        assert visible == [], "nothing may be read while an older transaction is open"

        await slow_tx.__aexit__(None, None, None)

        visible = await log.fetch(
            reader, cursor=Cursor.start(), partitions=1, partition=0, limit=10
        )
        assert [item.envelope.payload["op"] for item in visible] == ["slow", "fast"]
        assert visible[0].cursor < visible[1].cursor
    finally:
        await slow.close()
        await fast.close()
        await reader.close()


async def test_a_cursor_resumes_without_repeating(migrated: str) -> None:
    log = PgEventLog()
    conn = await connect(migrated)
    async with conn:
        for op in ("one", "two", "three"):
            async with conn.transaction():
                await log.append(conn, [event(op)])

        first = await log.fetch(conn, cursor=Cursor.start(), partitions=1, partition=0, limit=2)
        assert [item.envelope.payload["op"] for item in first] == ["one", "two"]

        rest = await log.fetch(conn, cursor=first[-1].cursor, partitions=1, partition=0, limit=10)
        assert [item.envelope.payload["op"] for item in rest] == ["three"]


async def test_the_inbox_makes_a_duplicate_delivery_a_no_op(migrated: str) -> None:
    log = PgEventLog()
    conn = await connect(migrated)
    envelope = event("append")
    async with conn, conn.transaction():
        await log.append(conn, [envelope])
        assert await log.remember_applied(conn, subscription="history", event_id=envelope.event_id)
        assert not await log.remember_applied(
            conn, subscription="history", event_id=envelope.event_id
        )
        assert await log.remember_applied(conn, subscription="insights", event_id=envelope.event_id)


async def test_cursors_and_leases_are_single_owner(migrated: str) -> None:
    log = PgEventLog()
    conn = await connect(migrated)
    async with conn, conn.transaction():
        cursor = await log.load_cursor(conn, subscription="history", partition=0)
        assert cursor == Cursor.start()
        await log.save_cursor(
            conn, subscription="history", partition=0, cursor=Cursor(tx_id=7, position=3)
        )
        assert await log.load_cursor(conn, subscription="history", partition=0) == Cursor(
            tx_id=7, position=3
        )

        mine = await log.acquire_lease(
            conn, subscription="history", partition=0, owner="worker-a", seconds=60
        )
        assert mine is not None
        theirs = await log.acquire_lease(
            conn, subscription="history", partition=0, owner="worker-b", seconds=60
        )
        assert theirs is None, "a live lease is not stolen"

        await log.release_lease(conn, subscription="history", partition=0, owner="worker-a")
        taken = await log.acquire_lease(
            conn, subscription="history", partition=0, owner="worker-b", seconds=60
        )
        assert taken is not None


async def test_dead_letters_are_recorded_once_per_subscription(migrated: str) -> None:
    log = PgEventLog()
    conn = await connect(migrated)
    envelope = event("append")
    async with conn, conn.transaction():
        await log.dead_letter(
            conn,
            subscription="history",
            event_id=envelope.event_id,
            error="boom",
            attempts=8,
        )
        await log.dead_letter(
            conn,
            subscription="history",
            event_id=envelope.event_id,
            error="boom again",
            attempts=9,
        )
        assert await log.dead_letter_count(conn) == 1


async def test_partitions_can_be_created_ahead_of_time(migrated: str) -> None:
    log = PgEventLog()
    conn = await connect(migrated)
    async with conn:
        async with conn.transaction():
            created = await log.ensure_partitions(conn, months_ahead=3)
        assert len(created) == 4
        async with conn.cursor() as cur:
            await cur.execute(
                "SELECT count(*) AS count FROM pg_tables"
                " WHERE schemaname = 'activity' AND tablename LIKE 'events_%'"
            )
            row = await cur.fetchone()
        assert row is not None and row["count"] >= 4
