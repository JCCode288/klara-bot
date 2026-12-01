"""Publish subscription lag and dead-letter counts for the alerts in 09_security_ops §14."""

from __future__ import annotations

from collections.abc import Sequence

from klara.adapters.worker.scheduler import ScheduledJob
from klara.modules.activity.api import ActivityFacade


def observe_backlog_job(
    activity: ActivityFacade, *, subscriptions: Sequence[str], interval_s: float = 60.0
) -> ScheduledJob:
    async def run() -> None:
        await activity.observe_backlog(subscriptions=subscriptions)

    return ScheduledJob(name="backlog-metrics", interval_s=interval_s, run=run)
