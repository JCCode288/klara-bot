"""File outbox for degraded mode (06_states §9.6, 07_runtime_patterns §10.8).

While Postgres is unreachable the bot keeps playing and appends its events here, one
JSON object per line, fsynced per write so a crash cannot lose them. On recovery the
file is replayed in order and only then deleted.
"""

from __future__ import annotations

import asyncio
import json
import os
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from uuid import UUID

import structlog

from klara.platform.events.bus import EventBus
from klara.platform.events.envelope import EventEnvelope

log = structlog.get_logger(module="platform.outbox")

_FILE_NAME = "events.jsonl"
_REPLAY_NAME = "events.replaying.jsonl"


class FileOutbox:
    def __init__(self, directory: Path) -> None:
        self._directory = directory
        self._path = directory / _FILE_NAME
        self._replay_path = directory / _REPLAY_NAME
        self._lock = asyncio.Lock()

    @property
    def path(self) -> Path:
        return self._path

    async def append(self, events: Sequence[EventEnvelope]) -> None:
        if not events:
            return
        async with self._lock:
            await asyncio.to_thread(self._append_sync, events)
        log.info("outbox_buffered", count=len(events))

    def _append_sync(self, events: Sequence[EventEnvelope]) -> None:
        self._directory.mkdir(parents=True, exist_ok=True)
        with self._path.open("a", encoding="utf-8") as handle:
            for envelope in events:
                handle.write(json.dumps(_encode(envelope), separators=(",", ":")) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def pending(self) -> bool:
        return self._path.exists() or self._replay_path.exists()

    async def replay(self, sink: EventBus) -> int:
        """Hand buffered events to `sink.publish(...)` in order; delete only on success.

        An existing replay file means a previous replay was interrupted: it is finished
        first, before anything newly buffered, so order survives a crash.
        """
        async with self._lock:
            if not self._replay_path.exists():
                if not self._path.exists():
                    return 0
                await asyncio.to_thread(os.replace, self._path, self._replay_path)
            envelopes = await asyncio.to_thread(self._read_sync, self._replay_path)

        if envelopes:
            await sink.publish(envelopes)
        await asyncio.to_thread(self._replay_path.unlink, True)
        log.info("outbox_replayed", count=len(envelopes))
        return len(envelopes)

    def _read_sync(self, path: Path) -> list[EventEnvelope]:
        with path.open("r", encoding="utf-8") as handle:
            return [_decode(json.loads(line)) for line in handle if line.strip()]


def _encode(envelope: EventEnvelope) -> dict[str, Any]:
    return {
        "event_id": str(envelope.event_id),
        "type": envelope.type,
        "version": envelope.version,
        "occurred_at": envelope.occurred_at.isoformat(),
        "producer": envelope.producer,
        "guild_id": envelope.guild_id,
        "user_id": envelope.user_id,
        "correlation_id": str(envelope.correlation_id) if envelope.correlation_id else None,
        "payload": envelope.payload,
    }


def _decode(row: dict[str, Any]) -> EventEnvelope:
    return EventEnvelope(
        event_id=UUID(row["event_id"]),
        type=row["type"],
        version=row["version"],
        occurred_at=datetime.fromisoformat(row["occurred_at"]),
        producer=row["producer"],
        payload=row["payload"],
        guild_id=row["guild_id"],
        user_id=row["user_id"],
        correlation_id=UUID(row["correlation_id"]) if row["correlation_id"] else None,
    )
