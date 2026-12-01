"""Ports of the activity module. The SQL implementation lives in `infrastructure`."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from psycopg import AsyncConnection

from klara.modules.activity.domain.cursor import Cursor
from klara.platform.events.envelope import EventEnvelope


@dataclass(frozen=True, slots=True)
class StoredEvent:
    envelope: EventEnvelope
    cursor: Cursor
    recorded_at: datetime


@dataclass(frozen=True, slots=True)
class Lease:
    subscription: str
    partition: int
    owner: str
    until: datetime


class EventLogRepository(Protocol):
    async def append(self, conn: AsyncConnection[Any], events: Sequence[EventEnvelope]) -> None: ...

    async def fetch(
        self,
        conn: AsyncConnection[Any],
        *,
        cursor: Cursor,
        partitions: int,
        partition: int,
        limit: int,
    ) -> list[StoredEvent]: ...

    async def load_cursor(
        self, conn: AsyncConnection[Any], *, subscription: str, partition: int
    ) -> Cursor: ...

    async def save_cursor(
        self, conn: AsyncConnection[Any], *, subscription: str, partition: int, cursor: Cursor
    ) -> None: ...

    async def remember_applied(
        self, conn: AsyncConnection[Any], *, subscription: str, event_id: UUID
    ) -> bool: ...

    async def dead_letter(
        self,
        conn: AsyncConnection[Any],
        *,
        subscription: str,
        event_id: UUID,
        error: str,
        attempts: int,
    ) -> None: ...

    async def acquire_lease(
        self,
        conn: AsyncConnection[Any],
        *,
        subscription: str,
        partition: int,
        owner: str,
        seconds: int,
    ) -> Lease | None: ...

    async def release_lease(
        self, conn: AsyncConnection[Any], *, subscription: str, partition: int, owner: str
    ) -> None: ...

    async def ensure_partitions(
        self, conn: AsyncConnection[Any], *, months_ahead: int
    ) -> list[str]: ...

    async def dead_letter_count(self, conn: AsyncConnection[Any]) -> int: ...

    async def lag_seconds(
        self, conn: AsyncConnection[Any], *, subscription: str
    ) -> float | None: ...
