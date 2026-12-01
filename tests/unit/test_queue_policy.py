"""Repeat modes and the shuffle decorator (04_player §7.5)."""

from __future__ import annotations

import random

from klara.modules.playback.domain.queue import Queue, QueueItem, QueueSource
from klara.modules.playback.domain.queue_policy import Shuffle, policy_for
from klara.platform.ids import uuid7


def item(title: str) -> QueueItem:
    return QueueItem.create(
        track_id=uuid7(),
        recording_id=uuid7(),
        title=title,
        artist="artist",
        duration_ms=1000,
        added_by=1,
        source=QueueSource.REQUEST,
    )


def test_repeat_off_drops_the_finished_song() -> None:
    queue = Queue()
    finished = item("one")
    queue.append(item("two"))
    policy_for("off").after_play(queue, finished)
    assert [entry.title for entry in queue.items] == ["two"]


def test_repeat_one_puts_the_song_back_at_the_head() -> None:
    queue = Queue()
    finished = item("one")
    queue.append(item("two"))
    policy_for("one").after_play(queue, finished)
    assert [entry.title for entry in queue.items] == ["one", "two"]


def test_repeat_queue_appends_a_new_item_at_the_tail() -> None:
    queue = Queue()
    finished = item("one")
    queue.append(item("two"))
    policy_for("queue").after_play(queue, finished)
    titles = [entry.title for entry in queue.items]
    assert titles == ["two", "one"]
    assert queue.items[-1].item_id != finished.item_id


def test_loop_index_only_grows_while_repeating() -> None:
    finished = item("one")
    assert policy_for("off").loop_index_for(finished, 3) == 0
    assert policy_for("one").loop_index_for(finished, 3) == 4
    assert policy_for("queue").loop_index_for(finished, 0) == 1


def test_shuffle_keeps_the_head_and_the_same_items() -> None:
    queue = Queue()
    for index in range(6):
        queue.append(item(f"s{index}"))
    before = {entry.track_id for entry in queue.items}
    Shuffle(policy_for("off"), rng=random.Random(7)).after_play(queue, item("done"))
    assert queue.items[0].title == "s0"
    assert {entry.track_id for entry in queue.items} == before
    assert [entry.position for entry in queue.items] == list(range(len(queue)))
