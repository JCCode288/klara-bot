"""Exposure intervals and played time (06_states §9.2)."""

from __future__ import annotations

from datetime import timedelta

from klara.modules.playback.domain.exposure import Exposure, ExposureTracker
from klara.modules.playback.domain.play import EndReason, Play
from klara.modules.playback.domain.queue import QueueItem, QueueSource
from klara.platform.ids import uuid7
from tests.fakes import at


def item() -> QueueItem:
    return QueueItem.create(
        track_id=uuid7(),
        recording_id=uuid7(),
        title="song",
        artist="artist",
        duration_ms=200_000,
        added_by=11,
        source=QueueSource.REQUEST,
    )


def test_exposure_counts_only_time_present() -> None:
    tracker = ExposureTracker(min_exposure_ms=1000)
    tracker.listener_joined(1, at=at(0))
    tracker.listener_left(1, at=at(30))
    assert tracker.snapshot(at=at(60)) == (Exposure(user_id=1, exposure_ms=30_000),)


def test_listeners_present_less_than_a_second_are_ignored() -> None:
    tracker = ExposureTracker(min_exposure_ms=1000)
    tracker.listener_joined(2, at=at(0))
    tracker.listener_left(2, at=at(0) + timedelta(milliseconds=400))
    assert tracker.snapshot(at=at(10)) == ()


def test_deafened_listener_closes_its_interval() -> None:
    tracker = ExposureTracker()
    tracker.listener_joined(3, at=at(0))
    tracker.listener_left(3, at=at(10))
    tracker.listener_joined(3, at=at(20))
    exposures = tracker.snapshot(at=at(30))
    assert exposures[0].exposure_ms == 20_000


def test_restart_resets_totals_but_keeps_present_listeners() -> None:
    tracker = ExposureTracker()
    tracker.listener_joined(4, at=at(0))
    tracker.restart(at=at(10))
    assert tracker.listener_count == 1
    assert tracker.snapshot(at=at(20))[0].exposure_ms == 10_000


def test_completion_is_capped_at_one() -> None:
    tracker = ExposureTracker()
    tracker.listener_joined(5, at=at(0))
    exposure = tracker.snapshot(at=at(10))[0]
    assert exposure.completion(5_000) == 1.0
    assert exposure.completion(20_000) == 0.5
    assert exposure.completion(0) == 0.0


def test_played_ms_excludes_paused_time() -> None:
    play = Play.start(session_id=uuid7(), item=item(), at=at(0))
    play.pause(at=at(10))
    play.resume(at=at(40))
    assert play.played_ms(at=at(50)) == 20_000


def test_end_reason_is_set_once() -> None:
    play = Play.start(session_id=uuid7(), item=item(), at=at(0))
    played = play.end(at=at(30), reason=EndReason.SKIPPED, skipped_by=9)
    assert played == 30_000
    assert play.end(at=at(60), reason=EndReason.FINISHED) == 30_000
    assert play.end_reason is EndReason.SKIPPED
    assert play.skipped_by == 9


def test_ending_while_paused_stops_the_clock() -> None:
    play = Play.start(session_id=uuid7(), item=item(), at=at(0))
    play.pause(at=at(5))
    assert play.end(at=at(45), reason=EndReason.STOPPED) == 5_000
