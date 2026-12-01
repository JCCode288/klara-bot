"""Writes that must not stop the music (07_runtime_patterns §10.8).

A write session is normally a Unit of Work: state and events commit together. When
Postgres is unreachable — at open or at commit — the session degrades: the caller sees
`persists = False`, its events go to the file outbox, and playback continues. The outbox
is replayed in order once the database is back.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import structlog
from psycopg import AsyncConnection

from klara.platform.db.uow import UnitOfWork, UnitOfWorkFactory
from klara.platform.errors import PersistenceUnavailable
from klara.platform.events.envelope import EventEnvelope
from klara.platform.outbox.file_outbox import FileOutbox

log = structlog.get_logger(module="platform.db")


class WriteSession:
    def __init__(self, uow: UnitOfWork | None) -> None:
        self._uow = uow
        self._buffered: list[EventEnvelope] = []

    @property
    def persists(self) -> bool:
        return self._uow is not None

    @property
    def connection(self) -> AsyncConnection[Any]:
        if self._uow is None:
            raise PersistenceUnavailable("no connection in degraded mode")
        return self._uow.connection

    @property
    def buffered(self) -> tuple[EventEnvelope, ...]:
        return tuple(self._buffered)

    def record(self, *events: EventEnvelope) -> None:
        self._buffered.extend(events)
        if self._uow is not None:
            self._uow.record(*events)


class WriteSessionFactory:
    def __init__(self, *, unit_of_work: UnitOfWorkFactory, outbox: FileOutbox) -> None:
        self._unit_of_work = unit_of_work
        self._outbox = outbox

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[WriteSession]:
        try:
            uow = self._unit_of_work()
            await uow.__aenter__()
        except PersistenceUnavailable:
            session = WriteSession(None)
            yield session
            await self._outbox.append(session.buffered)
            return

        session = WriteSession(uow)
        try:
            yield session
        except BaseException as exc:
            await uow.__aexit__(type(exc), exc, exc.__traceback__)
            raise
        try:
            await uow.__aexit__(None, None, None)
        except PersistenceUnavailable as exc:
            log.warning("write_degraded_on_commit", error=str(exc))
            await self._outbox.append(session.buffered)
