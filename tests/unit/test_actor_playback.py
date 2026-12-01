"""The guild actor end to end against fakes: no Discord, no Postgres (16.4)."""

from __future__ import annotations

from klara.modules.playback.application.actor import commands as cmd
from klara.modules.playback.application.results import ControlResult, PlaybackSnapshot, PlayResult
from klara.modules.playback.domain.player_state import StateName
from klara.platform.context import Ctx
from klara.platform.errors import PersistenceUnavailable, ProviderUnavailable
from tests import fakes
from tests.conftest import GUILD_ID, TEXT_CHANNEL_ID, VOICE_CHANNEL_ID, PlayerHarness


def ctx(user_id: int = 1) -> Ctx:
    return Ctx(guild_id=GUILD_ID, user_id=user_id)


def play_command(harness: PlayerHarness, *, user_id: int = 1, mode: str = "append") -> cmd.Play:
    return cmd.Play(
        ctx=ctx(user_id),
        actor_in_voice=True,
        query="a song",
        channel_id=VOICE_CHANNEL_ID,
        text_channel_id=TEXT_CHANNEL_ID,
        mode=mode,  # type: ignore[arg-type]
    )


async def test_play_connects_resolves_and_starts_audio(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(title="Tabun"),)

    result = await harness.send(play_command(harness))

    assert isinstance(result, PlayResult)
    assert result.accepted and result.started
    assert harness.engine.connected == {GUILD_ID: VOICE_CHANNEL_ID}
    assert harness.engine.playing
    assert harness.player.state_name is StateName.PLAYING
    assert harness.sessions.opened and harness.sessions.stale_closed == 1
    assert harness.event_types() == [
        "session.started",
        "song.requested",
        "queue.changed",
        "play.started",
    ]
    assert harness.announcer.announced[0]["title"] == "Tabun"
    assert harness.queues.stored[GUILD_ID]
    assert harness.now_playing.rows[GUILD_ID]["state"] == "playing"


async def test_play_without_a_voice_channel_is_refused(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(),)
    command = cmd.Play(ctx=ctx(), actor_in_voice=False, query="x", channel_id=None)

    result = await harness.send(command)

    assert isinstance(result, PlayResult)
    assert result.refusal is not None and result.refusal.code == "join_voice"
    assert harness.catalog.resolve_calls == 0


async def test_a_dead_source_is_reported_and_skipped(harness: PlayerHarness) -> None:
    good = fakes.track_ref(title="good")
    harness.catalog.refs = (good,)
    harness.catalog.stream_error = ProviderUnavailable("ytdlp", "403")

    result = await harness.send(play_command(harness))

    assert isinstance(result, PlayResult)
    assert not result.started
    assert harness.catalog.failures and harness.catalog.failures[0][0] == good.track_id
    assert harness.player.state_name is StateName.READY
    assert "skipped_unavailable" in [
        event.payload["op"]
        for event in harness.unit_of_work.events
        if event.type == "queue.changed"
    ]


async def test_an_unavailable_source_at_resolve_time_is_a_friendly_refusal(
    harness: PlayerHarness,
) -> None:
    harness.catalog.resolve_error = ProviderUnavailable("ytdlp", "circuit open")

    result = await harness.send(play_command(harness))

    assert isinstance(result, PlayResult)
    assert result.refusal is not None and result.refusal.code == "source_unavailable"


async def test_a_finished_song_advances_the_queue_and_publishes_play_ended(
    harness: PlayerHarness,
) -> None:
    first, second = fakes.track_ref(title="first"), fakes.track_ref(title="second")
    harness.catalog.refs = (first,)
    await harness.send(play_command(harness))
    harness.catalog.refs = (second,)
    await harness.send(play_command(harness))

    harness.engine.finish_track(GUILD_ID)
    await harness.settle()

    assert harness.player.state_name is StateName.PLAYING
    assert len(harness.engine.plays) == 2
    ended = [event for event in harness.unit_of_work.events if event.type == "play.ended"]
    assert ended and ended[0].payload["end_reason"] == "finished"
    snapshot = await harness.send(cmd.Snapshot(ctx=ctx()))
    assert isinstance(snapshot, PlaybackSnapshot)
    assert snapshot.now_playing is not None
    assert snapshot.now_playing.title == "second"
    assert snapshot.upcoming == ()


async def test_repeat_one_plays_the_same_song_again(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(title="loop"),)
    await harness.send(play_command(harness))
    await harness.send(cmd.SetRepeat(ctx=ctx(), actor_in_voice=True, mode="one"))

    harness.engine.finish_track(GUILD_ID)
    await harness.settle()

    snapshot = await harness.send(cmd.Snapshot(ctx=ctx()))
    assert isinstance(snapshot, PlaybackSnapshot)
    assert snapshot.now_playing is not None
    assert snapshot.now_playing.title == "loop"
    assert snapshot.repeat_mode == "one"


async def test_stop_clears_the_queue_and_leaves_the_player_ready(
    harness: PlayerHarness,
) -> None:
    harness.catalog.refs = (fakes.track_ref(),)
    await harness.send(play_command(harness))

    result = await harness.send(cmd.Stop(ctx=ctx(), actor_in_voice=True))
    await harness.settle()

    assert isinstance(result, ControlResult) and result.accepted
    assert harness.player.state_name is StateName.READY
    snapshot = await harness.send(cmd.Snapshot(ctx=ctx()))
    assert isinstance(snapshot, PlaybackSnapshot)
    assert snapshot.size == 0
    ended = [event for event in harness.unit_of_work.events if event.type == "play.ended"]
    assert ended[-1].payload["end_reason"] == "stopped"


async def test_leave_closes_the_session(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(),)
    await harness.send(play_command(harness))

    await harness.send(cmd.Leave(ctx=ctx(), actor_in_voice=True))
    await harness.settle()

    assert harness.player.state_name is StateName.IDLE
    assert harness.engine.connected == {}
    assert harness.sessions.closed
    assert "session.ended" in harness.event_types()


async def test_remove_counts_positions_after_the_song_on_air(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(title="playing"),)
    await harness.send(play_command(harness))
    harness.catalog.refs = (fakes.track_ref(title="second"),)
    await harness.send(play_command(harness))
    harness.catalog.refs = (fakes.track_ref(title="third"),)
    await harness.send(play_command(harness))

    result = await harness.send(cmd.RemoveAt(ctx=ctx(), actor_in_voice=True, position=0))

    assert isinstance(result, ControlResult)
    assert result.title == "second"
    snapshot = await harness.send(cmd.Snapshot(ctx=ctx()))
    assert isinstance(snapshot, PlaybackSnapshot)
    assert [item.title for item in snapshot.upcoming] == ["third"]


async def test_removing_a_position_that_does_not_exist_is_refused(
    harness: PlayerHarness,
) -> None:
    harness.catalog.refs = (fakes.track_ref(),)
    await harness.send(play_command(harness))

    result = await harness.send(cmd.RemoveAt(ctx=ctx(), actor_in_voice=True, position=4))

    assert isinstance(result, ControlResult)
    assert result.refusal is not None and result.refusal.code == "not_in_queue"


async def test_a_user_outside_the_voice_channel_may_not_control_playback(
    harness: PlayerHarness,
) -> None:
    harness.catalog.refs = (fakes.track_ref(),)
    await harness.send(play_command(harness))

    result = await harness.send(cmd.Skip(ctx=ctx(user_id=99), actor_in_voice=False))

    assert isinstance(result, ControlResult)
    assert result.refusal is not None and result.refusal.code == "no_permission"
    assert harness.engine.playing


async def test_listeners_appear_in_play_ended(harness: PlayerHarness) -> None:
    harness.engine.members[GUILD_ID] = frozenset({5})
    harness.catalog.refs = (fakes.track_ref(),)
    await harness.send(play_command(harness))

    harness.player.submit(
        cmd.VoiceUpdate(
            ctx=ctx(), user_id=6, present=True, deafened=False, channel_id=VOICE_CHANNEL_ID
        )
    )
    await harness.settle()
    harness.advance(30)  # listeners below one second of exposure are ignored
    harness.engine.finish_track(GUILD_ID)
    await harness.settle()

    ended = [event for event in harness.unit_of_work.events if event.type == "play.ended"][0]
    assert {listener["user_id"] for listener in ended.payload["listeners"]} >= {5, 6}


async def test_music_continues_and_new_requests_degrade_when_postgres_dies(
    harness: PlayerHarness,
) -> None:
    harness.catalog.refs = (fakes.track_ref(title="keeps playing"),)
    await harness.send(play_command(harness))
    assert harness.engine.playing

    # Postgres goes away: catalog cannot store a new track, the queue cannot be written.
    harness.unit_of_work.fail = True
    harness.catalog.resolve_error = PersistenceUnavailable("database is down")

    refused = await harness.send(play_command(harness))

    assert isinstance(refused, PlayResult)
    assert refused.refusal is not None
    assert refused.refusal.code == "temporarily_unavailable"
    assert harness.engine.playing, "the current song must keep playing"

    # The song that was already on air still ends cleanly, with its event buffered.
    harness.catalog.resolve_error = None
    harness.engine.finish_track(GUILD_ID)
    await harness.settle()
    await harness.wait_until(harness.outbox.pending)


async def test_reacting_to_a_past_play_is_refused(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(),)
    await harness.send(play_command(harness))
    snapshot = await harness.send(cmd.Snapshot(ctx=ctx()))
    assert isinstance(snapshot, PlaybackSnapshot)
    assert snapshot.now_playing is not None

    liked = await harness.send(
        cmd.React(ctx=ctx(), actor_in_voice=True, play_id=snapshot.now_playing.play_id, value=1)
    )
    assert isinstance(liked, ControlResult) and liked.accepted
    assert "reaction.changed" in harness.event_types()

    harness.engine.finish_track(GUILD_ID)
    await harness.settle()
    stale = await harness.send(
        cmd.React(ctx=ctx(), actor_in_voice=True, play_id=snapshot.now_playing.play_id, value=-1)
    )
    assert isinstance(stale, ControlResult)
    assert stale.refusal is not None and stale.refusal.code == "not_current_play"
