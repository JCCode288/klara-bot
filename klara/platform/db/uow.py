"""Unit of Work: one transaction per use case, state and events committed together.

The outbox insert itself is owned by the activity module (it owns the schema); this layer
only guarantees that it happens inside the same transaction as the state change.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from types import TracebackType
from typing import Any, Protocol

from psycopg import AsyncConnection

from klara.platform.db.pool import Database
from klara.platform.events.envelope import EventEnvelope


class EventSink(Protocol):
    async def append(self, conn: AsyncConnection[Any], events: Sequence[EventEnvelope]) -> None: ...


class UnitOfWork(Protocol):
    @property
    def connection(self) -> AsyncConnection[Any]: ...

    def record(self, *events: EventEnvelope) -> None: ...

    async def __aenter__(self) -> UnitOfWork: ...

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None: ...


UnitOfWorkFactory = Callable[[], UnitOfWork]


class PgUnitOfWork:
    def __init__(self, database: Database, sink: EventSink) -> None:
        self._database = database
        self._sink = sink
        self._connection_cm: Any = None
        self._transaction_cm: Any = None
        self._connection: AsyncConnection[Any] | None = None
        self._events: list[EventEnvelope] = []

    @property
    def connection(self) -> AsyncConnection[Any]:
        if self._connection is None:
            raise RuntimeError("unit of work is not open")
        return self._connection

    @property
    def recorded(self) -> tuple[EventEnvelope, ...]:
        return tuple(self._events)

    def record(self, *events: EventEnvelope) -> None:
        self._events.extend(events)

    async def __aenter__(self) -> PgUnitOfWork:
        self._connection_cm = self._database.connection()
        self._connection = await self._connection_cm.__aenter__()
        self._transaction_cm = self._connection.transaction()
        await self._transaction_cm.__aenter__()
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        try:
            if exc_type is None and self._events:
                await self._sink.append(self.connection, self._events)
            await self._transaction_cm.__aexit__(exc_type, exc, tb)
        finally:
            self._events.clear()
            self._connection = None
            await self._connection_cm.__aexit__(exc_type, exc, tb)


def make_unit_of_work_factory(database: Database, sink: EventSink) -> UnitOfWorkFactory:
    def factory() -> UnitOfWork:
        return PgUnitOfWork(database, sink)

    return factory
