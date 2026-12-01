"""Resolve a query or URL into stored, playable tracks (07_runtime_patterns §10.1)."""

from __future__ import annotations

from dataclasses import dataclass

import structlog
from psycopg import AsyncConnection

from klara.modules.catalog.application.ports import (
    RecordingRepository,
    SourceGateway,
    TrackRepository,
)
from klara.modules.catalog.domain.recording import Recording
from klara.modules.catalog.domain.track import Track
from klara.modules.catalog.events import TrackDiscovered
from klara.platform.clock import Clock
from klara.platform.context import Ctx
from klara.platform.db.uow import UnitOfWorkFactory
from klara.platform.errors import NothingResolved
from klara.platform.events.envelope import envelope_for
from klara.providers.base import ResolvedItem, TrackCandidate

log = structlog.get_logger(module="catalog")


@dataclass(frozen=True, slots=True)
class ResolvedTracks:
    tracks: tuple[Track, ...]
    collection_title: str | None = None


class ResolveQuery:
    def __init__(
        self,
        *,
        unit_of_work: UnitOfWorkFactory,
        tracks: TrackRepository,
        recordings: RecordingRepository,
        gateway: SourceGateway,
        clock: Clock,
        search_limit: int,
    ) -> None:
        self._unit_of_work = unit_of_work
        self._tracks = tracks
        self._recordings = recordings
        self._gateway = gateway
        self._clock = clock
        self._search_limit = search_limit

    async def execute(
        self, ctx: Ctx, query_or_url: str, *, provider_hint: str | None = None
    ) -> ResolvedTracks:
        # Provider work happens before the transaction opens: no I/O inside a
        # transaction, or every event-log reader stalls (CLAUDE.md §3).
        item = await self._fetch(query_or_url, provider_hint)
        if not item.tracks:
            raise NothingResolved(f"nothing found for {query_or_url!r}")
        stored = await self._store(ctx, item)
        return ResolvedTracks(tracks=stored, collection_title=item.collection_title)

    async def _fetch(self, query_or_url: str, provider_hint: str | None) -> ResolvedItem:
        if _is_url(query_or_url):
            return await self._gateway.resolve_url(query_or_url)
        candidates = await self._gateway.search(
            query_or_url, limit=self._search_limit, provider_id=provider_hint
        )
        return ResolvedItem(tracks=tuple(candidates[:1]))

    async def _store(self, ctx: Ctx, item: ResolvedItem) -> tuple[Track, ...]:
        stored: list[Track] = []
        async with self._unit_of_work() as uow:
            for candidate in item.tracks:
                existing = await self._tracks.by_external(
                    uow.connection, provider=candidate.provider, external_id=candidate.external_id
                )
                if existing is not None:
                    stored.append(existing)
                    continue
                recording = await self._recording_for(uow.connection, candidate)
                track = Track.discovered(
                    provider=candidate.provider,
                    external_id=candidate.external_id,
                    recording_id=recording.recording_id,
                    title=candidate.title,
                    artist_text=candidate.artist_text,
                    duration_ms=candidate.duration_ms,
                    isrc=candidate.isrc,
                    playable=self._gateway.is_playable(candidate.provider),
                    url=candidate.url,
                )
                stored_track = await self._tracks.add(uow.connection, track)
                if stored_track.track_id != track.track_id:
                    # Another request stored this track first; drop the recording we
                    # speculatively created for it.
                    await self._recordings.remove(uow.connection, recording.recording_id)
                    stored.append(stored_track)
                    continue
                uow.record(
                    envelope_for(
                        TrackDiscovered(
                            track_id=str(track.track_id),
                            provider=track.provider,
                            external_id=track.external_id,
                            recording_id=str(track.recording_id),
                            title=track.title,
                            artist=track.artist_text,
                            duration_ms=track.duration_ms,
                            isrc=track.isrc,
                        ),
                        clock=self._clock,
                        guild_id=ctx.guild_id,
                        user_id=ctx.user_id,
                        correlation_id=ctx.correlation_id,
                    )
                )
                stored.append(track)
        return tuple(stored)

    async def _recording_for(
        self, connection: AsyncConnection[object], candidate: TrackCandidate
    ) -> Recording:
        if candidate.isrc:
            known = await self._recordings.by_isrc(connection, candidate.isrc)
            if known is not None:
                return known
        recording = Recording.provisional(
            artist=candidate.artist_text,
            title=candidate.title,
            duration_ms=candidate.duration_ms,
            isrc=candidate.isrc,
        )
        await self._recordings.add(connection, recording)
        return recording


def _is_url(value: str) -> bool:
    return value.strip().lower().startswith(("http://", "https://"))
