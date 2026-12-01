"""Track availability and recording merges (06_states §9.4)."""

from __future__ import annotations

from datetime import timedelta

import pytest

from klara.modules.catalog.domain.availability import Availability
from klara.modules.catalog.domain.errors import RecordingAlreadyMerged
from klara.modules.catalog.domain.recording import Recording, RecordingStatus
from klara.modules.catalog.domain.track import Track
from klara.platform.ids import uuid7
from tests.fakes import at


def track() -> Track:
    return Track.discovered(
        provider="ytdlp",
        external_id="abc",
        recording_id=uuid7(),
        title="song",
        artist_text="artist",
        duration_ms=1000,
        isrc=None,
        playable=True,
        url="https://test/abc",
    )


def test_two_failures_within_a_day_degrade_the_track() -> None:
    item = track()
    assert item.record_failure(at=at(0), permanent=False) is Availability.AVAILABLE
    assert item.record_failure(at=at(10), permanent=False) is Availability.DEGRADED


def test_five_failures_make_it_unavailable() -> None:
    item = track()
    for index in range(5):
        availability = item.record_failure(at=at(index), permanent=False)
    assert availability is Availability.UNAVAILABLE
    assert not availability.is_playable


def test_a_definitive_error_is_unavailable_at_once() -> None:
    assert track().record_failure(at=at(0), permanent=True) is Availability.UNAVAILABLE


def test_the_failure_window_resets_after_a_day() -> None:
    item = track()
    item.record_failure(at=at(0), permanent=False)
    later = at(0) + timedelta(hours=25)
    assert item.record_failure(at=later, permanent=False) is Availability.AVAILABLE
    assert item.failure_count == 1


def test_success_clears_the_failure_count() -> None:
    item = track()
    item.record_failure(at=at(0), permanent=False)
    item.record_failure(at=at(1), permanent=False)
    assert item.record_success(at=at(2)) is Availability.AVAILABLE
    assert item.failure_count == 0


def test_a_new_recording_is_provisional() -> None:
    recording = Recording.provisional(artist="a", title="b", duration_ms=None)
    assert recording.status is RecordingStatus.PROVISIONAL
    assert recording.merged_into is None


def test_a_recording_merges_once_and_never_into_itself() -> None:
    source = Recording.provisional(artist="a", title="b", duration_ms=None)
    target = Recording.provisional(artist="a", title="b", duration_ms=None)
    source.merge_into(target)
    assert source.status is RecordingStatus.MERGED
    assert source.merged_into == target.recording_id
    with pytest.raises(RecordingAlreadyMerged):
        source.merge_into(target)
    with pytest.raises(RecordingAlreadyMerged):
        target.merge_into(target)
