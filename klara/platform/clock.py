"""Time is injected, never read from the module scope (keeps domain rules testable)."""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Protocol


class Clock(Protocol):
    def now(self) -> datetime: ...

    def monotonic(self) -> float: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(UTC)

    def monotonic(self) -> float:
        return time.monotonic()


class FrozenClock:
    """Test double; also used by replay jobs that must pin "now"."""

    def __init__(self, at: datetime, monotonic: float = 0.0) -> None:
        self._at = at
        self._monotonic = monotonic

    def now(self) -> datetime:
        return self._at

    def monotonic(self) -> float:
        return self._monotonic

    def advance(self, seconds: float) -> None:
        self._at = self._at.fromtimestamp(self._at.timestamp() + seconds, tz=UTC)
        self._monotonic += seconds
