"""Guild player state machine (06_states §9.1).

One class per state; each declares which commands it accepts and which transitions it
allows. An unaccepted command gets a friendly answer, never an exception
(CLAUDE.md §4) — `IllegalTransition` is only raised for an impossible *transition*,
which is a bug, not user input.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum

from klara.platform.errors import IllegalTransition


class CommandKind(StrEnum):
    PLAY = "play"
    JOIN = "join"
    LEAVE = "leave"
    SKIP = "skip"
    PAUSE = "pause"
    RESUME = "resume"
    STOP = "stop"
    QUEUE_EDIT = "queue_edit"
    SET_REPEAT = "set_repeat"
    REACT = "react"


class Transition(StrEnum):
    CONNECT_REQUESTED = "connect_requested"
    CONNECTED = "connected"
    CONNECT_FAILED = "connect_failed"
    BUFFER = "buffer"
    AUDIO_STARTED = "audio_started"
    PAUSED = "paused"
    RESUMED = "resumed"
    TRACK_ENDED = "track_ended"
    QUEUE_DRAINED = "queue_drained"
    VOICE_DROPPED = "voice_dropped"
    RECONNECTED = "reconnected"
    LEAVE_REQUESTED = "leave_requested"
    DISCONNECTED = "disconnected"


class StateName(StrEnum):
    IDLE = "idle"
    CONNECTING = "connecting"
    READY = "ready"
    BUFFERING = "buffering"
    PLAYING = "playing"
    PAUSED = "paused"
    RECONNECTING = "reconnecting"
    DISCONNECTING = "disconnecting"


_QUEUE_COMMANDS = frozenset({CommandKind.QUEUE_EDIT, CommandKind.SET_REPEAT})


class PlayerState:
    name: StateName
    accepts: frozenset[CommandKind] = frozenset()
    transitions: Mapping[Transition, StateName] = {}

    def allows(self, command: CommandKind) -> bool:
        return command in self.accepts

    def after(self, transition: Transition) -> StateName:
        target = self.transitions.get(transition)
        if target is None:
            raise IllegalTransition(str(self.name), str(transition))
        return target

    @property
    def has_voice(self) -> bool:
        return self.name not in (StateName.IDLE, StateName.CONNECTING)

    @property
    def is_audible(self) -> bool:
        return self.name is StateName.PLAYING

    def __repr__(self) -> str:
        return f"<{type(self).__name__}>"


class Idle(PlayerState):
    name = StateName.IDLE
    accepts = frozenset({CommandKind.PLAY, CommandKind.JOIN}) | _QUEUE_COMMANDS
    transitions = {Transition.CONNECT_REQUESTED: StateName.CONNECTING}


class Connecting(PlayerState):
    name = StateName.CONNECTING
    accepts = frozenset()
    transitions = {
        Transition.CONNECTED: StateName.READY,
        Transition.CONNECT_FAILED: StateName.IDLE,
    }


class Ready(PlayerState):
    name = StateName.READY
    accepts = (
        frozenset(
            {
                CommandKind.PLAY,
                CommandKind.JOIN,
                CommandKind.LEAVE,
                CommandKind.STOP,
                CommandKind.REACT,
            }
        )
        | _QUEUE_COMMANDS
    )
    transitions = {
        Transition.BUFFER: StateName.BUFFERING,
        Transition.LEAVE_REQUESTED: StateName.DISCONNECTING,
        Transition.VOICE_DROPPED: StateName.RECONNECTING,
        Transition.DISCONNECTED: StateName.IDLE,
    }


class Buffering(PlayerState):
    name = StateName.BUFFERING
    accepts = (
        frozenset(
            {
                CommandKind.SKIP,
                CommandKind.STOP,
                CommandKind.PLAY,
                CommandKind.LEAVE,
                CommandKind.REACT,
            }
        )
        | _QUEUE_COMMANDS
    )
    transitions = {
        Transition.AUDIO_STARTED: StateName.PLAYING,
        Transition.BUFFER: StateName.BUFFERING,
        Transition.QUEUE_DRAINED: StateName.READY,
        Transition.LEAVE_REQUESTED: StateName.DISCONNECTING,
        Transition.VOICE_DROPPED: StateName.RECONNECTING,
        Transition.DISCONNECTED: StateName.IDLE,
    }


class Playing(PlayerState):
    name = StateName.PLAYING
    accepts = frozenset(CommandKind)
    transitions = {
        Transition.PAUSED: StateName.PAUSED,
        Transition.TRACK_ENDED: StateName.BUFFERING,
        Transition.QUEUE_DRAINED: StateName.READY,
        Transition.BUFFER: StateName.BUFFERING,
        Transition.VOICE_DROPPED: StateName.RECONNECTING,
        Transition.LEAVE_REQUESTED: StateName.DISCONNECTING,
        Transition.DISCONNECTED: StateName.IDLE,
    }


class Paused(PlayerState):
    name = StateName.PAUSED
    accepts = (
        frozenset(
            {
                CommandKind.RESUME,
                CommandKind.SKIP,
                CommandKind.STOP,
                CommandKind.LEAVE,
                CommandKind.PLAY,
                CommandKind.REACT,
            }
        )
        | _QUEUE_COMMANDS
    )
    transitions = {
        Transition.RESUMED: StateName.PLAYING,
        Transition.TRACK_ENDED: StateName.BUFFERING,
        Transition.QUEUE_DRAINED: StateName.READY,
        Transition.BUFFER: StateName.BUFFERING,
        Transition.VOICE_DROPPED: StateName.RECONNECTING,
        Transition.LEAVE_REQUESTED: StateName.DISCONNECTING,
        Transition.DISCONNECTED: StateName.IDLE,
    }


class Reconnecting(PlayerState):
    name = StateName.RECONNECTING
    accepts = frozenset()
    transitions = {
        Transition.RECONNECTED: StateName.PLAYING,
        Transition.CONNECTED: StateName.READY,
        Transition.LEAVE_REQUESTED: StateName.DISCONNECTING,
        Transition.DISCONNECTED: StateName.IDLE,
    }


class Disconnecting(PlayerState):
    name = StateName.DISCONNECTING
    accepts = frozenset()
    transitions = {Transition.DISCONNECTED: StateName.IDLE}


_STATES: Mapping[StateName, PlayerState] = {
    state.name: state
    for state in (
        Idle(),
        Connecting(),
        Ready(),
        Buffering(),
        Playing(),
        Paused(),
        Reconnecting(),
        Disconnecting(),
    )
}


def state_for(name: StateName) -> PlayerState:
    return _STATES[name]


def all_states() -> tuple[PlayerState, ...]:
    return tuple(_STATES.values())
