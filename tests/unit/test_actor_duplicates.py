"""The actor refuses to queue a song twice and offers to promote the existing one (ADR 018)."""

from __future__ import annotations

from klara.modules.playback.application.actor import commands as cmd
from klara.modules.playback.application.ports import SourceHint, TrackRef
from klara.modules.playback.application.results import (
    ControlResult,
    PlaybackSnapshot,
    PlayResult,
)
from klara.platform.context import Ctx
from klara.platform.ids import uuid7
from tests import fakes
from tests.conftest import GUILD_ID, TEXT_CHANNEL_ID, VOICE_CHANNEL_ID, PlayerHarness


def ctx(user_id: int = 1) -> Ctx:
    return Ctx(guild_id=GUILD_ID, user_id=user_id)


def play(query: str = "a song") -> cmd.Play:
    return cmd.Play(
        ctx=ctx(),
        actor_in_voice=True,
        query=query,
        channel_id=VOICE_CHANNEL_ID,
        text_channel_id=TEXT_CHANNEL_ID,
    )


def ref(*, title: str, artist: str = "YOASOBI", track_id: object = None) -> TrackRef:
    identifier = track_id or uuid7()
    return TrackRef(
        track_id=identifier,  # type: ignore[arg-type]
        recording_id=uuid7(),
        title=title,
        artist=artist,
        duration_ms=180_000,
        hint=SourceHint(provider="ytdlp", external_id=str(identifier), url="https://test/x"),
    )


async def snapshot(harness: PlayerHarness) -> PlaybackSnapshot:
    result = await harness.send(cmd.Snapshot(ctx=ctx()))
    assert isinstance(result, PlaybackSnapshot)
    return result


async def test_the_same_track_is_not_queued_twice(harness: PlayerHarness) -> None:
    first, second = fakes.track_ref(title="first"), fakes.track_ref(title="second")
    harness.catalog.refs = (first,)
    await harness.send(play())
    harness.catalog.refs = (second,)
    await harness.send(play())

    harness.catalog.refs = (second,)  # the same resolve as a moment ago
    result = await harness.send(play())

    assert isinstance(result, PlayResult)
    assert result.queued == ()
    assert result.duplicate is not None
    assert result.duplicate.reason == "track"
    assert result.duplicate.now_playing is False
    assert result.duplicate.can_move is True
    assert (await snapshot(harness)).size == 2, "nothing was added"


async def test_a_duplicate_of_the_song_on_air_says_so_and_offers_nothing(
    harness: PlayerHarness,
) -> None:
    playing = fakes.track_ref(title="on air")
    harness.catalog.refs = (playing,)
    await harness.send(play())

    result = await harness.send(play())

    assert isinstance(result, PlayResult)
    assert result.duplicate is not None
    assert result.duplicate.now_playing is True
    assert result.duplicate.can_move is False
    assert result.duplicate.item.title == "on air"
    assert (await snapshot(harness)).size == 1


async def test_a_differently_decorated_title_counts_as_the_same_song(
    harness: PlayerHarness,
) -> None:
    harness.catalog.refs = (ref(title="Yoru ni Kakeru"),)
    await harness.send(play())  # this one goes on air
    harness.catalog.refs = (ref(title="Tabun"),)
    await harness.send(play())

    harness.catalog.refs = (ref(title="Tabun (Official Video) [4K]"),)
    result = await harness.send(play())

    assert isinstance(result, PlayResult)
    assert result.duplicate is not None
    assert result.duplicate.reason == "title"
    assert result.duplicate.now_playing is False
    assert result.duplicate.item.title == "Tabun"


async def test_a_live_version_is_a_different_song(harness: PlayerHarness) -> None:
    harness.catalog.refs = (ref(title="Yoru ni Kakeru"),)
    await harness.send(play())
    harness.catalog.refs = (ref(title="Tabun"),)
    await harness.send(play())

    harness.catalog.refs = (ref(title="Tabun (Live at Budokan)"),)
    result = await harness.send(play())

    assert isinstance(result, PlayResult)
    assert result.duplicate is None
    assert result.queued


async def test_a_collection_is_not_checked_for_duplicates(harness: PlayerHarness) -> None:
    repeated = fakes.track_ref(title="same")
    harness.catalog.refs = (repeated,)
    await harness.send(play())

    harness.catalog.refs = (repeated, fakes.track_ref(title="other"))
    harness.catalog.collection_title = "A mix"
    result = await harness.send(play("https://youtube.com/playlist?list=PL1"))

    assert isinstance(result, PlayResult)
    assert result.duplicate is None
    assert len(result.queued) == 2


async def test_promote_moves_the_duplicate_to_next(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(title="on air"),)
    await harness.send(play())
    harness.catalog.refs = (fakes.track_ref(title="second"),)
    await harness.send(play())
    harness.catalog.refs = (fakes.track_ref(title="third"),)
    await harness.send(play())

    third = (await snapshot(harness)).upcoming[-1]
    result = await harness.send(
        cmd.PromoteItem(ctx=ctx(), actor_in_voice=True, item_id=third.item_id)
    )

    assert isinstance(result, ControlResult) and result.accepted
    after = await snapshot(harness)
    assert [entry.title for entry in after.upcoming] == ["third", "second"]
    assert after.now_playing is not None
    assert after.now_playing.title == "on air", "promotion does not interrupt"


async def test_promote_immediately_skips_to_the_song(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(title="on air"),)
    await harness.send(play())
    harness.catalog.refs = (fakes.track_ref(title="second"),)
    await harness.send(play())
    harness.catalog.refs = (fakes.track_ref(title="third"),)
    await harness.send(play())

    third = (await snapshot(harness)).upcoming[-1]
    await harness.send(
        cmd.PromoteItem(ctx=ctx(), actor_in_voice=True, item_id=third.item_id, immediate=True)
    )
    await harness.settle()

    after = await snapshot(harness)
    assert after.now_playing is not None
    assert after.now_playing.title == "third"
    ended = [event for event in harness.unit_of_work.events if event.type == "play.ended"]
    assert ended[-1].payload["end_reason"] == "skipped"


async def test_promoting_a_song_that_left_the_queue_is_refused(
    harness: PlayerHarness,
) -> None:
    harness.catalog.refs = (fakes.track_ref(title="only"),)
    await harness.send(play())

    result = await harness.send(cmd.PromoteItem(ctx=ctx(), actor_in_voice=True, item_id=uuid7()))

    assert isinstance(result, ControlResult)
    assert result.refusal is not None and result.refusal.code == "not_in_queue"


async def test_a_single_song_queue_offers_no_move(harness: PlayerHarness) -> None:
    only = fakes.track_ref(title="only")
    harness.catalog.refs = (only,)
    await harness.send(play())
    await harness.send(cmd.Pause(ctx=ctx(), actor_in_voice=True))

    result = await harness.send(play())

    assert isinstance(result, PlayResult)
    assert result.duplicate is not None
    assert result.duplicate.now_playing is True
    assert result.duplicate.can_move is False
