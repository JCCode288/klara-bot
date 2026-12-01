"""yt-dlp provider — the Anti-Corruption Layer around yt-dlp.

yt-dlp info dicts never leave this module (CLAUDE.md §4). Extraction is blocking, so it
runs in a bounded thread pool and never on the event loop (04_player §7.2).
"""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any
from urllib.parse import parse_qs, urlsplit, urlunsplit

import structlog
import yt_dlp
from yt_dlp.utils import DownloadError, ExtractorError

from klara.platform.errors import ProviderError
from klara.providers.base import (
    Capability,
    ProviderRef,
    ResolvedItem,
    StreamDescriptor,
    TrackCandidate,
)

log = structlog.get_logger(module="providers.ytdlp")

PROVIDER_ID = "ytdlp"

_COMMON_OPTIONS: Mapping[str, Any] = {
    "quiet": True,
    "no_warnings": True,
    "skip_download": True,
    "noprogress": True,
    "socket_timeout": 15,
    "retries": 2,
    "cachedir": False,
    "ignoreconfig": True,
}

_MEDIA_SUFFIXES = (".mp3", ".ogg", ".opus", ".m4a", ".flac", ".wav", ".aac", ".webm")

_PERMANENT_MARKERS = (
    "video unavailable",
    "private video",
    "removed by the uploader",
    "is not available in your country",
    "this video has been removed",
    "members-only",
    "sign in to confirm your age",
)


class YtDlpProvider:
    id = PROVIDER_ID
    capabilities = Capability.SEARCH | Capability.URL | Capability.COLLECTION | Capability.STREAM

    def __init__(self, *, pool_size: int = 4, playlist_limit: int = 100) -> None:
        self._executor = ThreadPoolExecutor(max_workers=pool_size, thread_name_prefix="ytdlp")
        self._playlist_limit = playlist_limit

    def can_handle(self, url: str) -> bool:
        if not url.startswith(("http://", "https://")):
            return False
        parts = urlsplit(url)
        if not parts.netloc:
            return False
        # yt-dlp's generic extractor would accept anything; a bare media file belongs to
        # the HTTP provider, which is the last link in the chain.
        return not parts.path.lower().endswith(_MEDIA_SUFFIXES)

    async def search(self, query: str, limit: int) -> list[TrackCandidate]:
        info = await self._extract(
            f"ytsearch{max(limit, 1)}:{_clean_query(query)}",
            {**_COMMON_OPTIONS, "extract_flat": "in_playlist"},
        )
        entries = info.get("entries") or []
        return [_candidate(entry) for entry in entries if entry]

    async def resolve(self, url: str) -> ResolvedItem:
        cleaned = _clean_query(url)
        info = await self._extract(
            cleaned,
            {
                **_COMMON_OPTIONS,
                "noplaylist": False,
                "extract_flat": "in_playlist",
                "playlist_items": f"1-{self._playlist_limit}",
            },
        )
        if info.get("_type") in ("playlist", "multi_video"):
            entries = [entry for entry in (info.get("entries") or []) if entry]
            return ResolvedItem(
                tracks=tuple(_candidate(entry) for entry in entries),
                collection_title=info.get("title"),
                collection_id=str(info.get("id") or cleaned),
            )
        return ResolvedItem(tracks=(_candidate(info),))

    async def stream(self, ref: ProviderRef) -> StreamDescriptor:
        info = await self._extract(
            ref.url,
            {
                **_COMMON_OPTIONS,
                "noplaylist": True,
                # Opus first so FFmpegOpusAudio can pass the stream through unencoded.
                "format": "bestaudio[acodec=opus]/bestaudio/best",
            },
        )
        selected = _selected_format(info)
        url = selected.get("url")
        if not url:
            raise ProviderError(self.id, f"no audio stream for {ref.external_id}")
        return StreamDescriptor(
            url=url,
            headers=dict(selected.get("http_headers") or {}),
            codec=(selected.get("acodec") or "").split(".")[0] or None,
            expires_at=_expires_at(url),
            is_live=bool(info.get("is_live")),
        )

    async def close(self) -> None:
        self._executor.shutdown(wait=False, cancel_futures=True)

    async def _extract(self, target: str, options: Mapping[str, Any]) -> dict[str, Any]:
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(self._executor, self._extract_sync, target, options)
        except (DownloadError, ExtractorError) as exc:
            message = str(exc)
            raise ProviderError(self.id, message, permanent=_is_permanent(message)) from exc
        except OSError as exc:
            raise ProviderError(self.id, str(exc)) from exc

    def _extract_sync(self, target: str, options: Mapping[str, Any]) -> dict[str, Any]:
        with yt_dlp.YoutubeDL(dict(options)) as ydl:
            info = ydl.extract_info(target, download=False)
        if not info:
            raise ProviderError(self.id, f"nothing extracted for {target}", permanent=True)
        return dict(info)


def _selected_format(info: Mapping[str, Any]) -> Mapping[str, Any]:
    if info.get("url"):
        return info
    requested = info.get("requested_formats") or []
    for candidate in requested:
        if candidate.get("acodec") not in (None, "none"):
            return candidate
    return requested[0] if requested else {}


def _candidate(entry: Mapping[str, Any]) -> TrackCandidate:
    duration = entry.get("duration")
    uploader = entry.get("uploader") or entry.get("channel") or entry.get("artist")
    url = entry.get("webpage_url") or entry.get("url") or ""
    return TrackCandidate(
        provider=PROVIDER_ID,
        external_id=str(entry.get("id") or url),
        title=(entry.get("title") or "Unknown title").strip(),
        artists=tuple(filter(None, (uploader,))),
        duration_ms=int(duration * 1000) if duration else None,
        isrc=entry.get("isrc"),
        url=url,
        thumbnail=entry.get("thumbnail"),
        is_live=bool(entry.get("is_live")),
    )


def _clean_query(query: str) -> str:
    """Drop tracking parameters (`?si=...`) so the same link resolves to one track."""
    if not query.startswith("http"):
        return query.strip()
    parts = urlsplit(query.strip())
    if "si=" in parts.query:
        return urlunsplit((parts.scheme, parts.netloc, parts.path, "", parts.fragment))
    return urlunsplit(parts)


def _expires_at(url: str) -> datetime | None:
    expire = parse_qs(urlsplit(url).query).get("expire")
    if not expire:
        return None
    try:
        return datetime.fromtimestamp(int(expire[0]), tz=UTC)
    except (TypeError, ValueError):
        return None


def _is_permanent(message: str) -> bool:
    lowered = message.lower()
    return any(marker in lowered for marker in _PERMANENT_MARKERS)
