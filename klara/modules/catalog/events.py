"""catalog's published contract (03_modules §6.5). Additive changes only within a version."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from klara.platform.events.registry import event_registry


@event_registry.register
@dataclass(frozen=True, slots=True)
class TrackDiscovered:
    event_type: ClassVar[str] = "track.discovered"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = "catalog"

    track_id: str
    provider: str
    external_id: str
    recording_id: str
    title: str
    artist: str
    duration_ms: int | None
    isrc: str | None


@event_registry.register
@dataclass(frozen=True, slots=True)
class TrackAvailabilityChanged:
    event_type: ClassVar[str] = "track.availability_changed"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = "catalog"

    track_id: str
    availability: str
    reason: str


@event_registry.register
@dataclass(frozen=True, slots=True)
class RecordingMerged:
    event_type: ClassVar[str] = "recording.merged"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = "catalog"

    from_recording_id: str
    into_recording_id: str
