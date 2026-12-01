"""Create next month's event partition before it is needed (05_data §8.4)."""

from __future__ import annotations

from klara.adapters.worker.scheduler import ScheduledJob
from klara.modules.activity.api import ActivityFacade

_SIX_HOURS = 6 * 3600.0


def ensure_event_partitions_job(activity: ActivityFacade, *, months_ahead: int = 2) -> ScheduledJob:
    async def run() -> None:
        await activity.ensure_partitions(months_ahead=months_ahead)

    return ScheduledJob(name="event-partitions", interval_s=_SIX_HOURS, run=run)
