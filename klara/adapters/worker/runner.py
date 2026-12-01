"""Subscription runner (05_data §8.4).

One implementation for every subscription: lease the partition, read a batch in
`(tx_id, position)` order, and apply each event with its inbox row and cursor advance in
the handler's own transaction. At-least-once delivery becomes an exactly-once effect.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

import structlog

from klara.modules.activity.api import ActivityFacade, StoredEvent
from klara.platform.config import WorkerSettings
from klara.platform.db.notify import NotificationListener
from klara.platform.db.uow import UnitOfWork, UnitOfWorkFactory
from klara.platform.errors import PersistenceUnavailable
from klara.platform.observability.metrics import Metrics

log = structlog.get_logger(module="worker")

Handler = Callable[[UnitOfWork, StoredEvent], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class Subscription:
    name: str
    event_types: frozenset[str]
    handle: Handler


class SubscriptionRunner:
    def __init__(
        self,
        *,
        activity: ActivityFacade,
        unit_of_work: UnitOfWorkFactory,
        settings: WorkerSettings,
        metrics: Metrics,
        owner: str,
        subscriptions: Sequence[Subscription],
        listener: NotificationListener | None = None,
    ) -> None:
        self._activity = activity
        self._unit_of_work = unit_of_work
        self._settings = settings
        self._metrics = metrics
        self._owner = owner
        self._subscriptions = tuple(subscriptions)
        self._listener = listener
        self._wakeup = asyncio.Event()

    async def run(self, stop: asyncio.Event) -> None:
        if not self._subscriptions:
            log.info("no_subscriptions")
            return
        tasks = [
            asyncio.create_task(self._pump(subscription, stop), name=f"sub-{subscription.name}")
            for subscription in self._subscriptions
        ]
        if self._listener is not None:
            tasks.append(asyncio.create_task(self._listen(stop), name="sub-listener"))
        await asyncio.gather(*tasks)

    async def _listen(self, stop: asyncio.Event) -> None:
        assert self._listener is not None  # noqa: S101 - guarded by the caller
        async for _channel in self._listener.listen(stop):
            self._wakeup.set()

    async def _pump(self, subscription: Subscription, stop: asyncio.Event) -> None:
        partition = self._settings.partition_index
        while not stop.is_set():
            try:
                lease = await self._activity.acquire_lease(
                    subscription=subscription.name,
                    partition=partition,
                    owner=self._owner,
                    seconds=self._settings.lease_seconds,
                )
                if lease is None:
                    await self._sleep(stop, self._settings.lease_renew_seconds)
                    continue
                applied = await self._drain(subscription, partition)
                if applied == 0:
                    await self._sleep(stop, self._settings.poll_interval_s)
            except PersistenceUnavailable as exc:
                log.warning("subscription_degraded", subscription=subscription.name, error=str(exc))
                await self._sleep(stop, self._settings.poll_interval_s * 5)
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - a runner must not die
                log.error("subscription_failed", subscription=subscription.name, error=str(exc))
                await self._sleep(stop, self._settings.poll_interval_s * 5)

    async def _drain(self, subscription: Subscription, partition: int) -> int:
        batch = await self._activity.read(
            subscription=subscription.name,
            partition=partition,
            partitions=self._settings.partitions,
            limit=self._settings.batch_size,
        )
        applied = 0
        for stored in batch.events:
            if await self._apply(subscription, stored, partition):
                applied += 1
        if batch.events:
            self._metrics.increment(
                "klara_events_applied",
                {"subscription": subscription.name},
                value=float(applied),
            )
        return applied

    async def _apply(self, subscription: Subscription, stored: StoredEvent, partition: int) -> bool:
        attempts = 0
        while True:
            attempts += 1
            try:
                async with self._unit_of_work() as uow:
                    fresh = await self._activity.mark_applied(
                        uow,
                        subscription=subscription.name,
                        event_id=stored.envelope.event_id,
                        cursor=stored.cursor,
                        partition=partition,
                    )
                    if fresh and stored.envelope.type in subscription.event_types:
                        await subscription.handle(uow, stored)
                return True
            except PersistenceUnavailable:
                raise
            except Exception as exc:  # noqa: BLE001 - retried, then dead-lettered
                delay = self._activity.retry_delay_s(
                    attempts,
                    max_attempts=self._settings.max_attempts,
                    cap_s=self._settings.backoff_cap_s,
                )
                if delay is None:
                    await self._activity.dead_letter(
                        subscription=subscription.name,
                        event_id=stored.envelope.event_id,
                        error=repr(exc),
                        attempts=attempts,
                    )
                    return False
                log.warning(
                    "handler_retry",
                    subscription=subscription.name,
                    event_id=str(stored.envelope.event_id),
                    attempts=attempts,
                    delay_s=delay,
                )
                await asyncio.sleep(delay)

    async def _sleep(self, stop: asyncio.Event, seconds: float) -> None:
        self._wakeup.clear()
        waiters = [asyncio.create_task(stop.wait()), asyncio.create_task(self._wakeup.wait())]
        try:
            await asyncio.wait(waiters, timeout=seconds, return_when=asyncio.FIRST_COMPLETED)
        finally:
            for waiter in waiters:
                waiter.cancel()
