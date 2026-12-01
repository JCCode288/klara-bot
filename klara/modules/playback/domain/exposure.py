"""Per-listener exposure (06_states §9.2).

Intervals open on join/undeafen and close on leave/deafen/play end; a listener present
for less than `min_exposure_ms` is ignored.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta


@dataclass(frozen=True, slots=True)
class Exposure:
    user_id: int
    exposure_ms: int

    def completion(self, played_ms: int) -> float:
        if played_ms <= 0:
            return 0.0
        return min(1.0, self.exposure_ms / played_ms)


class ExposureTracker:
    def __init__(self, *, min_exposure_ms: int = 1000) -> None:
        self._open: dict[int, datetime] = {}
        self._totals: dict[int, int] = {}
        self._min_exposure_ms = min_exposure_ms

    def listener_joined(self, user_id: int, *, at: datetime) -> None:
        self._open.setdefault(user_id, at)

    def listener_left(self, user_id: int, *, at: datetime) -> None:
        started = self._open.pop(user_id, None)
        if started is None:
            return
        self._totals[user_id] = self._totals.get(user_id, 0) + _millis(at - started)

    def restart(self, *, at: datetime) -> None:
        """A new song begins: close every interval and start fresh for those present."""
        present = list(self._open)
        for user_id in present:
            self.listener_left(user_id, at=at)
        self._totals.clear()
        for user_id in present:
            self.listener_joined(user_id, at=at)

    def snapshot(self, *, at: datetime) -> tuple[Exposure, ...]:
        totals = dict(self._totals)
        for user_id, started in self._open.items():
            totals[user_id] = totals.get(user_id, 0) + _millis(at - started)
        return tuple(
            Exposure(user_id=user_id, exposure_ms=exposure_ms)
            for user_id, exposure_ms in sorted(totals.items())
            if exposure_ms >= self._min_exposure_ms
        )

    @property
    def listener_count(self) -> int:
        return len(self._open)

    def listeners(self) -> frozenset[int]:
        return frozenset(self._open)


def _millis(delta: timedelta) -> int:
    return max(int(delta.total_seconds() * 1000), 0)
