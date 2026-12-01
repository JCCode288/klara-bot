"""One actor per guild (04_player §7.5).

A single `asyncio.Queue` of commands, processed one at a time: no locks, no shared mutable
player object, and therefore none of the races P-05 / P-07 / P-12. Everything the actor
touches — queue, current play, state — belongs to this object alone.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from uuid import UUID

import structlog

from klara.modules.playback.application.actor import commands as cmd
from klara.modules.playback.application.begin_play import BeginPlay
from klara.modules.playback.application.close_session import CloseVoiceSession
from klara.modules.playback.application.edit_queue import EditQueue
from klara.modules.playback.application.end_play import EndPlay
from klara.modules.playback.application.enqueue_tracks import EnqueueTracks
from klara.modules.playback.application.open_session import OpenVoiceSession
from klara.modules.playback.application.ports import (
    AudioEngine,
    CatalogGateway,
    GuildSettingsGateway,
    PlaybackAnnouncer,
    SettingsView,
    SourceHint,
    StreamSpec,
    TrackRef,
)
from klara.modules.playback.application.record_reaction import RecordReaction
from klara.modules.playback.application.restore_queue import RestoreQueue
from klara.modules.playback.application.results import (
    ControlResult,
    DuplicateView,
    NowPlayingView,
    PlaybackSnapshot,
    PlayResult,
    QueuedItemView,
    Refusal,
)
from klara.modules.playback.application.update_now_playing import UpdateNowPlaying
from klara.modules.playback.domain.control_policy import AnyoneInChannel, ControlRequest
from klara.modules.playback.domain.errors import ItemNotInQueue
from klara.modules.playback.domain.exposure import ExposureTracker
from klara.modules.playback.domain.fingerprint import title_fingerprint
from klara.modules.playback.domain.play import EndReason, Play
from klara.modules.playback.domain.player_state import StateName, Transition, state_for
from klara.modules.playback.domain.queue import Queue, QueueItem, QueueSource
from klara.modules.playback.domain.queue_policy import QueuePolicy, policy_for
from klara.modules.playback.domain.session import SessionEndReason, VoiceSession
from klara.platform.clock import Clock
from klara.platform.config import PlaybackSettings
from klara.platform.context import Ctx
from klara.platform.errors import (
    DomainError,
    PersistenceUnavailable,
    ProviderError,
    ProviderUnavailable,
)
from klara.platform.observability.metrics import Metrics

log = structlog.get_logger(module="playback")

DEFAULT_SETTINGS = SettingsView(
    repeat_mode="off",
    control_policy="anyone",
    dj_role_id=None,
    vote_skip_pct=50,
    idle_timeout_s=300,
    search_provider="ytdlp",
)


class GuildPlayer:
    def __init__(
        self,
        *,
        guild_id: int,
        engine: AudioEngine,
        catalog: CatalogGateway,
        settings: GuildSettingsGateway,
        clock: Clock,
        config: PlaybackSettings,
        enqueue_tracks: EnqueueTracks,
        edit_queue: EditQueue,
        begin_play: BeginPlay,
        end_play: EndPlay,
        update_now_playing: UpdateNowPlaying,
        open_session: OpenVoiceSession,
        close_session: CloseVoiceSession,
        record_reaction: RecordReaction,
        restore_queue: RestoreQueue,
        announcer: PlaybackAnnouncer,
        metrics: Metrics,
    ) -> None:
        self._guild_id = guild_id
        self._engine = engine
        self._catalog = catalog
        self._settings_gateway = settings
        self._clock = clock
        self._config = config
        self._enqueue_tracks = enqueue_tracks
        self._edit_queue = edit_queue
        self._begin_play = begin_play
        self._end_play = end_play
        self._update_now_playing = update_now_playing
        self._open_session = open_session
        self._close_session = close_session
        self._record_reaction = record_reaction
        self._restore_queue = restore_queue
        self._announcer = announcer
        self._metrics = metrics
        self._home_channel_id: int | None = None

        self._mailbox: asyncio.Queue[cmd.PlayerCommand] = asyncio.Queue()
        self._state = state_for(StateName.IDLE)
        self._queue = Queue(max_items=config.max_queue_items)
        self._hints: dict[UUID, SourceHint] = {}
        self._exposure = ExposureTracker(min_exposure_ms=config.min_exposure_ms)
        self._control_policy = AnyoneInChannel()
        self._settings_view = DEFAULT_SETTINGS
        self._current: Play | None = None
        self._session: VoiceSession | None = None
        self._pending_end: tuple[EndReason, int | None] | None = None
        self._loop_index = 0
        self._last_activity = clock.now()
        self._last_listener_at = clock.now()
        self._prefetched: tuple[UUID, StreamSpec] | None = None
        self._prefetch_task: asyncio.Task[None] | None = None
        self._running = False

    # ---------------------------------------------------------------- mailbox

    @property
    def guild_id(self) -> int:
        return self._guild_id

    @property
    def state_name(self) -> StateName:
        return self._state.name

    @property
    def disposable(self) -> bool:
        return self._state.name is StateName.IDLE and not len(self._queue)

    def submit(self, command: cmd.PlayerCommand) -> asyncio.Future[object]:
        self._mailbox.put_nowait(command)
        return command.reply

    async def run(self) -> None:
        self._running = True
        restored = await self._restore_queue.execute(self._guild_id)
        if restored.items:
            self._queue.replace_all(list(restored.items))
            self._hints.update(restored.hints)
            log.info("queue_restored", guild_id=self._guild_id, items=len(restored.items))
        while self._running:
            command = await self._mailbox.get()
            if isinstance(command, cmd.Shutdown):
                self._running = False
                await self._tear_down(command.ctx, reason=SessionEndReason.CRASH)
                command.settle(ControlResult())
                return
            await self._process(command)

    async def _process(self, command: cmd.PlayerCommand) -> None:
        try:
            with self._metrics.latency(
                "klara_player_command_seconds", {"command": str(command.kind)}
            ):
                command.settle(await self._dispatch(command))
        except PersistenceUnavailable as exc:
            log.warning("command_degraded", guild_id=self._guild_id, error=str(exc))
            command.settle(ControlResult(refusal=Refusal("temporarily_unavailable")))
        except DomainError as exc:
            command.fail(exc)
        except Exception as exc:  # noqa: BLE001 - one bad command must not kill the actor
            log.error(
                "command_failed",
                guild_id=self._guild_id,
                command=type(command).__name__,
                error=str(exc),
            )
            command.fail(exc)

    async def _dispatch(self, command: cmd.PlayerCommand) -> object:
        if not command.internal:
            refusal = self._refuse(command)
            if refusal is not None:
                return (
                    PlayResult(refusal=refusal)
                    if isinstance(command, (cmd.Play, cmd.EnqueueRefs))
                    else ControlResult(refusal=refusal)
                )
            self._last_activity = self._clock.now()

        match command:
            case cmd.Play():
                return await self._handle_play(command)
            case cmd.EnqueueRefs():
                return await self._handle_enqueue(command)
            case cmd.Join():
                return await self._handle_join(command)
            case cmd.Leave():
                return await self._handle_leave(command)
            case cmd.Skip():
                return await self._handle_skip(command)
            case cmd.Pause():
                return await self._handle_pause(command)
            case cmd.Resume():
                return await self._handle_resume(command)
            case cmd.Stop():
                return await self._handle_stop(command)
            case cmd.RemoveAt():
                return await self._handle_remove(command)
            case cmd.MoveItem():
                return await self._handle_move(command)
            case cmd.PromoteItem():
                return await self._handle_promote(command)
            case cmd.SetRepeat():
                return await self._handle_set_repeat(command)
            case cmd.React():
                return await self._handle_react(command)
            case cmd.Snapshot():
                return self._snapshot()
            case cmd.TrackEnded():
                await self._handle_track_ended(command)
                return None
            case cmd.VoiceUpdate():
                await self._handle_voice_update(command)
                return None
            case cmd.IdleTick():
                await self._handle_idle_tick(command)
                return None
            case _:
                return ControlResult(refusal=Refusal("unsupported"))

    def _refuse(self, command: cmd.PlayerCommand) -> Refusal | None:
        if not self._state.allows(command.kind):
            return Refusal("not_now", str(self._state.name))
        if command.needs_presence and self._state.has_voice:
            allowed = self._control_policy.may_control(
                ControlRequest(
                    actor_id=command.ctx.user_id or 0,
                    actor_in_voice_channel=command.actor_in_voice,
                    requester_id=self._current.item.added_by if self._current else None,
                    listener_count=self._exposure.listener_count,
                )
            )
            if not allowed:
                return Refusal("no_permission", self._control_policy.name)
        return None

    # ---------------------------------------------------------------- commands

    async def _handle_play(self, command: cmd.Play) -> PlayResult:
        if command.channel_id is None and not self._engine.is_connected(self._guild_id):
            return PlayResult(refusal=Refusal("join_voice"))
        self._home_channel_id = command.text_channel_id or self._home_channel_id

        # Voice connect runs in parallel with the resolve (07_runtime_patterns §10.1).
        resolve = asyncio.create_task(self._catalog.resolve(command.ctx, command.query))
        try:
            connected = await self._ensure_voice(command.ctx, command.channel_id)
        except BaseException:
            resolve.cancel()
            raise
        if not connected:
            resolve.cancel()
            return PlayResult(refusal=Refusal("cannot_join"))

        try:
            resolved = await resolve
        except ProviderUnavailable as exc:
            return PlayResult(refusal=Refusal("source_unavailable", str(exc)))
        except ProviderError as exc:
            return PlayResult(refusal=Refusal("resolve_failed", str(exc)))
        except PersistenceUnavailable:
            return PlayResult(refusal=Refusal("temporarily_unavailable"))
        except DomainError as exc:
            return PlayResult(refusal=Refusal("nothing_resolved", str(exc)))

        return await self._enqueue_and_maybe_start(
            command.ctx,
            refs=resolved.tracks,
            source=QueueSource.REQUEST,
            mode=command.mode,
            collection_title=resolved.collection_title,
        )

    async def _handle_enqueue(self, command: cmd.EnqueueRefs) -> PlayResult:
        if command.channel_id is None and not self._engine.is_connected(self._guild_id):
            return PlayResult(refusal=Refusal("join_voice"))
        self._home_channel_id = command.text_channel_id or self._home_channel_id
        if not await self._ensure_voice(command.ctx, command.channel_id):
            return PlayResult(refusal=Refusal("cannot_join"))
        return await self._enqueue_and_maybe_start(
            command.ctx, refs=command.refs, source=command.source, mode=command.mode
        )

    async def _handle_join(self, command: cmd.Join) -> ControlResult:
        if command.channel_id is None:
            return ControlResult(refusal=Refusal("join_voice"))
        if not await self._ensure_voice(command.ctx, command.channel_id, move=True):
            return ControlResult(refusal=Refusal("cannot_join"))
        return ControlResult()

    async def _handle_leave(self, command: cmd.Leave) -> ControlResult:
        await self._tear_down(command.ctx, reason=SessionEndReason.LEFT)
        return ControlResult()

    async def _handle_skip(self, command: cmd.Skip) -> ControlResult:
        if self._current is None:
            return ControlResult(refusal=Refusal("nothing_playing"))
        title = self._current.item.title
        # Stopping the engine fires its end callback, which advances the queue.
        self._pending_end = (EndReason.SKIPPED, command.ctx.user_id)
        await self._engine.stop(self._guild_id)
        return ControlResult(title=title)

    async def _handle_pause(self, command: cmd.Pause) -> ControlResult:
        if self._current is None or not self._engine.pause(self._guild_id):
            return ControlResult(refusal=Refusal("nothing_playing"))
        self._current.pause(at=self._clock.now())
        self._transition(Transition.PAUSED)
        await self._update_now_playing.execute(
            guild_id=self._guild_id, play=self._current, state="paused"
        )
        return ControlResult(title=self._current.item.title)

    async def _handle_resume(self, command: cmd.Resume) -> ControlResult:
        if self._current is None or not self._engine.resume(self._guild_id):
            return ControlResult(refusal=Refusal("nothing_playing"))
        self._current.resume(at=self._clock.now())
        self._transition(Transition.RESUMED)
        await self._update_now_playing.execute(
            guild_id=self._guild_id, play=self._current, state="playing"
        )
        return ControlResult(title=self._current.item.title)

    async def _handle_stop(self, command: cmd.Stop) -> ControlResult:
        self._queue.clear()
        self._hints.clear()
        self._prefetched = None
        if self._current is not None:
            self._pending_end = (EndReason.STOPPED, command.ctx.user_id)
            await self._engine.stop(self._guild_id)
        else:
            await self._edit_queue.execute(
                command.ctx, guild_id=self._guild_id, queue=self._queue, op="cleared"
            )
        return ControlResult()

    async def _handle_remove(self, command: cmd.RemoveAt) -> ControlResult:
        # Index 0 is the song on air; `position` counts the upcoming ones.
        index = command.position + (1 if self._current is not None else 0)
        try:
            removed = self._queue.remove_at(index)
        except ItemNotInQueue as exc:
            return ControlResult(refusal=Refusal("not_in_queue", str(exc)))
        self._hints.pop(removed.track_id, None)
        self._drop_prefetch(removed.item_id)
        await self._edit_queue.execute(
            command.ctx,
            guild_id=self._guild_id,
            queue=self._queue,
            op="removed",
            item_ids=(str(removed.item_id),),
        )
        return ControlResult(title=removed.title)

    async def _handle_move(self, command: cmd.MoveItem) -> ControlResult:
        if command.item_id is None:
            return ControlResult(refusal=Refusal("not_in_queue"))
        try:
            moved = self._queue.move(command.item_id, command.new_position)
        except ItemNotInQueue as exc:
            return ControlResult(refusal=Refusal("not_in_queue", str(exc)))
        self._prefetched = None
        await self._edit_queue.execute(
            command.ctx,
            guild_id=self._guild_id,
            queue=self._queue,
            op="moved",
            item_ids=(str(moved.item_id),),
        )
        return ControlResult(title=moved.title)

    async def _handle_set_repeat(self, command: cmd.SetRepeat) -> ControlResult:
        mode = await self._settings_gateway.set_repeat_mode(
            command.ctx, self._guild_id, command.mode
        )
        self._settings_view = SettingsView(
            repeat_mode=mode,
            control_policy=self._settings_view.control_policy,
            dj_role_id=self._settings_view.dj_role_id,
            vote_skip_pct=self._settings_view.vote_skip_pct,
            idle_timeout_s=self._settings_view.idle_timeout_s,
            search_provider=self._settings_view.search_provider,
        )
        return ControlResult(detail=mode)

    async def _handle_react(self, command: cmd.React) -> ControlResult:
        if self._current is None or command.play_id != self._current.play_id:
            return ControlResult(refusal=Refusal("not_current_play"))
        await self._record_reaction.execute(
            command.ctx,
            guild_id=self._guild_id,
            play_id=self._current.play_id,
            recording_id=self._current.item.recording_id,
            value=command.value,
        )
        return ControlResult(title=self._current.item.title)

    async def _handle_track_ended(self, command: cmd.TrackEnded) -> None:
        play = self._current
        if play is None or (command.play_id is not None and command.play_id != play.play_id):
            return  # a stale callback from an already-finished play
        await self._finish_current_play(command.ctx, engine_error=command.error)
        self._transition(Transition.TRACK_ENDED)
        await self._start_next(command.ctx)

    async def _handle_voice_update(self, command: cmd.VoiceUpdate) -> None:
        now = self._clock.now()
        if command.bot_disconnected:
            if not self._state.has_voice:
                return
            if self._engine.is_connected(self._guild_id):
                self._transition(Transition.VOICE_DROPPED)
                self._transition(Transition.RECONNECTED if self._current else Transition.CONNECTED)
                return
            await self._tear_down(command.ctx, reason=SessionEndReason.DISCONNECTED)
            return

        if command.present and not command.deafened:
            self._exposure.listener_joined(command.user_id, at=now)
            self._last_listener_at = now
        else:
            self._exposure.listener_left(command.user_id, at=now)
        self._metrics.set_gauge(
            "klara_listeners", self._exposure.listener_count, {"guild": str(self._guild_id)}
        )

    async def _handle_idle_tick(self, command: cmd.IdleTick) -> None:
        if not self._state.has_voice:
            return
        settings = await self._refresh_settings()
        now = self._clock.now()
        if self._exposure.listener_count == 0:
            if (now - self._last_listener_at).total_seconds() >= settings.idle_timeout_s:
                await self._tear_down(command.ctx, reason=SessionEndReason.EMPTY_CHANNEL)
            return
        idle_for = (now - self._last_activity).total_seconds()
        if self._state.name is StateName.READY and idle_for >= settings.idle_timeout_s:
            await self._tear_down(command.ctx, reason=SessionEndReason.IDLE)

    # ---------------------------------------------------------------- playback

    async def _ensure_voice(self, ctx: Ctx, channel_id: int | None, *, move: bool = False) -> bool:
        connected = self._engine.is_connected(self._guild_id)
        if connected and (not move or self._engine.channel_id(self._guild_id) == channel_id):
            return True
        if channel_id is None:
            return False
        if not connected:
            self._transition(Transition.CONNECT_REQUESTED)
        try:
            await self._engine.connect(self._guild_id, channel_id)
        except Exception as exc:  # noqa: BLE001 - reported to the user, not raised
            log.warning("voice_connect_failed", guild_id=self._guild_id, error=str(exc))
            if not connected:
                self._transition(Transition.CONNECT_FAILED)
            return False
        if not connected:
            self._transition(Transition.CONNECTED)
            await self._refresh_settings()
            self._session = await self._open_session.execute(
                ctx, guild_id=self._guild_id, channel_id=channel_id
            )
            self._seed_listeners()
        return True

    async def _enqueue_and_maybe_start(
        self,
        ctx: Ctx,
        *,
        refs: Sequence[TrackRef],
        source: QueueSource,
        mode: str,
        collection_title: str | None = None,
    ) -> PlayResult:
        if not refs:
            return PlayResult(refusal=Refusal("nothing_resolved"))
        # A collection is exempt: a 30-track playlist must not argue about every track.
        if len(refs) == 1:
            duplicate = self._find_duplicate(refs[0])
            if duplicate is not None:
                return PlayResult(duplicate=duplicate)
        for ref in refs:
            if ref.hint is not None:
                self._hints[ref.track_id] = ref.hint
        added = await self._enqueue_tracks.execute(
            ctx,
            guild_id=self._guild_id,
            queue=self._queue,
            refs=refs,
            source=source,
            mode=mode,  # type: ignore[arg-type]
        )
        started = False
        if self._current is None and self._state.name is StateName.READY:
            started = await self._start_next(ctx)
        return PlayResult(
            started=started,
            queued=tuple(_item_view(item) for item in added),
            collection_title=collection_title,
        )

    def _find_duplicate(self, ref: TrackRef) -> DuplicateView | None:
        """The song already on air, or already queued (ADR 018)."""
        fingerprint = title_fingerprint(ref.artist, ref.title)
        playing = self._current
        if playing is not None and playing.item.duplicate_of(
            track_id=ref.track_id, recording_id=ref.recording_id, fingerprint=fingerprint
        ):
            return DuplicateView(
                item=_item_view(playing.item),
                reason="now_playing",
                now_playing=True,
                can_move=False,
            )
        found = self._queue.find_duplicate(
            track_id=ref.track_id, recording_id=ref.recording_id, fingerprint=fingerprint
        )
        if found is None:
            return None
        return DuplicateView(
            item=_item_view(found.item),
            reason=str(found.reason),
            now_playing=False,
            # Nothing to reorder when that song is all there is.
            can_move=len(self._queue) > 1,
        )

    async def _handle_promote(self, command: cmd.PromoteItem) -> ControlResult:
        if command.item_id is None:
            return ControlResult(refusal=Refusal("not_in_queue"))
        target = 1 if self._current is not None else 0
        try:
            moved = self._queue.move(command.item_id, target)
        except ItemNotInQueue as exc:
            return ControlResult(refusal=Refusal("not_in_queue", str(exc)))
        self._prefetched = None
        await self._edit_queue.execute(
            command.ctx,
            guild_id=self._guild_id,
            queue=self._queue,
            op="moved",
            item_ids=(str(moved.item_id),),
        )
        if command.immediate and self._current is not None:
            # Reuse the skip path so the finished play still reports its end reason.
            self._pending_end = (EndReason.SKIPPED, command.ctx.user_id)
            await self._engine.stop(self._guild_id)
        return ControlResult(title=moved.title)

    async def _start_next(self, ctx: Ctx) -> bool:
        self._transition(Transition.BUFFER)
        while True:
            head = self._queue.head()
            if head is None:
                self._transition(Transition.QUEUE_DRAINED)
                return False
            try:
                stream = self._take_prefetched(head) or await self._stream_for(head)
            except (ProviderError, DomainError) as exc:
                log.warning(
                    "stream_unavailable",
                    guild_id=self._guild_id,
                    track_id=str(head.track_id),
                    error=str(exc),
                )
                await self._skip_unavailable(ctx, head, exc)
                continue
            now = self._clock.now()
            session = await self._session_for(ctx)
            play = Play.start(
                session_id=session.session_id, item=head, at=now, loop_index=self._loop_index
            )
            loop = asyncio.get_running_loop()
            await self._engine.play(
                self._guild_id, stream, self._end_callback(loop, ctx, play.play_id)
            )
            self._current = play
            self._transition(Transition.AUDIO_STARTED)
            self._exposure.restart(at=now)
            self._seed_listeners()
            await self._begin_play.execute(
                ctx, guild_id=self._guild_id, play=play, queue=self._queue
            )
            await self._announce(play)
            self._schedule_prefetch()
            return True

    async def _announce(self, play: Play) -> None:
        try:
            await self._announcer.now_playing(
                self._guild_id,
                channel_id=self._home_channel_id,
                play_id=play.play_id,
                title=play.item.title,
                artist=play.item.artist,
                duration_ms=play.item.duration_ms,
                requested_by=play.item.added_by,
            )
        except Exception as exc:  # noqa: BLE001 - a failed message must not stop audio
            log.warning("announce_failed", guild_id=self._guild_id, error=str(exc))

    async def _finish_current_play(self, ctx: Ctx, *, engine_error: str | None = None) -> None:
        play = self._current
        if play is None:
            return
        now = self._clock.now()
        reason, skipped_by = self._pending_end or (
            (EndReason.ERROR, None) if engine_error else (EndReason.FINISHED, None)
        )
        self._pending_end = None
        played_ms = play.end(at=now, reason=reason, skipped_by=skipped_by)
        listeners = self._exposure.snapshot(at=now)
        self._current = None

        head = self._queue.head()
        if reason is EndReason.STOPPED:
            self._queue.clear()
            self._loop_index = 0
        elif head is not None and head.item_id == play.item.item_id:
            self._queue.pop_head()
            policy = self._policy()
            policy.after_play(self._queue, play.item)
            self._loop_index = (
                policy.loop_index_for(play.item, play.loop_index)
                if reason is EndReason.FINISHED
                else 0
            )

        await self._end_play.execute(
            ctx,
            guild_id=self._guild_id,
            play=play,
            played_ms=played_ms,
            listeners=listeners,
            queue=self._queue,
        )
        if engine_error:
            await self._report_failure(play.item, reason=engine_error)

    async def _skip_unavailable(self, ctx: Ctx, item: QueueItem, error: BaseException) -> None:
        await self._report_failure(
            item, reason=str(error), permanent=bool(getattr(error, "permanent", False))
        )
        self._queue.pop_head()
        self._hints.pop(item.track_id, None)
        await self._edit_queue.execute(
            ctx,
            guild_id=self._guild_id,
            queue=self._queue,
            op="skipped_unavailable",
            item_ids=(str(item.item_id),),
        )

    async def _session_for(self, ctx: Ctx) -> VoiceSession:
        if self._session is None:
            self._session = await self._open_session.execute(
                ctx,
                guild_id=self._guild_id,
                channel_id=self._engine.channel_id(self._guild_id) or 0,
            )
        return self._session

    def _end_callback(
        self, loop: asyncio.AbstractEventLoop, ctx: Ctx, play_id: UUID
    ) -> Callable[[Exception | None], None]:
        """The FFmpeg after-callback runs off the event loop (06_states §9.2)."""

        def on_end(error: Exception | None) -> None:
            loop.call_soon_threadsafe(
                self._enqueue_track_ended, ctx, play_id, str(error) if error else None
            )

        return on_end

    def _enqueue_track_ended(self, ctx: Ctx, play_id: UUID, error: str | None) -> None:
        self._mailbox.put_nowait(cmd.TrackEnded(ctx=ctx, play_id=play_id, error=error))

    async def _stream_for(self, item: QueueItem, *, force_refresh: bool = False) -> StreamSpec:
        return await self._catalog.stream(
            item.track_id, hint=self._hints.get(item.track_id), force_refresh=force_refresh
        )

    def _take_prefetched(self, item: QueueItem) -> StreamSpec | None:
        if self._prefetched is None:
            return None
        item_id, stream = self._prefetched
        self._prefetched = None
        return stream if item_id == item.item_id else None

    def _drop_prefetch(self, item_id: UUID) -> None:
        if self._prefetched is not None and self._prefetched[0] == item_id:
            self._prefetched = None

    def _schedule_prefetch(self) -> None:
        if not self._config.prefetch_enabled:
            return
        upcoming = self._queue.items[1:2]
        if not upcoming:
            return
        if self._prefetch_task is not None and not self._prefetch_task.done():
            self._prefetch_task.cancel()
        self._prefetch_task = asyncio.create_task(self._prefetch(upcoming[0]))

    async def _prefetch(self, item: QueueItem) -> None:
        try:
            self._prefetched = (item.item_id, await self._stream_for(item))
        except Exception as exc:  # noqa: BLE001 - prefetch is best effort
            self._prefetched = None
            log.info("prefetch_failed", guild_id=self._guild_id, error=str(exc))

    async def _report_failure(
        self, item: QueueItem, *, reason: str, permanent: bool = False
    ) -> None:
        try:
            await self._catalog.report_failure(item.track_id, reason=reason, permanent=permanent)
        except PersistenceUnavailable:
            log.warning("failure_report_degraded", guild_id=self._guild_id)

    async def _tear_down(self, ctx: Ctx, *, reason: SessionEndReason) -> None:
        if self._current is not None:
            self._pending_end = (EndReason.STOPPED, ctx.user_id)
            await self._engine.stop(self._guild_id)
            await self._finish_current_play(ctx)
        if self._state.has_voice:
            self._transition(Transition.LEAVE_REQUESTED)
        await self._engine.disconnect(self._guild_id)
        if self._session is not None:
            await self._close_session.execute(ctx, session=self._session, reason=reason)
            self._session = None
        self._prefetched = None
        self._loop_index = 0
        if self._state.name is not StateName.IDLE:
            self._transition(Transition.DISCONNECTED)

    # ---------------------------------------------------------------- helpers

    def _transition(self, transition: Transition) -> None:
        before = self._state.name
        self._state = state_for(self._state.after(transition))
        log.debug(
            "player_state",
            guild_id=self._guild_id,
            before=str(before),
            after=str(self._state.name),
        )

    def _policy(self) -> QueuePolicy:
        return policy_for(self._settings_view.repeat_mode)

    async def _refresh_settings(self) -> SettingsView:
        try:
            self._settings_view = await self._settings_gateway.settings(self._guild_id)
        except PersistenceUnavailable:
            log.warning("settings_degraded", guild_id=self._guild_id)
        return self._settings_view

    def _seed_listeners(self) -> None:
        now = self._clock.now()
        for user_id in self._engine.listeners(self._guild_id):
            self._exposure.listener_joined(user_id, at=now)
        if self._exposure.listener_count:
            self._last_listener_at = now

    def _snapshot(self) -> PlaybackSnapshot:
        items = self._queue.items
        upcoming = items[1:] if self._current is not None else items
        return PlaybackSnapshot(
            state=str(self._state.name),
            repeat_mode=self._settings_view.repeat_mode,
            now_playing=self._now_playing_view(),
            upcoming=tuple(_item_view(item) for item in upcoming),
            size=len(items),
        )

    def _now_playing_view(self) -> NowPlayingView | None:
        play = self._current
        if play is None:
            return None
        return NowPlayingView(
            play_id=play.play_id,
            item_id=play.item.item_id,
            track_id=play.item.track_id,
            recording_id=play.item.recording_id,
            title=play.item.title,
            artist=play.item.artist,
            duration_ms=play.item.duration_ms,
            position_ms=play.played_ms(at=self._clock.now()),
            paused=play.paused_at is not None,
            requested_by=play.item.added_by,
        )


def _item_view(item: QueueItem) -> QueuedItemView:
    return QueuedItemView(
        item_id=item.item_id,
        position=item.position,
        title=item.title,
        artist=item.artist,
        duration_ms=item.duration_ms,
        added_by=item.added_by,
    )
