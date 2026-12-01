"""Leased scheduled jobs (06_states §9.12).

A lease makes each job single-owner across worker replicas; an expired lease is taken
over by another worker.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

import structlog

from klara.modules.activity.api import ActivityFacade
from klara.platform.errors import PersistenceUnavailable

log = structlog.get_logger(module="worker")


@dataclass(frozen=True, slots=True)
class ScheduledJob:
    name: str
    interval_s: float
    run: Callable[[], Awaitable[None]]


class Scheduler:
    def __init__(
        self,
        *,
        activity: ActivityFacade,
        owner: str,
        jobs: Sequence[ScheduledJob],
        lease_seconds: int,
    ) -> None:
        self._activity = activity
        self._owner = owner
        self._jobs = tuple(jobs)
        self._lease_seconds = lease_seconds

    async def run(self, stop: asyncio.Event) -> None:
        if not self._jobs:
            return
        await asyncio.gather(*(self._loop(job, stop) for job in self._jobs))

    async def _loop(self, job: ScheduledJob, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                lease = await self._activity.acquire_lease(
                    subscription=f"job:{job.name}",
                    partition=0,
                    owner=self._owner,
                    seconds=max(self._lease_seconds, int(job.interval_s)),
                )
                if lease is not None:
                    await job.run()
            except PersistenceUnavailable as exc:
                log.warning("job_degraded", job=job.name, error=str(exc))
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 - one failed run must not end the loop
                log.error("job_failed", job=job.name, error=str(exc))
            try:
                await asyncio.wait_for(stop.wait(), timeout=job.interval_s)
                return
            except TimeoutError:
                continue
