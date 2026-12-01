"""activity facade: publish, read, acknowledge, lease, maintain.

Everything about ordering, idempotency and retry is reached through here; no other
module implements a second copy (CLAUDE.md §4).
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from uuid import UUID

import structlog

from klara.modules.activity.application.ports import EventLogRepository, Lease, StoredEvent
from klara.modules.activity.domain.cursor import Cursor
from klara.modules.activity.domain.retry import is_exhausted, next_attempt_delay_s
from klara.platform.db.pool import Database
from klara.platform.db.uow import UnitOfWork, UnitOfWorkFactory
from klara.platform.events.envelope import EventEnvelope
from klara.platform.events.upcasters import UpcasterChain
from klara.platform.observability.metrics import Metrics, timed

log = structlog.get_logger(module="activity")

# The runner is an adapter: it sees the facade, its DTOs and the cursor, nothing else.
__all__ = ["ActivityFacade", "Cursor", "EventBatch", "Lease", "StoredEvent"]


@dataclass(frozen=True, slots=True)
class EventBatch:
    events: tuple[StoredEvent, ...]
    next_cursor: Cursor


class ActivityFacade:
    def __init__(
        self,
        *,
        database: Database,
        repository: EventLogRepository,
        unit_of_work: UnitOfWorkFactory,
        metrics: Metrics,
        upcasters: UpcasterChain | None = None,
    ) -> None:
        self._database = database
        self._repository = repository
        self._unit_of_work = unit_of_work
        self._metrics = metrics
        self._upcasters = upcasters or UpcasterChain()

    async def publish(self, events: Sequence[EventEnvelope]) -> None:
        """Append events in their own transaction (replay, and producers outside a use case)."""
        if not events:
            return
        with timed(self._metrics, "activity", "publish"):
            async with self._unit_of_work() as uow:
                uow.record(*events)

    async def read(
        self, *, subscription: str, partition: int, partitions: int, limit: int
    ) -> EventBatch:
        with timed(self._metrics, "activity", "read"):
            async with self._database.connection() as conn:
                cursor = await self._repository.load_cursor(
                    conn, subscription=subscription, partition=partition
                )
                stored = await self._repository.fetch(
                    conn, cursor=cursor, partitions=partitions, partition=partition, limit=limit
                )
        upcasted = tuple(
            StoredEvent(
                envelope=self._upcasters.apply(item.envelope),
                cursor=item.cursor,
                recorded_at=item.recorded_at,
            )
            for item in stored
        )
        next_cursor = upcasted[-1].cursor if upcasted else cursor
        return EventBatch(events=upcasted, next_cursor=next_cursor)

    async def mark_applied(
        self, uow: UnitOfWork, *, subscription: str, event_id: UUID, cursor: Cursor, partition: int
    ) -> bool:
        """Inbox insert + cursor advance, inside the handler's own transaction.

        Returns False when this subscription already applied the event, which makes
        at-least-once delivery an exactly-once effect (05_data §8.4).
        """
        fresh = await self._repository.remember_applied(
            uow.connection, subscription=subscription, event_id=event_id
        )
        await self._repository.save_cursor(
            uow.connection, subscription=subscription, partition=partition, cursor=cursor
        )
        return fresh

    async def dead_letter(
        self, *, subscription: str, event_id: UUID, error: str, attempts: int
    ) -> None:
        async with self._unit_of_work() as uow:
            await self._repository.dead_letter(
                uow.connection,
                subscription=subscription,
                event_id=event_id,
                error=error,
                attempts=attempts,
            )
        log.warning(
            "dead_lettered", subscription=subscription, event_id=str(event_id), attempts=attempts
        )

    def retry_delay_s(self, attempts: int, *, max_attempts: int, cap_s: float) -> float | None:
        """None means "give up and dead-letter"."""
        if is_exhausted(attempts, max_attempts=max_attempts):
            return None
        return next_attempt_delay_s(attempts, cap_s=cap_s)

    async def acquire_lease(
        self, *, subscription: str, partition: int, owner: str, seconds: int
    ) -> Lease | None:
        async with self._unit_of_work() as uow:
            return await self._repository.acquire_lease(
                uow.connection,
                subscription=subscription,
                partition=partition,
                owner=owner,
                seconds=seconds,
            )

    async def release_lease(self, *, subscription: str, partition: int, owner: str) -> None:
        async with self._unit_of_work() as uow:
            await self._repository.release_lease(
                uow.connection, subscription=subscription, partition=partition, owner=owner
            )

    async def ensure_partitions(self, *, months_ahead: int = 2) -> list[str]:
        async with self._unit_of_work() as uow:
            created = await self._repository.ensure_partitions(
                uow.connection, months_ahead=months_ahead
            )
        log.info("event_partitions_ready", partitions=created)
        return created

    async def observe_backlog(self, *, subscriptions: Sequence[str]) -> None:
        async with self._database.connection() as conn:
            self._metrics.set_gauge(
                "klara_dead_letters", await self._repository.dead_letter_count(conn)
            )
            for subscription in subscriptions:
                lag = await self._repository.lag_seconds(conn, subscription=subscription)
                self._metrics.set_gauge(
                    "klara_subscription_lag_seconds", lag or 0.0, {"subscription": subscription}
                )
