"""Voice session: open exactly between Ready and Idle (06_states §9.1)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from klara.platform.ids import uuid7


class SessionEndReason(StrEnum):
    LEFT = "left"
    IDLE = "idle"
    EMPTY_CHANNEL = "empty_channel"
    DISCONNECTED = "disconnected"
    CRASH = "crash"


@dataclass(slots=True)
class VoiceSession:
    session_id: UUID
    guild_id: int
    channel_id: int
    started_at: datetime
    ended_at: datetime | None = None
    end_reason: SessionEndReason | None = None

    @classmethod
    def open(cls, *, guild_id: int, channel_id: int, at: datetime) -> VoiceSession:
        return cls(session_id=uuid7(), guild_id=guild_id, channel_id=channel_id, started_at=at)

    def close(self, *, at: datetime, reason: SessionEndReason) -> None:
        if self.ended_at is None:
            self.ended_at = at
            self.end_reason = reason
