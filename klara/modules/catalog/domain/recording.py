"""The canonical song. Tracks point at it; interest and stats are keyed by it (§7.3)."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID

from klara.modules.catalog.domain.errors import RecordingAlreadyMerged
from klara.platform.ids import uuid7


class RecordingStatus(StrEnum):
    PROVISIONAL = "provisional"
    IDENTIFIED = "identified"
    MERGED = "merged"


@dataclass(slots=True)
class Recording:
    recording_id: UUID
    artist: str
    title: str
    status: RecordingStatus = RecordingStatus.PROVISIONAL
    merged_into: UUID | None = None
    mb_recording_id: UUID | None = None
    isrc: str | None = None
    duration_ms: int | None = None

    @classmethod
    def provisional(
        cls, *, artist: str, title: str, duration_ms: int | None, isrc: str | None = None
    ) -> Recording:
        return cls(
            recording_id=uuid7(),
            artist=artist,
            title=title,
            duration_ms=duration_ms,
            isrc=isrc,
        )

    def merge_into(self, target: Recording) -> None:
        if self.status is RecordingStatus.MERGED:
            raise RecordingAlreadyMerged(f"{self.recording_id} is already merged")
        if target.recording_id == self.recording_id:
            raise RecordingAlreadyMerged("a recording cannot merge into itself")
        self.status = RecordingStatus.MERGED
        self.merged_into = target.recording_id
