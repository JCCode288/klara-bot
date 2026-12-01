"""Connection pool and the one place that decides "is Postgres usable right now".

Every failure is translated to `PersistenceUnavailable` so callers can degrade (10.8)
instead of leaking psycopg exceptions into adapters.
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any

import psycopg
import structlog
from psycopg import AsyncConnection
from psycopg.rows import dict_row
from psycopg_pool import AsyncConnectionPool

from klara.platform.clock import Clock
from klara.platform.config import DatabaseSettings
from klara.platform.errors import PersistenceUnavailable

log = structlog.get_logger(module="platform.db")


class Database:
    def __init__(self, settings: DatabaseSettings, clock: Clock) -> None:
        self._settings = settings
        self._clock = clock
        self._pool = AsyncConnectionPool(
            settings.conninfo,
            min_size=settings.pool_min,
            max_size=settings.pool_max,
            timeout=float(settings.connect_timeout_s),
            open=False,
            configure=self._configure,
            kwargs={"row_factory": dict_row},
        )
        self._available = False
        self._last_failure: datetime | None = None
        self._last_success: datetime | None = None

    async def _configure(self, conn: AsyncConnection[Any]) -> None:
        # Readers of the event log are blocked by long transactions (risk R15).
        # Autocommit while configuring: the pool rejects a connection that `configure`
        # hands back inside a transaction.
        await conn.set_autocommit(True)
        await conn.execute(f"SET statement_timeout = {self._settings.statement_timeout_ms}")
        await conn.execute("SET idle_in_transaction_session_timeout = 30000")
        await conn.set_autocommit(False)

    async def open(self) -> None:
        await self._pool.open()
        self._available = await self.check()

    async def close(self) -> None:
        await self._pool.close()

    @property
    def available(self) -> bool:
        return self._available

    @property
    def last_failure(self) -> datetime | None:
        return self._last_failure

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[AsyncConnection]:
        try:
            async with self._pool.connection() as conn:
                yield conn
        except (psycopg.OperationalError, psycopg.errors.AdminShutdown, TimeoutError) as exc:
            self._mark_failure(exc)
            raise PersistenceUnavailable(str(exc)) from exc
        else:
            self._mark_success()

    async def check(self) -> bool:
        try:
            async with self._pool.connection(
                timeout=float(self._settings.connect_timeout_s)
            ) as conn:
                await conn.execute("SELECT 1")
        except Exception as exc:  # noqa: BLE001 - any failure means "not usable"
            self._mark_failure(exc)
            return False
        self._mark_success()
        return True

    def _mark_failure(self, exc: BaseException) -> None:
        was_available = self._available
        self._available = False
        self._last_failure = self._clock.now()
        if was_available:
            log.warning("database_unavailable", error=str(exc))

    def _mark_success(self) -> None:
        was_available = self._available
        self._available = True
        self._last_success = self._clock.now()
        if not was_available:
            log.info("database_available")

    @property
    def conninfo(self) -> str:
        """LISTEN needs its own session, outside the pool."""
        return self._settings.conninfo
