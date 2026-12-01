"""One item on one provider, plus its availability state machine (06_states §9.4)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from klara.modules.catalog.domain.availability import (
    FAILURE_WINDOW_HOURS,
    UNAVAILABLE_AFTER_FAILURES,
    Availability,
    availability_for,
)
from klara.platform.ids import uuid7


@dataclass(slots=True)
class Track:
    track_id: UUID
    provider: str
    external_id: str
    recording_id: UUID
    title: str
    artist_text: str
    duration_ms: int | None
    isrc: str | None
    playable: bool
    availability: Availability = Availability.AVAILABLE
    failure_count: int = 0
    last_checked_at: datetime | None = None
    url: str = ""

    @classmethod
    def discovered(
        cls,
        *,
        provider: str,
        external_id: str,
        recording_id: UUID,
        title: str,
        artist_text: str,
        duration_ms: int | None,
        isrc: str | None,
        playable: bool,
        url: str,
    ) -> Track:
        return cls(
            track_id=uuid7(),
            provider=provider,
            external_id=external_id,
            recording_id=recording_id,
            title=title,
            artist_text=artist_text,
            duration_ms=duration_ms,
            isrc=isrc,
            playable=playable,
            url=url,
        )

    def record_failure(self, *, at: datetime, permanent: bool) -> Availability:
        """`last_checked_at` doubles as the start of the failure window."""
        if permanent:
            self.failure_count = UNAVAILABLE_AFTER_FAILURES
        elif self._window_expired(at):
            self.failure_count = 1
        else:
            self.failure_count += 1
        self.last_checked_at = at
        self.availability = availability_for(self.failure_count)
        return self.availability

    def record_success(self, *, at: datetime) -> Availability:
        self.failure_count = 0
        self.last_checked_at = at
        self.availability = Availability.AVAILABLE
        return self.availability

    def _window_expired(self, at: datetime) -> bool:
        if self.last_checked_at is None:
            return True
        return at - self.last_checked_at > timedelta(hours=FAILURE_WINDOW_HOURS)
