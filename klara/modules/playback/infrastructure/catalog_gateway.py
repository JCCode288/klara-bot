"""playback → catalog, through catalog's facade only (CLAUDE.md §2.2/§2.7).

Replacing this class with an HTTP client is all it takes to make catalog a service.
"""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from klara.modules.catalog.api import CatalogFacade, TrackDTO
from klara.modules.playback.application.ports import (
    ResolvedRefs,
    SourceHint,
    StreamSpec,
    TrackRef,
)
from klara.platform.context import Ctx


class CatalogFacadeGateway:
    def __init__(self, facade: CatalogFacade) -> None:
        self._facade = facade

    async def resolve(self, ctx: Ctx, query_or_url: str) -> ResolvedRefs:
        result = await self._facade.resolve(ctx, query_or_url)
        return ResolvedRefs(
            tracks=tuple(_ref(track) for track in result.tracks if track.playable),
            collection_title=result.collection_title,
        )

    async def tracks(self, track_ids: Sequence[UUID]) -> list[TrackRef]:
        return [_ref(track) for track in await self._facade.get_tracks(track_ids)]

    async def stream(
        self, track_id: UUID, *, hint: SourceHint | None = None, force_refresh: bool = False
    ) -> StreamSpec:
        if hint is not None:
            stream = await self._facade.stream_for_source(
                provider=hint.provider,
                external_id=hint.external_id,
                url=hint.url,
                force_refresh=force_refresh,
            )
        else:
            stream = await self._facade.stream_for(track_id, force_refresh=force_refresh)
        return StreamSpec(
            url=stream.url,
            headers=stream.headers,
            codec=stream.codec,
            expires_at=stream.expires_at,
            is_live=stream.is_live,
        )

    async def report_failure(self, track_id: UUID, *, reason: str, permanent: bool = False) -> None:
        await self._facade.report_playback_failure(track_id, reason=reason, permanent=permanent)


def _ref(track: TrackDTO) -> TrackRef:
    return TrackRef(
        track_id=track.track_id,
        recording_id=track.recording_id,
        title=track.title,
        artist=track.artist,
        duration_ms=track.duration_ms,
        hint=SourceHint(provider=track.provider, external_id=track.external_id, url=track.url),
    )
