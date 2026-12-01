"""One play: the song currently on air (06_states §9.2)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import UUID

from klara.modules.playback.domain.queue import QueueItem
from klara.platform.ids import uuid7


class EndReason(StrEnum):
    FINISHED = "finished"
    SKIPPED = "skipped"
    STOPPED = "stopped"
    ERROR = "error"


@dataclass(slots=True)
class Play:
    play_id: UUID
    session_id: UUID
    item: QueueItem
    started_at: datetime
    loop_index: int = 0
    paused_at: datetime | None = None
    paused_total: timedelta = field(default_factory=timedelta)
    ended_at: datetime | None = None
    end_reason: EndReason | None = None
    skipped_by: int | None = None

    @classmethod
    def start(cls, *, session_id: UUID, item: QueueItem, at: datetime, loop_index: int = 0) -> Play:
        return cls(
            play_id=uuid7(),
            session_id=session_id,
            item=item,
            started_at=at,
            loop_index=loop_index,
        )

    def pause(self, *, at: datetime) -> None:
        if self.paused_at is None:
            self.paused_at = at

    def resume(self, *, at: datetime) -> None:
        if self.paused_at is not None:
            self.paused_total += at - self.paused_at
            self.paused_at = None

    def end(self, *, at: datetime, reason: EndReason, skipped_by: int | None = None) -> int:
        """`played_ms` counts running time only; `end_reason` is set exactly once."""
        if self.end_reason is not None:
            return self.played_ms(at=self.ended_at or at)
        self.resume(at=at)
        self.ended_at = at
        self.end_reason = reason
        self.skipped_by = skipped_by
        return self.played_ms(at=at)

    def played_ms(self, *, at: datetime) -> int:
        paused = self.paused_total
        if self.paused_at is not None:
            paused += at - self.paused_at
        running = (at - self.started_at) - paused
        return max(int(running.total_seconds() * 1000), 0)
