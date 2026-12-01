"""Replays the file outbox once Postgres is reachable again (06_states §9.6)."""

from __future__ import annotations

import asyncio

import structlog

from klara.platform.db.pool import Database
from klara.platform.errors import PersistenceUnavailable
from klara.platform.events.bus import EventBus
from klara.platform.outbox.file_outbox import FileOutbox

log = structlog.get_logger(module="platform.outbox")


class OutboxReplayer:
    def __init__(
        self,
        *,
        outbox: FileOutbox,
        database: Database,
        sink: EventBus,
        interval_s: float = 10.0,
    ) -> None:
        self._outbox = outbox
        self._database = database
        self._sink = sink
        self._interval_s = interval_s

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=self._interval_s)
                return
            except TimeoutError:
                pass
            if not self._outbox.pending():
                continue
            if not await self._database.check():
                continue
            try:
                await self._outbox.replay(self._sink)
            except PersistenceUnavailable as exc:
                log.warning("outbox_replay_deferred", error=str(exc))
            except Exception as exc:  # noqa: BLE001 - replay must keep trying
                log.error("outbox_replay_failed", error=str(exc))
