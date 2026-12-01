"""What the actor answers. Codes, not sentences: wording lives in the adapter's presenter."""

from __future__ import annotations

from dataclasses import dataclass
from uuid import UUID


@dataclass(frozen=True, slots=True)
class Refusal:
    code: str
    detail: str | None = None


@dataclass(frozen=True, slots=True)
class QueuedItemView:
    item_id: UUID
    position: int
    title: str
    artist: str
    duration_ms: int | None
    added_by: int | None


@dataclass(frozen=True, slots=True)
class NowPlayingView:
    play_id: UUID
    item_id: UUID
    track_id: UUID
    recording_id: UUID
    title: str
    artist: str
    duration_ms: int | None
    position_ms: int
    paused: bool
    requested_by: int | None


@dataclass(frozen=True, slots=True)
class DuplicateView:
    """The song is already here, so nothing was queued (ADR 018)."""

    item: QueuedItemView
    reason: str
    now_playing: bool
    can_move: bool


@dataclass(frozen=True, slots=True)
class PlayResult:
    refusal: Refusal | None = None
    started: bool = False
    queued: tuple[QueuedItemView, ...] = ()
    collection_title: str | None = None
    duplicate: DuplicateView | None = None

    @property
    def accepted(self) -> bool:
        return self.refusal is None


@dataclass(frozen=True, slots=True)
class ControlResult:
    refusal: Refusal | None = None
    title: str | None = None
    detail: str | None = None

    @property
    def accepted(self) -> bool:
        return self.refusal is None


@dataclass(frozen=True, slots=True)
class PlaybackSnapshot:
    state: str
    repeat_mode: str
    now_playing: NowPlayingView | None
    upcoming: tuple[QueuedItemView, ...]
    size: int
