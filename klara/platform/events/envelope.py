"""One envelope for every integration event (03_modules §6.5).

Payload classes live in each module's `events.py` as frozen dataclasses of primitives and
declare their own `type` and `version`. Consumers must ignore unknown payload fields.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import Any, ClassVar, Protocol, runtime_checkable
from uuid import UUID

from klara.platform.clock import Clock
from klara.platform.ids import uuid7

CorrelationId = UUID


@runtime_checkable
class EventPayload(Protocol):
    event_type: ClassVar[str]
    event_version: ClassVar[int]
    producer: ClassVar[str]


@dataclass(frozen=True, slots=True)
class EventEnvelope:
    event_id: UUID
    type: str
    version: int
    occurred_at: datetime
    producer: str
    payload: Mapping[str, Any]
    guild_id: int | None = None
    user_id: int | None = None
    correlation_id: CorrelationId | None = None

    def with_payload(self, payload: Mapping[str, Any], version: int) -> EventEnvelope:
        return dataclasses.replace(self, payload=payload, version=version)


def envelope_for(
    payload: EventPayload,
    *,
    clock: Clock,
    guild_id: int | None = None,
    user_id: int | None = None,
    correlation_id: CorrelationId | None = None,
    occurred_at: datetime | None = None,
) -> EventEnvelope:
    return EventEnvelope(
        event_id=uuid7(),
        type=payload.event_type,
        version=payload.event_version,
        occurred_at=occurred_at or clock.now(),
        producer=payload.producer,
        payload=to_payload_dict(payload),
        guild_id=guild_id,
        user_id=user_id,
        correlation_id=correlation_id,
    )


def to_payload_dict(payload: EventPayload) -> Mapping[str, Any]:
    if not dataclasses.is_dataclass(payload):
        raise TypeError(f"event payload {type(payload)!r} must be a frozen dataclass")
    return {k: _jsonable(v) for k, v in dataclasses.asdict(payload).items()}  # type: ignore[call-overload]


def _jsonable(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_jsonable(v) for v in value]
    if isinstance(value, dict):
        return {k: _jsonable(v) for k, v in value.items()}
    return value
