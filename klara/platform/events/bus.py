"""EventBus port.

The production implementation is the transactional outbox inside the Unit of Work
(`klara.platform.db.uow`): events are inserted in the same transaction as the state
change, so there is never state without its event. A direct bus exists only for
out-of-transaction producers (adapters reporting `command.used`) and tests.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

from klara.platform.events.envelope import EventEnvelope


class EventBus(Protocol):
    async def publish(self, events: Sequence[EventEnvelope]) -> None: ...


class NullEventBus:
    """Drops events. Used by read-only roles and by domain tests."""

    def __init__(self) -> None:
        self.published: list[EventEnvelope] = []

    async def publish(self, events: Sequence[EventEnvelope]) -> None:
        self.published.extend(events)
