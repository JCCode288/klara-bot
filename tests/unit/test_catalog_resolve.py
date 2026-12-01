"""ResolveQuery against fake repositories and a fake provider registry (16.4)."""

from __future__ import annotations

import pytest

from klara.modules.catalog.application.resolve import ResolveQuery
from klara.platform.clock import SystemClock
from klara.platform.context import Ctx
from klara.platform.errors import NothingResolved
from klara.providers.base import ResolvedItem, TrackCandidate
from tests import fakes


def candidate(external_id: str = "v1", *, isrc: str | None = None) -> TrackCandidate:
    return TrackCandidate(
        provider="ytdlp",
        external_id=external_id,
        title=f"song {external_id}",
        artists=("artist",),
        duration_ms=210_000,
        isrc=isrc,
        url=f"https://youtu.be/{external_id}",
    )


def build(
    gateway: fakes.FakeSourceGateway,
) -> tuple[
    ResolveQuery,
    fakes.FakeUnitOfWorkFactory,
    fakes.FakeTrackRepository,
    fakes.FakeRecordingRepository,
]:
    unit_of_work = fakes.FakeUnitOfWorkFactory()
    tracks = fakes.FakeTrackRepository()
    recordings = fakes.FakeRecordingRepository()
    use_case = ResolveQuery(
        unit_of_work=unit_of_work,
        tracks=tracks,
        recordings=recordings,
        gateway=gateway,
        clock=SystemClock(),
        search_limit=5,
    )
    return use_case, unit_of_work, tracks, recordings


async def test_a_search_stores_one_track_and_publishes_track_discovered() -> None:
    gateway = fakes.FakeSourceGateway(candidates=(candidate("a"), candidate("b")))
    use_case, unit_of_work, tracks, recordings = build(gateway)

    resolved = await use_case.execute(Ctx(guild_id=1, user_id=2), "yoasobi tabun")

    assert len(resolved.tracks) == 1
    assert resolved.tracks[0].external_id == "a"
    assert len(tracks.by_key) == 1
    assert len(recordings.stored) == 1
    assert unit_of_work.types() == ["track.discovered"]


async def test_a_known_track_is_reused_without_a_new_event() -> None:
    gateway = fakes.FakeSourceGateway(candidates=(candidate("a"),))
    use_case, unit_of_work, tracks, _ = build(gateway)

    first = await use_case.execute(Ctx(guild_id=1), "query")
    second = await use_case.execute(Ctx(guild_id=1), "query")

    assert first.tracks[0].track_id == second.tracks[0].track_id
    assert unit_of_work.types() == ["track.discovered"]
    assert len(tracks.by_key) == 1


async def test_a_url_resolves_a_whole_collection() -> None:
    gateway = fakes.FakeSourceGateway(
        resolved=ResolvedItem(
            tracks=(candidate("a"), candidate("b"), candidate("c")),
            collection_title="My mix",
            collection_id="PL1",
        )
    )
    use_case, unit_of_work, _, _ = build(gateway)

    resolved = await use_case.execute(Ctx(guild_id=1), "https://youtube.com/playlist?list=PL1")

    assert len(resolved.tracks) == 3
    assert resolved.collection_title == "My mix"
    assert unit_of_work.types() == ["track.discovered"] * 3


async def test_tracks_sharing_an_isrc_share_a_recording() -> None:
    gateway = fakes.FakeSourceGateway(
        resolved=ResolvedItem(
            tracks=(candidate("a", isrc="GB1234567890"), candidate("b", isrc="GB1234567890"))
        )
    )
    use_case, _, _, recordings = build(gateway)

    resolved = await use_case.execute(Ctx(guild_id=1), "https://youtube.com/playlist?list=PL")

    assert len({track.recording_id for track in resolved.tracks}) == 1
    assert len(recordings.stored) == 1


async def test_nothing_found_is_a_domain_error() -> None:
    use_case, _, _, _ = build(fakes.FakeSourceGateway(candidates=()))
    with pytest.raises(NothingResolved):
        await use_case.execute(Ctx(guild_id=1), "asdkjhasd")
