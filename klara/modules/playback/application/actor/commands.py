"""Player commands (Command pattern, 04_player §7.5).

Every command is an object in the guild actor's mailbox, so `/play` while playing, a skip
while paused and a button press during a track change are simply ordered — the structural
fix for the race bugs P-05, P-07 and P-12.
"""

from __future__ import annotations

import asyncio
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, ClassVar, Literal
from uuid import UUID

from klara.modules.playback.application.ports import TrackRef
from klara.modules.playback.domain.player_state import CommandKind
from klara.modules.playback.domain.queue import QueueSource
from klara.platform.context import Ctx

Mode = Literal["append", "next", "replace"]


def _future() -> asyncio.Future[Any]:
    return asyncio.get_running_loop().create_future()


@dataclass(slots=True)
class PlayerCommand:
    """Kind, origin and presence requirement are class-level: they describe the command
    type, not one invocation."""

    kind: ClassVar[CommandKind] = CommandKind.PLAY
    internal: ClassVar[bool] = False
    needs_presence: ClassVar[bool] = True

    ctx: Ctx
    actor_in_voice: bool = False
    reply: asyncio.Future[Any] = field(default_factory=_future)

    def settle(self, value: Any) -> None:
        if not self.reply.done():
            self.reply.set_result(value)

    def fail(self, error: BaseException) -> None:
        if not self.reply.done():
            self.reply.set_exception(error)


@dataclass(slots=True)
class Play(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.PLAY

    query: str = ""
    channel_id: int | None = None
    text_channel_id: int | None = None
    mode: Mode = "append"


@dataclass(slots=True)
class EnqueueRefs(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.PLAY

    refs: Sequence[TrackRef] = ()
    source: QueueSource = QueueSource.REQUEST
    channel_id: int | None = None
    text_channel_id: int | None = None
    mode: Mode = "append"


@dataclass(slots=True)
class Join(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.JOIN

    channel_id: int | None = None


@dataclass(slots=True)
class Leave(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.LEAVE


@dataclass(slots=True)
class Skip(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.SKIP


@dataclass(slots=True)
class Pause(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.PAUSE


@dataclass(slots=True)
class Resume(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.RESUME


@dataclass(slots=True)
class Stop(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.STOP


@dataclass(slots=True)
class RemoveAt(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.QUEUE_EDIT

    position: int = 0


@dataclass(slots=True)
class MoveItem(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.QUEUE_EDIT

    item_id: UUID | None = None
    new_position: int = 0


@dataclass(slots=True)
class PromoteItem(PlayerCommand):
    """Move a queued song to the front; `immediate` also skips what is playing."""

    kind: ClassVar[CommandKind] = CommandKind.QUEUE_EDIT

    item_id: UUID | None = None
    immediate: bool = False


@dataclass(slots=True)
class SetRepeat(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.SET_REPEAT

    mode: str = "off"


@dataclass(slots=True)
class React(PlayerCommand):
    kind: ClassVar[CommandKind] = CommandKind.REACT
    needs_presence: ClassVar[bool] = False

    play_id: UUID | None = None
    value: int = 1


@dataclass(slots=True)
class Snapshot(PlayerCommand):
    """Reads go through the mailbox too, so a view can never tear mid-change."""

    kind: ClassVar[CommandKind] = CommandKind.REACT
    internal: ClassVar[bool] = True
    needs_presence: ClassVar[bool] = False


@dataclass(slots=True)
class TrackEnded(PlayerCommand):
    internal: ClassVar[bool] = True
    needs_presence: ClassVar[bool] = False

    play_id: UUID | None = None
    error: str | None = None


@dataclass(slots=True)
class VoiceUpdate(PlayerCommand):
    internal: ClassVar[bool] = True
    needs_presence: ClassVar[bool] = False

    user_id: int = 0
    present: bool = False
    deafened: bool = False
    channel_id: int | None = None
    bot_disconnected: bool = False


@dataclass(slots=True)
class IdleTick(PlayerCommand):
    internal: ClassVar[bool] = True
    needs_presence: ClassVar[bool] = False


@dataclass(slots=True)
class Shutdown(PlayerCommand):
    internal: ClassVar[bool] = True
    needs_presence: ClassVar[bool] = False
