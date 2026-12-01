"""playback ports.

Other modules are reached through gateways defined here and wired at the composition
root; that is the extraction seam (CLAUDE.md §2.7). `AudioEngine` is the Bridge between
player logic and audio transport (04_player §7.5).
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from psycopg import AsyncConnection

from klara.modules.playback.domain.queue import QueueItem, QueueSource
from klara.modules.playback.domain.session import VoiceSession
from klara.platform.context import Ctx


@dataclass(frozen=True, slots=True)
class SourceHint:
    """Where a track comes from.

    The actor keeps these in memory so a song can still be opened while Postgres is
    unreachable; restored queues have none and go through the database path (10.8).
    """

    provider: str
    external_id: str
    url: str


@dataclass(frozen=True, slots=True)
class TrackRef:
    track_id: UUID
    recording_id: UUID
    title: str
    artist: str
    duration_ms: int | None
    origin_track_id: UUID | None = None
    playlist_id: UUID | None = None
    hint: SourceHint | None = None


@dataclass(frozen=True, slots=True)
class ResolvedRefs:
    tracks: tuple[TrackRef, ...]
    collection_title: str | None = None


@dataclass(frozen=True, slots=True)
class StreamSpec:
    url: str
    headers: Mapping[str, str] = field(default_factory=dict)
    codec: str | None = None
    expires_at: datetime | None = None
    is_live: bool = False

    @property
    def is_opus(self) -> bool:
        return (self.codec or "").lower() == "opus"


@dataclass(frozen=True, slots=True)
class SettingsView:
    repeat_mode: str
    control_policy: str
    dj_role_id: int | None
    vote_skip_pct: int
    idle_timeout_s: int
    search_provider: str


@dataclass(frozen=True, slots=True)
class StoredQueueRow:
    """A persisted queue row: IDs only, since titles belong to catalog."""

    item_id: UUID
    track_id: UUID
    origin_track_id: UUID | None
    added_by: int | None
    source: QueueSource
    playlist_id: UUID | None
    position: int


class CatalogGateway(Protocol):
    async def resolve(self, ctx: Ctx, query_or_url: str) -> ResolvedRefs: ...

    async def tracks(self, track_ids: Sequence[UUID]) -> list[TrackRef]: ...

    async def stream(
        self, track_id: UUID, *, hint: SourceHint | None = None, force_refresh: bool = False
    ) -> StreamSpec: ...

    async def report_failure(
        self, track_id: UUID, *, reason: str, permanent: bool = False
    ) -> None: ...


class GuildSettingsGateway(Protocol):
    async def settings(self, guild_id: int) -> SettingsView: ...

    async def set_repeat_mode(self, ctx: Ctx, guild_id: int, mode: str) -> str: ...


class AudioEngine(Protocol):
    """Everything that touches the voice transport. No player rules live here."""

    async def connect(self, guild_id: int, channel_id: int) -> None: ...

    async def disconnect(self, guild_id: int) -> None: ...

    async def play(
        self, guild_id: int, stream: StreamSpec, on_end: Callable[[Exception | None], None]
    ) -> None: ...

    async def stop(self, guild_id: int) -> None: ...

    def pause(self, guild_id: int) -> bool: ...

    def resume(self, guild_id: int) -> bool: ...

    def is_connected(self, guild_id: int) -> bool: ...

    def channel_id(self, guild_id: int) -> int | None: ...

    def listeners(self, guild_id: int) -> frozenset[int]: ...


class PlaybackAnnouncer(Protocol):
    """Output port for "a song started" messages.

    The actor never talks to Discord itself; the adapter decides what a message looks
    like and where it goes (CLAUDE.md §2.8).
    """

    async def now_playing(
        self,
        guild_id: int,
        *,
        channel_id: int | None,
        play_id: UUID,
        title: str,
        artist: str,
        duration_ms: int | None,
        requested_by: int | None,
    ) -> None: ...


class QueueRepository(Protocol):
    async def load(self, conn: AsyncConnection[Any], guild_id: int) -> list[StoredQueueRow]: ...

    async def replace(
        self, conn: AsyncConnection[Any], guild_id: int, items: Sequence[QueueItem]
    ) -> None: ...


class NowPlayingRepository(Protocol):
    async def upsert(
        self,
        conn: AsyncConnection[Any],
        *,
        guild_id: int,
        play_id: UUID,
        track_id: UUID,
        state: str,
        started_at: datetime,
        paused_ms: int,
        owner_instance: str,
    ) -> None: ...

    async def clear(self, conn: AsyncConnection[Any], guild_id: int) -> None: ...


class VoiceSessionRepository(Protocol):
    async def open(self, conn: AsyncConnection[Any], session: VoiceSession) -> None: ...

    async def close(
        self,
        conn: AsyncConnection[Any],
        *,
        session_id: UUID,
        ended_at: datetime,
        end_reason: str,
    ) -> None: ...

    async def close_stale(
        self, conn: AsyncConnection[Any], *, guild_id: int, ended_at: datetime
    ) -> None: ...
