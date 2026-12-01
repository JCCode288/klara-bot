"""Track availability (06_states §9.4)."""

from __future__ import annotations

from enum import StrEnum

DEGRADED_AFTER_FAILURES = 2
UNAVAILABLE_AFTER_FAILURES = 5
FAILURE_WINDOW_HOURS = 24


class Availability(StrEnum):
    AVAILABLE = "available"
    DEGRADED = "degraded"
    UNAVAILABLE = "unavailable"

    @property
    def is_playable(self) -> bool:
        return self is not Availability.UNAVAILABLE


def availability_for(failure_count: int) -> Availability:
    if failure_count >= UNAVAILABLE_AFTER_FAILURES:
        return Availability.UNAVAILABLE
    if failure_count >= DEGRADED_AFTER_FAILURES:
        return Availability.DEGRADED
    return Availability.AVAILABLE
