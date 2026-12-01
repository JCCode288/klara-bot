"""Joining, idle timeouts, dropped connections (06_states §9.1)."""

from __future__ import annotations

from klara.modules.playback.application.actor import commands as cmd
from klara.modules.playback.application.results import ControlResult, PlayResult
from klara.modules.playback.domain.player_state import StateName
from klara.platform.context import Ctx
from tests import fakes
from tests.conftest import GUILD_ID, VOICE_CHANNEL_ID, PlayerHarness


def ctx(user_id: int = 1) -> Ctx:
    return Ctx(guild_id=GUILD_ID, user_id=user_id)


async def test_join_connects_and_opens_a_session(harness: PlayerHarness) -> None:
    result = await harness.send(
        cmd.Join(ctx=ctx(), actor_in_voice=True, channel_id=VOICE_CHANNEL_ID)
    )

    assert isinstance(result, ControlResult) and result.accepted
    assert harness.player.state_name is StateName.READY
    assert harness.sessions.opened
    assert harness.event_types() == ["session.started"]


async def test_join_without_a_channel_is_refused(harness: PlayerHarness) -> None:
    result = await harness.send(cmd.Join(ctx=ctx(), actor_in_voice=True, channel_id=None))

    assert isinstance(result, ControlResult)
    assert result.refusal is not None and result.refusal.code == "join_voice"
    assert harness.player.state_name is StateName.IDLE


async def test_a_failing_connect_leaves_the_player_idle(harness: PlayerHarness) -> None:
    harness.engine.connect_error = RuntimeError("no permission to join")

    result = await harness.send(
        cmd.Join(ctx=ctx(), actor_in_voice=True, channel_id=VOICE_CHANNEL_ID)
    )

    assert isinstance(result, ControlResult)
    assert result.refusal is not None and result.refusal.code == "cannot_join"
    assert harness.player.state_name is StateName.IDLE
    assert not harness.sessions.opened


async def test_play_reports_a_failing_connect_without_queueing(harness: PlayerHarness) -> None:
    harness.engine.connect_error = RuntimeError("no permission to join")
    harness.catalog.refs = (fakes.track_ref(),)

    result = await harness.send(
        cmd.Play(ctx=ctx(), actor_in_voice=True, query="x", channel_id=VOICE_CHANNEL_ID)
    )

    assert isinstance(result, PlayResult)
    assert result.refusal is not None and result.refusal.code == "cannot_join"
    assert harness.queues.stored.get(GUILD_ID) is None


async def test_skip_with_nothing_playing_is_refused(harness: PlayerHarness) -> None:
    await harness.send(cmd.Join(ctx=ctx(), actor_in_voice=True, channel_id=VOICE_CHANNEL_ID))

    result = await harness.send(cmd.Skip(ctx=ctx(), actor_in_voice=True))

    assert isinstance(result, ControlResult)
    assert result.refusal is not None and result.refusal.code == "not_now"


async def test_pause_and_resume_need_a_song(harness: PlayerHarness) -> None:
    await harness.send(cmd.Join(ctx=ctx(), actor_in_voice=True, channel_id=VOICE_CHANNEL_ID))
    paused = await harness.send(cmd.Pause(ctx=ctx(), actor_in_voice=True))
    assert isinstance(paused, ControlResult) and paused.refusal is not None


async def test_an_empty_channel_ends_the_session(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(),)
    await harness.send(
        cmd.Play(ctx=ctx(), actor_in_voice=True, query="x", channel_id=VOICE_CHANNEL_ID)
    )

    harness.advance(400)  # longer than the 300 s idle timeout
    await harness.send(cmd.IdleTick(ctx=ctx()))

    assert harness.player.state_name is StateName.IDLE
    assert harness.sessions.closed
    ended = [event for event in harness.unit_of_work.events if event.type == "session.ended"]
    assert ended[-1].payload["end_reason"] == "empty_channel"


async def test_a_listening_but_idle_player_leaves_after_the_timeout(
    harness: PlayerHarness,
) -> None:
    harness.engine.members[GUILD_ID] = frozenset({5})
    await harness.send(cmd.Join(ctx=ctx(), actor_in_voice=True, channel_id=VOICE_CHANNEL_ID))

    harness.advance(400)
    await harness.send(cmd.IdleTick(ctx=ctx()))

    assert harness.player.state_name is StateName.IDLE
    ended = [event for event in harness.unit_of_work.events if event.type == "session.ended"]
    assert ended[-1].payload["end_reason"] == "idle"


async def test_an_idle_tick_before_the_timeout_changes_nothing(harness: PlayerHarness) -> None:
    harness.engine.members[GUILD_ID] = frozenset({5})
    await harness.send(cmd.Join(ctx=ctx(), actor_in_voice=True, channel_id=VOICE_CHANNEL_ID))

    harness.advance(10)
    await harness.send(cmd.IdleTick(ctx=ctx()))

    assert harness.player.state_name is StateName.READY


async def test_an_idle_tick_while_idle_is_ignored(harness: PlayerHarness) -> None:
    await harness.send(cmd.IdleTick(ctx=ctx()))
    assert harness.player.state_name is StateName.IDLE


async def test_a_dropped_voice_connection_ends_the_session(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(),)
    await harness.send(
        cmd.Play(ctx=ctx(), actor_in_voice=True, query="x", channel_id=VOICE_CHANNEL_ID)
    )

    await harness.engine.disconnect(GUILD_ID)  # Discord dropped us
    harness.player.submit(
        cmd.VoiceUpdate(ctx=ctx(), user_id=0, present=False, bot_disconnected=True)
    )
    await harness.settle()

    assert harness.player.state_name is StateName.IDLE
    ended = [event for event in harness.unit_of_work.events if event.type == "session.ended"]
    assert ended[-1].payload["end_reason"] == "disconnected"


async def test_a_reconnect_keeps_the_session(harness: PlayerHarness) -> None:
    harness.catalog.refs = (fakes.track_ref(),)
    await harness.send(
        cmd.Play(ctx=ctx(), actor_in_voice=True, query="x", channel_id=VOICE_CHANNEL_ID)
    )

    harness.player.submit(
        cmd.VoiceUpdate(ctx=ctx(), user_id=0, present=True, bot_disconnected=True)
    )
    await harness.settle()

    assert harness.player.state_name is StateName.PLAYING
    assert not harness.sessions.closed


async def test_moving_to_another_channel_keeps_one_session(harness: PlayerHarness) -> None:
    await harness.send(cmd.Join(ctx=ctx(), actor_in_voice=True, channel_id=VOICE_CHANNEL_ID))
    await harness.send(cmd.Join(ctx=ctx(), actor_in_voice=True, channel_id=4242))

    assert harness.engine.connected[GUILD_ID] == 4242
    assert len(harness.sessions.opened) == 1
