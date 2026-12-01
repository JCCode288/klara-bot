"""The live queue (06_states §9.3). Positions stay contiguous; the actor is its only writer."""

from __future__ import annotations

from dataclasses import dataclass, replace
from enum import StrEnum
from uuid import UUID

from klara.modules.playback.domain.errors import ItemNotInQueue, QueueFull
from klara.modules.playback.domain.fingerprint import title_fingerprint
from klara.platform.ids import uuid7


class DuplicateReason(StrEnum):
    TRACK = "track"
    RECORDING = "recording"
    TITLE = "title"


class QueueSource(StrEnum):
    REQUEST = "request"
    PLAYLIST = "playlist"
    RECOMMENDATION = "recommendation"


@dataclass(frozen=True, slots=True)
class QueueItem:
    item_id: UUID
    track_id: UUID
    recording_id: UUID
    title: str
    artist: str
    duration_ms: int | None
    added_by: int | None
    source: QueueSource
    position: int
    origin_track_id: UUID | None = None
    playlist_id: UUID | None = None

    @classmethod
    def create(
        cls,
        *,
        track_id: UUID,
        recording_id: UUID,
        title: str,
        artist: str,
        duration_ms: int | None,
        added_by: int | None,
        source: QueueSource,
        position: int = 0,
        origin_track_id: UUID | None = None,
        playlist_id: UUID | None = None,
    ) -> QueueItem:
        return cls(
            item_id=uuid7(),
            track_id=track_id,
            recording_id=recording_id,
            title=title,
            artist=artist,
            duration_ms=duration_ms,
            added_by=added_by,
            source=source,
            position=position,
            origin_track_id=origin_track_id,
            playlist_id=playlist_id,
        )

    @property
    def fingerprint(self) -> str:
        """Derived, not stored: no column, no migration, no stale copy to re-sync."""
        return title_fingerprint(self.artist, self.title)

    def duplicate_of(
        self, *, track_id: UUID, recording_id: UUID, fingerprint: str
    ) -> DuplicateReason | None:
        """Strongest signal first (ADR 018)."""
        if self.track_id == track_id:
            return DuplicateReason.TRACK
        if self.recording_id == recording_id:
            return DuplicateReason.RECORDING
        if self.fingerprint == fingerprint:
            return DuplicateReason.TITLE
        return None

    def renumbered(self, position: int) -> QueueItem:
        return replace(self, position=position)

    def copy_for_requeue(self) -> QueueItem:
        """RepeatQueue appends a *new* item at the tail (§9.3)."""
        return replace(self, item_id=uuid7(), position=0)


@dataclass(frozen=True, slots=True)
class Duplicate:
    item: QueueItem
    reason: DuplicateReason


def _key_for(item: QueueItem, reason: DuplicateReason) -> UUID | str:
    match reason:
        case DuplicateReason.TRACK:
            return item.track_id
        case DuplicateReason.RECORDING:
            return item.recording_id
        case DuplicateReason.TITLE:
            return item.fingerprint


class Queue:
    def __init__(self, items: list[QueueItem] | None = None, *, max_items: int = 500) -> None:
        self._items = [item.renumbered(index) for index, item in enumerate(items or [])]
        self._max_items = max_items

    @property
    def items(self) -> tuple[QueueItem, ...]:
        return tuple(self._items)

    def __len__(self) -> int:
        return len(self._items)

    def head(self) -> QueueItem | None:
        return self._items[0] if self._items else None

    def find_duplicate(
        self, *, track_id: UUID, recording_id: UUID, fingerprint: str
    ) -> Duplicate | None:
        """The first queued song that is the same recording (ADR 018).

        Tier by tier across the whole queue, not item by item: an exact track match further
        down beats a title match near the head. A linear scan is enough — a queue holds at
        most a few hundred items, and an index would be a second source of truth to keep in
        step with every edit.
        """
        wanted = {
            DuplicateReason.TRACK: track_id,
            DuplicateReason.RECORDING: recording_id,
            DuplicateReason.TITLE: fingerprint,
        }
        for reason, value in wanted.items():
            for item in self._items:
                if _key_for(item, reason) == value:
                    return Duplicate(item=item, reason=reason)
        return None

    def append(self, item: QueueItem) -> QueueItem:
        self._guard_capacity(1)
        placed = item.renumbered(len(self._items))
        self._items.append(placed)
        return placed

    def insert_next(self, item: QueueItem) -> QueueItem:
        """Behind the song on air (position 0), which is what "play next" means."""
        self._guard_capacity(1)
        at = 1 if self._items else 0
        self._items.insert(at, item)
        self._renumber()
        return self._items[at]

    def push_front(self, item: QueueItem) -> QueueItem:
        """At the very head — used by RepeatOne, after the finished song was popped."""
        self._guard_capacity(1)
        self._items.insert(0, item)
        self._renumber()
        return self._items[0]

    def replace_all(self, items: list[QueueItem]) -> None:
        if len(items) > self._max_items:
            raise QueueFull(f"a queue holds at most {self._max_items} songs")
        self._items = [item.renumbered(index) for index, item in enumerate(items)]

    def pop_head(self) -> QueueItem | None:
        if not self._items:
            return None
        head = self._items.pop(0)
        self._renumber()
        return head

    def remove_at(self, position: int) -> QueueItem:
        if not 0 <= position < len(self._items):
            raise ItemNotInQueue(f"there is no song at position {position + 1}")
        removed = self._items.pop(position)
        self._renumber()
        return removed

    def remove(self, item_id: UUID) -> QueueItem:
        for index, item in enumerate(self._items):
            if item.item_id == item_id:
                return self.remove_at(index)
        raise ItemNotInQueue(str(item_id))

    def move(self, item_id: UUID, new_position: int) -> QueueItem:
        item = self.remove(item_id)
        target = max(0, min(new_position, len(self._items)))
        self._items.insert(target, item)
        self._renumber()
        return self._items[target]

    def clear(self) -> None:
        self._items.clear()

    def _guard_capacity(self, incoming: int) -> None:
        if len(self._items) + incoming > self._max_items:
            raise QueueFull(f"a queue holds at most {self._max_items} songs")

    def _renumber(self) -> None:
        self._items = [item.renumbered(index) for index, item in enumerate(self._items)]
