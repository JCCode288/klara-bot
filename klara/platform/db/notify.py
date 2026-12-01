"""LISTEN on a dedicated session, so producers can wake readers immediately.

Used for `events_new` (subscription runner) and `settings_changed` (bot settings cache).
Falls back to the caller's polling interval whenever the connection is down.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Sequence

import psycopg
import structlog
from psycopg import sql

log = structlog.get_logger(module="platform.db")


class NotificationListener:
    def __init__(
        self, conninfo: str, channels: Sequence[str], *, reconnect_delay_s: float = 2.0
    ) -> None:
        self._conninfo = conninfo
        self._channels = tuple(channels)
        self._reconnect_delay_s = reconnect_delay_s

    async def listen(self, stop: asyncio.Event) -> AsyncIterator[str]:
        """Yield channel names as notifications arrive; never raises on connection loss."""
        while not stop.is_set():
            try:
                async with await psycopg.AsyncConnection.connect(
                    self._conninfo, autocommit=True
                ) as conn:
                    for channel in self._channels:
                        await conn.execute(sql.SQL("LISTEN {}").format(sql.Identifier(channel)))
                    log.info("listening", channels=list(self._channels))
                    async for notification in conn.notifies():
                        yield notification.channel
                        if stop.is_set():
                            break
            except Exception as exc:  # noqa: BLE001 - listener must survive any failure
                log.warning("listener_reconnect", error=str(exc))
                try:
                    await asyncio.wait_for(stop.wait(), timeout=self._reconnect_delay_s)
                except TimeoutError:
                    continue
