"""In-memory doubles for every port, so rules are testable without Discord or Postgres
(16.4). The same suite runs against the real adapters in `tests/contract`.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from types import TracebackType
from typing import Any
from uuid import UUID

from klara.modules.playback.application.ports import (
    ResolvedRefs,
    SettingsView,
    SourceHint,
    StoredQueueRow,
    StreamSpec,
    TrackRef,
)
from klara.modules.playback.domain.queue import QueueItem
from klara.modules.playback.domain.session import VoiceSession
from klara.platform.context import Ctx
from klara.platform.errors import PersistenceUnavailable
from klara.platform.events.envelope import EventEnvelope


class FakeUnitOfWork:
    """Records events; `connection` is unavailable because there is no database."""

    def __init__(self, *, fail: bool = False) -> None:
        self.recorded: list[EventEnvelope] = []
        self.committed = False
        self._fail = fail

    @property
    def connection(self) -> Any:
        return _FakeConnection()

    def record(self, *events: EventEnvelope) -> None:
        self.recorded.extend(events)

    async def __aenter__(self) -> FakeUnitOfWork:
        if self._fail:
            raise PersistenceUnavailable("fake database is down")
        return self

    async def __aexit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> None:
        self.committed = exc_type is None


class _FakeConnection:
    async def execute(self, *args: Any, **kwargs: Any) -> None:
        return None


class FakeUnitOfWorkFactory:
    def __init__(self, *, fail: bool = False) -> None:
        self.fail = fail
        self.sessions: list[FakeUnitOfWork] = []

    def __call__(self) -> FakeUnitOfWork:
        uow = FakeUnitOfWork(fail=self.fail)
        self.sessions.append(uow)
        return uow

    @property
    def events(self) -> list[EventEnvelope]:
        return [event for uow in self.sessions for event in uow.recorded]

    def types(self) -> list[str]:
        return [event.type for event in self.events]


class FakeQueueRepository:
    def __init__(self) -> None:
        self.stored: dict[int, list[QueueItem]] = {}

    async def load(self, conn: Any, guild_id: int) -> list[StoredQueueRow]:
        return [
            StoredQueueRow(
                item_id=item.item_id,
                track_id=item.track_id,
                origin_track_id=item.origin_track_id,
                added_by=item.added_by,
                source=item.source,
                playlist_id=item.playlist_id,
                position=item.position,
            )
            for item in self.stored.get(guild_id, [])
        ]

    async def replace(self, conn: Any, guild_id: int, items: Sequence[QueueItem]) -> None:
        self.stored[guild_id] = list(items)


class FakeNowPlayingRepository:
    def __init__(self) -> None:
        self.rows: dict[int, dict[str, Any]] = {}

    async def upsert(self, conn: Any, **kwargs: Any) -> None:
        self.rows[kwargs["guild_id"]] = kwargs

    async def clear(self, conn: Any, guild_id: int) -> None:
        self.rows.pop(guild_id, None)


class FakeVoiceSessionRepository:
    def __init__(self) -> None:
        self.opened: list[VoiceSession] = []
        self.closed: list[UUID] = []
        self.stale_closed = 0

    async def open(self, conn: Any, session: VoiceSession) -> None:
        self.opened.append(session)

    async def close(self, conn: Any, *, session_id: UUID, ended_at: Any, end_reason: str) -> None:
        self.closed.append(session_id)

    async def close_stale(self, conn: Any, *, guild_id: int, ended_at: Any) -> None:
        self.stale_closed += 1


@dataclass
class FakeAudioEngine:
    """Remembers what was asked of the voice transport and lets a test end a track."""

    connected: dict[int, int] = field(default_factory=dict)
    members: dict[int, frozenset[int]] = field(default_factory=dict)
    playing: dict[int, StreamSpec] = field(default_factory=dict)
    paused: set[int] = field(default_factory=set)
    connect_error: Exception | None = None
    play_error: Exception | None = None
    plays: list[StreamSpec] = field(default_factory=list)
    _callbacks: dict[int, Callable[[Exception | None], None]] = field(default_factory=dict)

    async def connect(self, guild_id: int, channel_id: int) -> None:
        if self.connect_error is not None:
            raise self.connect_error
        self.connected[guild_id] = channel_id

    async def disconnect(self, guild_id: int) -> None:
        self.connected.pop(guild_id, None)
        self.playing.pop(guild_id, None)
        self.paused.discard(guild_id)

    async def play(
        self, guild_id: int, stream: StreamSpec, on_end: Callable[[Exception | None], None]
    ) -> None:
        if self.play_error is not None:
            raise self.play_error
        self.playing[guild_id] = stream
        self.plays.append(stream)
        self._callbacks[guild_id] = on_end

    async def stop(self, guild_id: int) -> None:
        if guild_id in self.playing:
            self.playing.pop(guild_id, None)
            self.paused.discard(guild_id)
            callback = self._callbacks.pop(guild_id, None)
            if callback is not None:
                callback(None)

    def pause(self, guild_id: int) -> bool:
        if guild_id in self.playing and guild_id not in self.paused:
            self.paused.add(guild_id)
            return True
        return False

    def resume(self, guild_id: int) -> bool:
        if guild_id in self.paused:
            self.paused.discard(guild_id)
            return True
        return False

    def is_connected(self, guild_id: int) -> bool:
        return guild_id in self.connected

    def channel_id(self, guild_id: int) -> int | None:
        return self.connected.get(guild_id)

    def listeners(self, guild_id: int) -> frozenset[int]:
        return self.members.get(guild_id, frozenset())

    def finish_track(self, guild_id: int, *, error: Exception | None = None) -> None:
        """What FFmpeg's after-callback does when a song ends on its own."""
        self.playing.pop(guild_id, None)
        callback = self._callbacks.pop(guild_id, None)
        if callback is not None:
            callback(error)


@dataclass
class FakeCatalogGateway:
    refs: tuple[TrackRef, ...] = ()
    collection_title: str | None = None
    stream_spec: StreamSpec | None = None
    resolve_error: Exception | None = None
    stream_error: Exception | None = None
    failures: list[tuple[UUID, str, bool]] = field(default_factory=list)
    resolve_calls: int = 0
    stream_calls: int = 0
    unique_per_resolve: bool = False

    async def resolve(self, ctx: Ctx, query_or_url: str) -> ResolvedRefs:
        self.resolve_calls += 1
        if self.resolve_error is not None:
            raise self.resolve_error
        if self.unique_per_resolve:
            # Each call is a different song, so duplicate detection stays out of the way.
            return ResolvedRefs(tracks=(track_ref(title=f"song {self.resolve_calls}"),))
        return ResolvedRefs(tracks=self.refs, collection_title=self.collection_title)

    async def tracks(self, track_ids: Sequence[UUID]) -> list[TrackRef]:
        known = {ref.track_id: ref for ref in self.refs}
        return [known[track_id] for track_id in track_ids if track_id in known]

    async def stream(
        self, track_id: UUID, *, hint: SourceHint | None = None, force_refresh: bool = False
    ) -> StreamSpec:
        self.stream_calls += 1
        if self.stream_error is not None:
            raise self.stream_error
        return self.stream_spec or StreamSpec(url=f"https://stream.test/{track_id}", codec="opus")

    async def report_failure(self, track_id: UUID, *, reason: str, permanent: bool = False) -> None:
        self.failures.append((track_id, reason, permanent))


@dataclass
class FakeSettingsGateway:
    view: SettingsView = field(
        default_factory=lambda: SettingsView(
            repeat_mode="off",
            control_policy="anyone",
            dj_role_id=None,
            vote_skip_pct=50,
            idle_timeout_s=300,
            search_provider="ytdlp",
        )
    )
    error: Exception | None = None

    async def settings(self, guild_id: int) -> SettingsView:
        if self.error is not None:
            raise self.error
        return self.view

    async def set_repeat_mode(self, ctx: Ctx, guild_id: int, mode: str) -> str:
        self.view = SettingsView(
            repeat_mode=mode,
            control_policy=self.view.control_policy,
            dj_role_id=self.view.dj_role_id,
            vote_skip_pct=self.view.vote_skip_pct,
            idle_timeout_s=self.view.idle_timeout_s,
            search_provider=self.view.search_provider,
        )
        return mode


@dataclass
class FakeAnnouncer:
    announced: list[dict[str, Any]] = field(default_factory=list)

    async def now_playing(self, guild_id: int, **kwargs: Any) -> None:
        self.announced.append({"guild_id": guild_id, **kwargs})


class FakeTrackRepository:
    def __init__(self) -> None:
        self.by_key: dict[tuple[str, str], Any] = {}
        self.by_id: dict[UUID, Any] = {}

    async def by_ids(self, conn: Any, track_ids: Sequence[UUID]) -> list[Any]:
        return [self.by_id[track_id] for track_id in track_ids if track_id in self.by_id]

    async def by_external(self, conn: Any, *, provider: str, external_id: str) -> Any | None:
        return self.by_key.get((provider, external_id))

    async def add(self, conn: Any, track: Any) -> Any:
        existing = self.by_key.get((track.provider, track.external_id))
        if existing is not None:
            return existing
        self.by_key[(track.provider, track.external_id)] = track
        self.by_id[track.track_id] = track
        return track

    async def update(self, conn: Any, track: Any) -> None:
        self.by_id[track.track_id] = track
        self.by_key[(track.provider, track.external_id)] = track


class FakeRecordingRepository:
    def __init__(self) -> None:
        self.stored: dict[UUID, Any] = {}

    async def by_ids(self, conn: Any, recording_ids: Sequence[UUID]) -> list[Any]:
        return [
            self.stored[recording_id]
            for recording_id in recording_ids
            if recording_id in self.stored
        ]

    async def by_isrc(self, conn: Any, isrc: str) -> Any | None:
        return next(
            (
                item
                for item in self.stored.values()
                if item.isrc == isrc and item.status != "merged"
            ),
            None,
        )

    async def add(self, conn: Any, recording: Any) -> None:
        self.stored[recording.recording_id] = recording

    async def update(self, conn: Any, recording: Any) -> None:
        self.stored[recording.recording_id] = recording

    async def remove(self, conn: Any, recording_id: UUID) -> None:
        self.stored.pop(recording_id, None)


@dataclass
class FakeSourceGateway:
    """Stands in for the provider registry in catalog's use-case tests."""

    candidates: tuple[Any, ...] = ()
    resolved: Any | None = None
    search_error: Exception | None = None
    searches: list[str] = field(default_factory=list)

    async def search(self, query: str, *, limit: int, provider_id: str | None = None) -> list[Any]:
        self.searches.append(query)
        if self.search_error is not None:
            raise self.search_error
        return list(self.candidates[:limit])

    async def resolve_url(self, url: str) -> Any:
        from klara.providers.base import ResolvedItem

        return self.resolved or ResolvedItem(tracks=self.candidates)

    async def stream(self, ref: Any, *, force_refresh: bool = False) -> Any:
        from klara.providers.base import StreamDescriptor

        return StreamDescriptor(url=f"https://stream.test/{ref.external_id}", codec="opus")

    def is_playable(self, provider_id: str) -> bool:
        return provider_id != "spotify"


def track_ref(
    *, title: str = "A song", artist: str = "An artist", duration_ms: int | None = 180_000
) -> TrackRef:
    from klara.platform.ids import uuid7

    track_id = uuid7()
    return TrackRef(
        track_id=track_id,
        recording_id=uuid7(),
        title=title,
        artist=artist,
        duration_ms=duration_ms,
        hint=SourceHint(provider="ytdlp", external_id=str(track_id), url="https://test/x"),
    )


def at(second: int = 0) -> datetime:
    """A fixed instant plus `second` seconds (so `at(90)` is valid)."""
    return datetime(2026, 11, 29, 20, 0, tzinfo=UTC) + timedelta(seconds=second)
