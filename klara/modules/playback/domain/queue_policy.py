"""What happens to a song when it ends: Strategy + a Shuffle decorator (04_player §7.5)."""

from __future__ import annotations

import random
from typing import Protocol

from klara.modules.playback.domain.queue import Queue, QueueItem


class QueuePolicy(Protocol):
    @property
    def name(self) -> str: ...

    def after_play(self, queue: Queue, finished: QueueItem) -> None: ...

    def loop_index_for(self, finished: QueueItem, previous_loop_index: int) -> int: ...


class RepeatOff:
    name = "off"

    def after_play(self, queue: Queue, finished: QueueItem) -> None:
        return None

    def loop_index_for(self, finished: QueueItem, previous_loop_index: int) -> int:
        return 0


class RepeatOne:
    name = "one"

    def after_play(self, queue: Queue, finished: QueueItem) -> None:
        # The finished item has already been popped, so the head is the next song: this
        # song has to go in front of it to play again.
        queue.push_front(finished.renumbered(0))

    def loop_index_for(self, finished: QueueItem, previous_loop_index: int) -> int:
        return previous_loop_index + 1


class RepeatQueue:
    name = "queue"

    def after_play(self, queue: Queue, finished: QueueItem) -> None:
        queue.append(finished.copy_for_requeue())

    def loop_index_for(self, finished: QueueItem, previous_loop_index: int) -> int:
        return previous_loop_index + 1


class Shuffle:
    """Wraps any policy: the queue tail is reshuffled after every song."""

    def __init__(self, inner: QueuePolicy, *, rng: random.Random | None = None) -> None:
        self._inner = inner
        self._rng = rng or random.Random()

    @property
    def name(self) -> str:
        return f"{self._inner.name}+shuffle"

    def after_play(self, queue: Queue, finished: QueueItem) -> None:
        self._inner.after_play(queue, finished)
        items = list(queue.items)
        if len(items) > 1:
            head, tail = items[0], items[1:]
            self._rng.shuffle(tail)
            queue.replace_all([head, *tail])

    def loop_index_for(self, finished: QueueItem, previous_loop_index: int) -> int:
        return self._inner.loop_index_for(finished, previous_loop_index)


def policy_for(repeat_mode: str, *, shuffle: bool = False) -> QueuePolicy:
    policies: dict[str, QueuePolicy] = {
        "off": RepeatOff(),
        "one": RepeatOne(),
        "queue": RepeatQueue(),
    }
    base = policies[repeat_mode]
    return Shuffle(base) if shuffle else base
