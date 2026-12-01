"""Regression tests for the legacy race bugs P-05, P-07 and P-12.

04_player §7.5 names these three as the reason the player became an actor: every command
is ordered in one mailbox, so there is no window in which two of them interleave.

The exact numbering comes from the requirements document, which is not in this repository;
the scenarios below are the ones the architecture document lists. Rename them here if the
requirements numbering differs — the scenarios must stay.
"""

from __future__ import annotations

import asyncio

from klara.modules.playback.application.actor import commands as cmd
from klara.modules.playback.application.results import ControlResult, PlaybackSnapshot, PlayResult
from klara.modules.playback.domain.player_state import StateName
from klara.platform.context import Ctx
from tests import fakes
from tests.conftest import GUILD_ID, TEXT_CHANNEL_ID, VOICE_CHANNEL_ID, PlayerHarness


def ctx(user_id: int = 1) -> Ctx:
    return Ctx(guild_id=GUILD_ID, user_id=user_id)


def play(query: str) -> cmd.Play:
    return cmd.Play(
        ctx=ctx(),
        actor_in_voice=True,
        query=query,
        channel_id=VOICE_CHANNEL_ID,
        text_channel_id=TEXT_CHANNEL_ID,
    )


async def test_p05_concurrent_play_commands_never_double_start(
    harness: PlayerHarness,
) -> None:
    """P-05: `/play` fired repeatedly while a song is playing used to start two streams."""
    harness.catalog.unique_per_resolve = True  # five different songs, not five duplicates
    results = await asyncio.gather(
        *(harness.player.submit(play(f"query {index}")) for index in range(5))
    )

    assert all(isinstance(result, PlayResult) and result.accepted for result in results)
    started = [result for result in results if isinstance(result, PlayResult) and result.started]
    assert len(started) == 1, "exactly one command may start the audio"
    assert len(harness.engine.plays) == 1
    assert harness.player.state_name is StateName.PLAYING

    snapshot = await harness.send(cmd.Snapshot(ctx=ctx()))
    assert isinstance(snapshot, PlaybackSnapshot)
    assert snapshot.size == 5, "every request is queued exactly once"
    assert len(harness.unit_of_work.events) == len(
        [event for event in harness.unit_of_work.events if event.type != "duplicate"]
    )
    assert [event.type for event in harness.unit_of_work.events].count("play.started") == 1


async def test_p07_skip_while_paused_advances_instead_of_hanging(
    harness: PlayerHarness,
) -> None:
    """P-07: skipping a paused song left the player paused with no audio."""
    harness.catalog.refs = (fakes.track_ref(title="first"),)
    await harness.send(play("first"))
    harness.catalog.refs = (fakes.track_ref(title="second"),)
    await harness.send(play("second"))

    paused = await harness.send(cmd.Pause(ctx=ctx(), actor_in_voice=True))
    assert isinstance(paused, ControlResult) and paused.accepted
    assert harness.player.state_name is StateName.PAUSED

    skipped = await harness.send(cmd.Skip(ctx=ctx(), actor_in_voice=True))
    await harness.settle()

    assert isinstance(skipped, ControlResult) and skipped.accepted
    assert harness.player.state_name is StateName.PLAYING
    snapshot = await harness.send(cmd.Snapshot(ctx=ctx()))
    assert isinstance(snapshot, PlaybackSnapshot)
    assert snapshot.now_playing is not None
    assert snapshot.now_playing.title == "second"
    assert not snapshot.now_playing.paused
    ended = [event for event in harness.unit_of_work.events if event.type == "play.ended"]
    assert ended[-1].payload["end_reason"] == "skipped"


async def test_p12_commands_during_a_track_change_are_ordered(
    harness: PlayerHarness,
) -> None:
    """P-12: a button press or command landing exactly at a track change desynced state."""
    harness.catalog.refs = (fakes.track_ref(title="first"),)
    await harness.send(play("first"))
    harness.catalog.refs = (fakes.track_ref(title="second"),)
    await harness.send(play("second"))
    harness.catalog.refs = (fakes.track_ref(title="third"),)
    await harness.send(play("third"))

    # The engine's end callback and a user skip arrive in the same event-loop turn.
    harness.engine.finish_track(GUILD_ID)
    skip_reply = harness.player.submit(cmd.Skip(ctx=ctx(), actor_in_voice=True))
    pause_reply = harness.player.submit(cmd.Pause(ctx=ctx(), actor_in_voice=True))
    results = await asyncio.gather(skip_reply, pause_reply)
    await harness.settle()

    assert all(isinstance(result, ControlResult) for result in results)
    snapshot = await harness.send(cmd.Snapshot(ctx=ctx()))
    assert isinstance(snapshot, PlaybackSnapshot)
    # One song on air, no duplicate play, no orphaned queue entry.
    assert snapshot.now_playing is not None
    assert snapshot.size == len(snapshot.upcoming) + 1
    starts = [event for event in harness.unit_of_work.events if event.type == "play.started"]
    ends = [event for event in harness.unit_of_work.events if event.type == "play.ended"]
    assert len(starts) == len(ends) + 1, "every finished play is closed exactly once"
    assert len({event.payload["play_id"] for event in ends}) == len(ends)


async def test_stale_engine_callbacks_are_ignored(harness: PlayerHarness) -> None:
    """A late callback from an already-finished play must not end the next song."""
    harness.catalog.refs = (fakes.track_ref(title="first"),)
    await harness.send(play("first"))
    harness.catalog.refs = (fakes.track_ref(title="second"),)
    await harness.send(play("second"))

    snapshot = await harness.send(cmd.Snapshot(ctx=ctx()))
    assert isinstance(snapshot, PlaybackSnapshot)
    assert snapshot.now_playing is not None
    stale_play_id = snapshot.now_playing.play_id

    harness.engine.finish_track(GUILD_ID)
    await harness.settle()
    harness.player.submit(cmd.TrackEnded(ctx=ctx(), play_id=stale_play_id))
    await harness.settle()

    assert harness.player.state_name is StateName.PLAYING
    ends = [event for event in harness.unit_of_work.events if event.type == "play.ended"]
    assert len(ends) == 1
