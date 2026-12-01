"""catalog facade (03_modules §6.4). Frozen DTOs of primitives cross this boundary."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from klara.modules.catalog.application.get_stream import GetStream
from klara.modules.catalog.application.ports import RecordingRepository, TrackRepository
from klara.modules.catalog.application.report_failure import ReportPlaybackFailure
from klara.modules.catalog.application.resolve import ResolveQuery
from klara.modules.catalog.domain.recording import Recording
from klara.modules.catalog.domain.track import Track
from klara.platform.context import Ctx
from klara.platform.db.uow import UnitOfWorkFactory
from klara.platform.observability.metrics import Metrics, timed


@dataclass(frozen=True, slots=True)
class TrackDTO:
    track_id: UUID
    provider: str
    external_id: str
    recording_id: UUID
    title: str
    artist: str
    duration_ms: int | None
    isrc: str | None
    playable: bool
    availability: str
    url: str


@dataclass(frozen=True, slots=True)
class RecordingDTO:
    recording_id: UUID
    artist: str
    title: str
    status: str
    duration_ms: int | None
    isrc: str | None


@dataclass(frozen=True, slots=True)
class ResolveResult:
    tracks: tuple[TrackDTO, ...]
    collection_title: str | None = None

    @property
    def is_collection(self) -> bool:
        return self.collection_title is not None


@dataclass(frozen=True, slots=True)
class StreamDTO:
    url: str
    headers: Mapping[str, str]
    codec: str | None
    expires_at: datetime | None
    is_live: bool

    @property
    def is_opus(self) -> bool:
        return (self.codec or "").lower() == "opus"


class CatalogFacade:
    def __init__(
        self,
        *,
        resolve_query: ResolveQuery,
        get_stream: GetStream,
        report_failure: ReportPlaybackFailure,
        tracks: TrackRepository,
        recordings: RecordingRepository,
        unit_of_work: UnitOfWorkFactory,
        metrics: Metrics,
    ) -> None:
        self._resolve_query = resolve_query
        self._get_stream = get_stream
        self._report_failure = report_failure
        self._tracks = tracks
        self._recordings = recordings
        self._unit_of_work = unit_of_work
        self._metrics = metrics

    async def resolve(
        self, ctx: Ctx, query_or_url: str, *, provider_hint: str | None = None
    ) -> ResolveResult:
        with timed(self._metrics, "catalog", "resolve"):
            resolved = await self._resolve_query.execute(
                ctx, query_or_url, provider_hint=provider_hint
            )
        return ResolveResult(
            tracks=tuple(_track_dto(track) for track in resolved.tracks),
            collection_title=resolved.collection_title,
        )

    async def get_tracks(self, track_ids: Sequence[UUID]) -> list[TrackDTO]:
        if not track_ids:
            return []
        with timed(self._metrics, "catalog", "get_tracks"):
            async with self._unit_of_work() as uow:
                tracks = await self._tracks.by_ids(uow.connection, track_ids)
        return [_track_dto(track) for track in tracks]

    async def get_recordings(self, recording_ids: Sequence[UUID]) -> list[RecordingDTO]:
        if not recording_ids:
            return []
        with timed(self._metrics, "catalog", "get_recordings"):
            async with self._unit_of_work() as uow:
                recordings = await self._recordings.by_ids(uow.connection, recording_ids)
        return [_recording_dto(recording) for recording in recordings]

    async def stream_for(self, track_id: UUID, *, force_refresh: bool = False) -> StreamDTO:
        with timed(self._metrics, "catalog", "stream_for"):
            descriptor = await self._get_stream.execute(track_id, force_refresh=force_refresh)
        return StreamDTO(
            url=descriptor.url,
            headers=dict(descriptor.headers),
            codec=descriptor.codec,
            expires_at=descriptor.expires_at,
            is_live=descriptor.is_live,
        )

    async def stream_for_source(
        self,
        *,
        provider: str,
        external_id: str,
        url: str,
        force_refresh: bool = False,
    ) -> StreamDTO:
        with timed(self._metrics, "catalog", "stream_for_source"):
            descriptor = await self._get_stream.from_source(
                provider=provider, external_id=external_id, url=url, force_refresh=force_refresh
            )
        return StreamDTO(
            url=descriptor.url,
            headers=dict(descriptor.headers),
            codec=descriptor.codec,
            expires_at=descriptor.expires_at,
            is_live=descriptor.is_live,
        )

    async def report_playback_failure(
        self, track_id: UUID, *, reason: str, permanent: bool = False
    ) -> str:
        with timed(self._metrics, "catalog", "report_playback_failure"):
            availability = await self._report_failure.execute(
                track_id, reason=reason, permanent=permanent
            )
        return str(availability)


def _track_dto(track: Track) -> TrackDTO:
    return TrackDTO(
        track_id=track.track_id,
        provider=track.provider,
        external_id=track.external_id,
        recording_id=track.recording_id,
        title=track.title,
        artist=track.artist_text,
        duration_ms=track.duration_ms,
        isrc=track.isrc,
        playable=track.playable,
        availability=str(track.availability),
        url=track.url,
    )


def _recording_dto(recording: Recording) -> RecordingDTO:
    return RecordingDTO(
        recording_id=recording.recording_id,
        artist=recording.artist,
        title=recording.title,
        status=str(recording.status),
        duration_ms=recording.duration_ms,
        isrc=recording.isrc,
    )
