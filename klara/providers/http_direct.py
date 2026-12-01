"""Direct audio URLs and internet radio.

The scheme is allow-listed and every resolved address is checked against private,
loopback, link-local and reserved ranges before the URL is handed to FFmpeg (SSRF,
09_security_ops §13).
"""

from __future__ import annotations

import asyncio
import ipaddress
import socket
from pathlib import PurePosixPath
from urllib.parse import unquote, urlsplit

from klara.platform.errors import ProviderError
from klara.providers.base import (
    Capability,
    ProviderRef,
    ResolvedItem,
    StreamDescriptor,
    TrackCandidate,
)

PROVIDER_ID = "http"

_MEDIA_SUFFIXES = (".mp3", ".ogg", ".opus", ".m4a", ".flac", ".wav", ".aac", ".m3u8")


class HttpDirectProvider:
    id = PROVIDER_ID
    capabilities = Capability.URL | Capability.STREAM

    def __init__(self, *, allowed_schemes: tuple[str, ...] = ("http", "https")) -> None:
        self._allowed_schemes = allowed_schemes

    def can_handle(self, url: str) -> bool:
        parts = urlsplit(url)
        return parts.scheme in self._allowed_schemes and bool(parts.netloc)

    async def search(self, query: str, limit: int) -> list[TrackCandidate]:
        raise ProviderError(self.id, "direct URLs cannot be searched", permanent=True)

    async def resolve(self, url: str) -> ResolvedItem:
        await self._assert_public(url)
        parts = urlsplit(url)
        name = PurePosixPath(unquote(parts.path)).name or parts.netloc
        is_stream = not parts.path.lower().endswith(_MEDIA_SUFFIXES)
        return ResolvedItem(
            tracks=(
                TrackCandidate(
                    provider=PROVIDER_ID,
                    external_id=url,
                    title=name,
                    artists=(parts.netloc,),
                    duration_ms=None,
                    isrc=None,
                    url=url,
                    is_live=is_stream,
                ),
            )
        )

    async def stream(self, ref: ProviderRef) -> StreamDescriptor:
        await self._assert_public(ref.url)
        # FFmpeg probes codec and bitrate itself (discord.py `from_probe`).
        return StreamDescriptor(url=ref.url, is_live=not ref.url.lower().endswith(_MEDIA_SUFFIXES))

    async def _assert_public(self, url: str) -> None:
        parts = urlsplit(url)
        if parts.scheme not in self._allowed_schemes:
            raise ProviderError(self.id, f"scheme {parts.scheme!r} is not allowed", permanent=True)
        host = parts.hostname
        if not host:
            raise ProviderError(self.id, "missing host", permanent=True)
        for address in await _resolve_addresses(host):
            if not address.is_global or address.is_multicast:
                raise ProviderError(self.id, "private addresses are blocked", permanent=True)


async def _resolve_addresses(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        infos = await asyncio.get_running_loop().getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    except socket.gaierror as exc:
        raise ProviderError(PROVIDER_ID, f"cannot resolve {host}", permanent=True) from exc
    return [ipaddress.ip_address(info[4][0]) for info in infos]
