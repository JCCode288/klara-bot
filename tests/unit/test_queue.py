"""Queue invariants: contiguous positions, one writer, no silent drops (06_states §9.3)."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from klara.modules.playback.domain.errors import ItemNotInQueue, QueueFull
from klara.modules.playback.domain.fingerprint import title_fingerprint
from klara.modules.playback.domain.queue import Queue, QueueItem, QueueSource
from klara.platform.ids import uuid7


def item(title: str = "song") -> QueueItem:
    return QueueItem.create(
        track_id=uuid7(),
        recording_id=uuid7(),
        title=title,
        artist="artist",
        duration_ms=1000,
        added_by=1,
        source=QueueSource.REQUEST,
    )


def test_append_keeps_positions_contiguous() -> None:
    queue = Queue()
    for index in range(5):
        queue.append(item(f"s{index}"))
    assert [entry.position for entry in queue.items] == [0, 1, 2, 3, 4]


def test_insert_next_goes_behind_the_playing_item() -> None:
    queue = Queue()
    queue.append(item("playing"))
    queue.append(item("later"))
    queue.insert_next(item("next"))
    assert [entry.title for entry in queue.items] == ["playing", "next", "later"]


def test_insert_next_on_empty_queue_becomes_the_head() -> None:
    queue = Queue()
    queue.insert_next(item("only"))
    assert queue.head() is not None
    assert queue.head().title == "only"  # type: ignore[union-attr]


def test_remove_renumbers_and_reports_unknown_positions() -> None:
    queue = Queue()
    for index in range(3):
        queue.append(item(f"s{index}"))
    removed = queue.remove_at(1)
    assert removed.title == "s1"
    assert [entry.position for entry in queue.items] == [0, 1]
    with pytest.raises(ItemNotInQueue):
        queue.remove_at(5)


def test_move_keeps_every_item() -> None:
    queue = Queue()
    entries = [queue.append(item(f"s{index}")) for index in range(4)]
    queue.move(entries[3].item_id, 0)
    assert [entry.title for entry in queue.items] == ["s3", "s0", "s1", "s2"]
    assert [entry.position for entry in queue.items] == [0, 1, 2, 3]


def test_capacity_is_enforced() -> None:
    queue = Queue(max_items=2)
    queue.append(item())
    queue.append(item())
    with pytest.raises(QueueFull):
        queue.append(item())


def test_find_duplicate_matches_the_same_provider_item() -> None:
    queue = Queue()
    first = item("a song")
    queue.append(first)
    queue.append(item("something else"))

    found = queue.find_duplicate(track_id=first.track_id, recording_id=uuid7(), fingerprint="nope")

    assert found is not None
    assert found.item.item_id == first.item_id
    assert str(found.reason) == "track"


def test_find_duplicate_matches_the_same_recording() -> None:
    queue = Queue()
    first = item("a song")
    queue.append(first)

    found = queue.find_duplicate(
        track_id=uuid7(), recording_id=first.recording_id, fingerprint="nope"
    )

    assert found is not None
    assert str(found.reason) == "recording"


def test_find_duplicate_matches_a_differently_decorated_title() -> None:
    queue = Queue()
    queued = QueueItem.create(
        track_id=uuid7(),
        recording_id=uuid7(),
        title="Tabun (Official Video)",
        artist="YOASOBI",
        duration_ms=1000,
        added_by=1,
        source=QueueSource.REQUEST,
    )
    queue.append(queued)

    found = queue.find_duplicate(
        track_id=uuid7(),
        recording_id=uuid7(),
        fingerprint=title_fingerprint("YOASOBI", "tabun"),
    )

    assert found is not None
    assert str(found.reason) == "title"


def test_find_duplicate_prefers_the_strongest_signal() -> None:
    queue = Queue()
    by_title = QueueItem.create(
        track_id=uuid7(),
        recording_id=uuid7(),
        title="Tabun",
        artist="YOASOBI",
        duration_ms=1000,
        added_by=1,
        source=QueueSource.REQUEST,
    )
    by_track = QueueItem.create(
        track_id=uuid7(),
        recording_id=uuid7(),
        title="Something else",
        artist="Another",
        duration_ms=1000,
        added_by=1,
        source=QueueSource.REQUEST,
    )
    queue.append(by_title)
    queue.append(by_track)

    found = queue.find_duplicate(
        track_id=by_track.track_id,
        recording_id=uuid7(),
        fingerprint=title_fingerprint("YOASOBI", "Tabun"),
    )

    assert found is not None
    assert found.item.item_id == by_track.item_id, "track beats title even further down the queue"


def test_find_duplicate_returns_nothing_for_a_new_song() -> None:
    queue = Queue()
    queue.append(item("a song"))

    assert queue.find_duplicate(track_id=uuid7(), recording_id=uuid7(), fingerprint="fresh") is None


def test_requeue_copy_is_a_new_item() -> None:
    original = item("again")
    copy = original.copy_for_requeue()
    assert copy.item_id != original.item_id
    assert copy.track_id == original.track_id


@settings(max_examples=50, deadline=None)
@given(
    operations=st.lists(
        st.sampled_from(["append", "pop", "remove_head", "insert_next"]), min_size=0, max_size=30
    )
)
def test_positions_stay_contiguous_under_any_sequence(operations: list[str]) -> None:
    queue = Queue(max_items=100)
    for operation in operations:
        if operation == "append":
            queue.append(item())
        elif operation == "insert_next":
            queue.insert_next(item())
        elif operation == "pop":
            queue.pop_head()
        elif queue.items:
            queue.remove(queue.items[0].item_id)
        assert [entry.position for entry in queue.items] == list(range(len(queue)))
