"""playback facade (03_modules §6.4).

Every method enqueues a command to the guild's actor and awaits its answer, so the
facade itself holds no playback state.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Literal, cast
from uuid import UUID

from klara.modules.playback.application.actor import commands as cmd
from klara.modules.playback.application.actor.supervisor import PlayerSupervisor
from klara.modules.playback.application.ports import (
    AudioEngine,
    PlaybackAnnouncer,
    SourceHint,
    StreamSpec,
    TrackRef,
)
from klara.modules.playback.application.results import (
    ControlResult,
    DuplicateView,
    NowPlayingView,
    PlaybackSnapshot,
    PlayResult,
    QueuedItemView,
    Refusal,
)
from klara.modules.playback.domain.queue import QueueSource
from klara.platform.context import Ctx
from klara.platform.observability.metrics import Metrics, timed

Mode = Literal["append", "next", "replace"]

# Everything an adapter needs lives on the facade's surface, so adapters import `api`
# and `events` only (CLAUDE.md §2.1): the DTOs it renders and the driven ports it
# implements (AudioEngine, PlaybackAnnouncer).
__all__ = [
    "AudioEngine",
    "ControlResult",
    "DuplicateView",
    "Mode",
    "NowPlayingView",
    "PlaybackAnnouncer",
    "PlaybackFacade",
    "PlaybackSnapshot",
    "PlayResult",
    "QueueSource",
    "QueuedItemView",
    "Refusal",
    "SourceHint",
    "StreamSpec",
    "TrackRef",
]


class PlaybackFacade:
    def __init__(self, *, supervisor: PlayerSupervisor, metrics: Metrics) -> None:
        self._supervisor = supervisor
        self._metrics = metrics

    async def play(
        self,
        ctx: Ctx,
        query_or_url: str,
        *,
        channel_id: int | None,
        actor_in_voice: bool,
        text_channel_id: int | None = None,
        mode: Mode = "append",
    ) -> PlayResult:
        with timed(self._metrics, "playback", "play"):
            return cast(
                PlayResult,
                await self._send(
                    ctx,
                    cmd.Play(
                        ctx=ctx,
                        actor_in_voice=actor_in_voice,
                        query=query_or_url,
                        channel_id=channel_id,
                        text_channel_id=text_channel_id,
                        mode=mode,
                    ),
                ),
            )

    async def enqueue_tracks(
        self,
        ctx: Ctx,
        refs: Sequence[TrackRef],
        *,
        source: QueueSource = QueueSource.REQUEST,
        channel_id: int | None,
        actor_in_voice: bool,
        text_channel_id: int | None = None,
        mode: Mode = "append",
    ) -> PlayResult:
        with timed(self._metrics, "playback", "enqueue_tracks"):
            return cast(
                PlayResult,
                await self._send(
                    ctx,
                    cmd.EnqueueRefs(
                        ctx=ctx,
                        actor_in_voice=actor_in_voice,
                        refs=refs,
                        source=source,
                        channel_id=channel_id,
                        text_channel_id=text_channel_id,
                        mode=mode,
                    ),
                ),
            )

    async def join(
        self, ctx: Ctx, *, channel_id: int | None, actor_in_voice: bool
    ) -> ControlResult:
        with timed(self._metrics, "playback", "join"):
            return await self._control(
                ctx, cmd.Join(ctx=ctx, actor_in_voice=actor_in_voice, channel_id=channel_id)
            )

    async def leave(self, ctx: Ctx, *, actor_in_voice: bool) -> ControlResult:
        with timed(self._metrics, "playback", "leave"):
            return await self._control(ctx, cmd.Leave(ctx=ctx, actor_in_voice=actor_in_voice))

    async def skip(self, ctx: Ctx, *, actor_in_voice: bool) -> ControlResult:
        with timed(self._metrics, "playback", "skip"):
            return await self._control(ctx, cmd.Skip(ctx=ctx, actor_in_voice=actor_in_voice))

    async def pause(self, ctx: Ctx, *, actor_in_voice: bool) -> ControlResult:
        with timed(self._metrics, "playback", "pause"):
            return await self._control(ctx, cmd.Pause(ctx=ctx, actor_in_voice=actor_in_voice))

    async def resume(self, ctx: Ctx, *, actor_in_voice: bool) -> ControlResult:
        with timed(self._metrics, "playback", "resume"):
            return await self._control(ctx, cmd.Resume(ctx=ctx, actor_in_voice=actor_in_voice))

    async def stop(self, ctx: Ctx, *, actor_in_voice: bool) -> ControlResult:
        with timed(self._metrics, "playback", "stop"):
            return await self._control(ctx, cmd.Stop(ctx=ctx, actor_in_voice=actor_in_voice))

    async def remove(self, ctx: Ctx, *, position: int, actor_in_voice: bool) -> ControlResult:
        with timed(self._metrics, "playback", "remove"):
            return await self._control(
                ctx, cmd.RemoveAt(ctx=ctx, actor_in_voice=actor_in_voice, position=position)
            )

    async def move(
        self, ctx: Ctx, *, item_id: UUID, new_position: int, actor_in_voice: bool
    ) -> ControlResult:
        with timed(self._metrics, "playback", "move"):
            return await self._control(
                ctx,
                cmd.MoveItem(
                    ctx=ctx,
                    actor_in_voice=actor_in_voice,
                    item_id=item_id,
                    new_position=new_position,
                ),
            )

    async def promote(
        self, ctx: Ctx, *, item_id: UUID, immediate: bool, actor_in_voice: bool
    ) -> ControlResult:
        """Move a queued song to the front; `immediate` starts it straight away."""
        with timed(self._metrics, "playback", "promote"):
            return await self._control(
                ctx,
                cmd.PromoteItem(
                    ctx=ctx,
                    actor_in_voice=actor_in_voice,
                    item_id=item_id,
                    immediate=immediate,
                ),
            )

    async def set_repeat(self, ctx: Ctx, *, mode: str, actor_in_voice: bool) -> ControlResult:
        with timed(self._metrics, "playback", "set_repeat"):
            return await self._control(
                ctx, cmd.SetRepeat(ctx=ctx, actor_in_voice=actor_in_voice, mode=mode)
            )

    async def react(
        self, ctx: Ctx, *, play_id: UUID, value: int, actor_in_voice: bool
    ) -> ControlResult:
        with timed(self._metrics, "playback", "react"):
            return await self._control(
                ctx, cmd.React(ctx=ctx, actor_in_voice=actor_in_voice, play_id=play_id, value=value)
            )

    async def snapshot(self, guild_id: int) -> PlaybackSnapshot:
        with timed(self._metrics, "playback", "snapshot"):
            player = self._supervisor.existing(guild_id)
            if player is None:
                return PlaybackSnapshot(
                    state="idle", repeat_mode="off", now_playing=None, upcoming=(), size=0
                )
            return cast(
                PlaybackSnapshot,
                await player.submit(cmd.Snapshot(ctx=Ctx(guild_id=guild_id))),
            )

    def notify_voice_update(
        self,
        guild_id: int,
        *,
        user_id: int,
        present: bool,
        deafened: bool,
        channel_id: int | None,
        bot_disconnected: bool = False,
    ) -> None:
        """Observer input from the gateway; fire-and-forget, never awaited (§7.5)."""
        player = self._supervisor.existing(guild_id)
        if player is None:
            return
        player.submit(
            cmd.VoiceUpdate(
                ctx=Ctx(guild_id=guild_id, user_id=user_id),
                user_id=user_id,
                present=present,
                deafened=deafened,
                channel_id=channel_id,
                bot_disconnected=bot_disconnected,
            )
        )

    async def _control(self, ctx: Ctx, command: cmd.PlayerCommand) -> ControlResult:
        result = await self._send(ctx, command)
        if isinstance(result, ControlResult):
            return result
        return ControlResult(refusal=Refusal("unsupported"))

    async def _send(self, ctx: Ctx, command: cmd.PlayerCommand) -> object:
        if ctx.guild_id is None:
            raise ValueError("playback commands need a guild")
        player = self._supervisor.get(ctx.guild_id)
        return await player.submit(command)
