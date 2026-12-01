"""SourceProvider implementations used by catalog's infrastructure (04_player §7.2).

Each provider is an Anti-Corruption Layer: no external payload (yt-dlp dict, HTTP body)
leaves this package.
"""

from klara.providers.base import (
    Capability,
    ProviderRef,
    ResolvedItem,
    SourceProvider,
    StreamDescriptor,
    TrackCandidate,
)
from klara.providers.registry import ProviderRegistry

__all__ = [
    "Capability",
    "ProviderRef",
    "ProviderRegistry",
    "ResolvedItem",
    "SourceProvider",
    "StreamDescriptor",
    "TrackCandidate",
]
