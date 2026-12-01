"""playback's published contract (03_modules §6.5)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from klara.platform.events.registry import event_registry

PRODUCER = "playback"


@event_registry.register
@dataclass(frozen=True, slots=True)
class SessionStarted:
    event_type: ClassVar[str] = "session.started"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = PRODUCER

    session_id: str
    channel_id: int


@event_registry.register
@dataclass(frozen=True, slots=True)
class SessionEnded:
    event_type: ClassVar[str] = "session.ended"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = PRODUCER

    session_id: str
    channel_id: int
    end_reason: str


@event_registry.register
@dataclass(frozen=True, slots=True)
class SongRequested:
    event_type: ClassVar[str] = "song.requested"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = PRODUCER

    track_id: str
    recording_id: str
    source: str
    origin_track_id: str | None = None
    playlist_id: str | None = None


@event_registry.register
@dataclass(frozen=True, slots=True)
class PlayStarted:
    event_type: ClassVar[str] = "play.started"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = PRODUCER

    play_id: str
    session_id: str
    track_id: str
    recording_id: str
    source: str
    requested_by: int | None
    loop_index: int


@event_registry.register
@dataclass(frozen=True, slots=True)
class Listener:
    """Nested payload of `play.ended`; registered so F4 covers its shape too."""

    event_type: ClassVar[str] = "play.ended.listener"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = PRODUCER

    user_id: int
    exposure_ms: int


@event_registry.register
@dataclass(frozen=True, slots=True)
class PlayEnded:
    event_type: ClassVar[str] = "play.ended"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = PRODUCER

    play_id: str
    session_id: str
    track_id: str
    recording_id: str
    played_ms: int
    end_reason: str
    loop_index: int
    listeners: tuple[Listener, ...]
    skipped_by: int | None = None


@event_registry.register
@dataclass(frozen=True, slots=True)
class QueueChanged:
    event_type: ClassVar[str] = "queue.changed"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = PRODUCER

    op: str
    item_ids: tuple[str, ...]
    size: int


@event_registry.register
@dataclass(frozen=True, slots=True)
class ReactionChanged:
    event_type: ClassVar[str] = "reaction.changed"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = PRODUCER

    play_id: str
    recording_id: str
    value: int


@event_registry.register
@dataclass(frozen=True, slots=True)
class CommandUsed:
    event_type: ClassVar[str] = "command.used"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = PRODUCER

    command: str
    latency_ms: int
    outcome: str
