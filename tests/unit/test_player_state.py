"""Every state transition and every illegal transition (16.4)."""

from __future__ import annotations

import pytest

from klara.modules.playback.domain.player_state import (
    CommandKind,
    StateName,
    Transition,
    all_states,
    state_for,
)
from klara.platform.errors import IllegalTransition

# The table in 06_states §9.1, as data.
EXPECTED_ACCEPTS = {
    StateName.IDLE: {CommandKind.PLAY, CommandKind.JOIN},
    StateName.CONNECTING: set(),
    StateName.READY: {CommandKind.PLAY, CommandKind.JOIN, CommandKind.LEAVE},
    StateName.BUFFERING: {CommandKind.SKIP, CommandKind.STOP},
    StateName.PLAYING: set(CommandKind),
    StateName.PAUSED: {CommandKind.RESUME, CommandKind.SKIP, CommandKind.STOP, CommandKind.LEAVE},
    StateName.RECONNECTING: set(),
    StateName.DISCONNECTING: set(),
}


@pytest.mark.parametrize("state", all_states(), ids=lambda state: str(state.name))
def test_documented_commands_are_accepted(state) -> None:  # type: ignore[no-untyped-def]
    for command in EXPECTED_ACCEPTS[state.name]:
        assert state.allows(command), f"{state.name} must accept {command}"


def test_connecting_and_disconnecting_accept_nothing() -> None:
    for name in (StateName.CONNECTING, StateName.RECONNECTING, StateName.DISCONNECTING):
        state = state_for(name)
        assert not any(state.allows(command) for command in CommandKind)


def test_idle_refuses_playback_control() -> None:
    idle = state_for(StateName.IDLE)
    for command in (CommandKind.SKIP, CommandKind.PAUSE, CommandKind.RESUME, CommandKind.LEAVE):
        assert not idle.allows(command)


def test_paused_refuses_pause_and_ready_refuses_skip() -> None:
    assert not state_for(StateName.PAUSED).allows(CommandKind.PAUSE)
    assert not state_for(StateName.READY).allows(CommandKind.SKIP)


@pytest.mark.parametrize(
    ("origin", "transition", "target"),
    [
        (StateName.IDLE, Transition.CONNECT_REQUESTED, StateName.CONNECTING),
        (StateName.CONNECTING, Transition.CONNECTED, StateName.READY),
        (StateName.CONNECTING, Transition.CONNECT_FAILED, StateName.IDLE),
        (StateName.READY, Transition.BUFFER, StateName.BUFFERING),
        (StateName.READY, Transition.LEAVE_REQUESTED, StateName.DISCONNECTING),
        (StateName.BUFFERING, Transition.AUDIO_STARTED, StateName.PLAYING),
        (StateName.BUFFERING, Transition.QUEUE_DRAINED, StateName.READY),
        (StateName.PLAYING, Transition.PAUSED, StateName.PAUSED),
        (StateName.PLAYING, Transition.TRACK_ENDED, StateName.BUFFERING),
        (StateName.PLAYING, Transition.VOICE_DROPPED, StateName.RECONNECTING),
        (StateName.PAUSED, Transition.RESUMED, StateName.PLAYING),
        (StateName.PAUSED, Transition.TRACK_ENDED, StateName.BUFFERING),
        (StateName.RECONNECTING, Transition.RECONNECTED, StateName.PLAYING),
        (StateName.RECONNECTING, Transition.DISCONNECTED, StateName.IDLE),
        (StateName.DISCONNECTING, Transition.DISCONNECTED, StateName.IDLE),
    ],
)
def test_legal_transitions(origin: StateName, transition: Transition, target: StateName) -> None:
    assert state_for(origin).after(transition) is target


@pytest.mark.parametrize(
    ("origin", "transition"),
    [
        (StateName.IDLE, Transition.AUDIO_STARTED),
        (StateName.IDLE, Transition.DISCONNECTED),
        (StateName.IDLE, Transition.VOICE_DROPPED),
        (StateName.READY, Transition.AUDIO_STARTED),
        (StateName.READY, Transition.RESUMED),
        (StateName.BUFFERING, Transition.PAUSED),
        (StateName.BUFFERING, Transition.TRACK_ENDED),
        (StateName.PLAYING, Transition.CONNECT_REQUESTED),
        (StateName.PLAYING, Transition.RESUMED),
        (StateName.PAUSED, Transition.PAUSED),
        (StateName.DISCONNECTING, Transition.AUDIO_STARTED),
        (StateName.CONNECTING, Transition.AUDIO_STARTED),
    ],
)
def test_illegal_transitions_raise(origin: StateName, transition: Transition) -> None:
    with pytest.raises(IllegalTransition):
        state_for(origin).after(transition)


def test_every_state_is_reachable_from_idle() -> None:
    reachable = {StateName.IDLE}
    frontier = [StateName.IDLE]
    while frontier:
        current = frontier.pop()
        for target in state_for(current).transitions.values():
            if target not in reachable:
                reachable.add(target)
                frontier.append(target)
    assert reachable == {state.name for state in all_states()}


def test_voice_and_audible_flags_match_the_spec() -> None:
    assert not state_for(StateName.IDLE).has_voice
    assert not state_for(StateName.CONNECTING).has_voice
    assert state_for(StateName.READY).has_voice
    assert state_for(StateName.PLAYING).is_audible
    assert not state_for(StateName.PAUSED).is_audible
