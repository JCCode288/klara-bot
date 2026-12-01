"""Title fingerprints for duplicate detection (ADR 018).

The strong signals are `track_id` and `recording_id`; this covers the leftover case, the
same song uploaded twice under differently decorated titles. Normalisation stays
deliberately shallow: it removes decoration, never meaning, so a live version or a remix
keeps a fingerprint of its own.
"""

from __future__ import annotations

import hashlib
import re

_FINGERPRINT_LENGTH = 16

# Decoration uploaders add around the real title.
_BRACKETED = re.compile(r"[(\[{][^)\]}]*[)\]}]")
_FEATURING = re.compile(r"\b(?:feat|ft|featuring|with)\b.*$")
_NOISE_WORDS = re.compile(
    r"\b(?:official|video|audio|music|lyric|lyrics|mv|hd|hq|4k|full|version|visualizer)\b"
)
_PUNCTUATION = re.compile(r"[^\w\s]+", re.UNICODE)
_WHITESPACE = re.compile(r"\s+")

# Words that change *which* recording this is; a title keeps them even inside brackets.
_MEANINGFUL = (
    "live",
    "remix",
    "cover",
    "acoustic",
    "instrumental",
    "remaster",
    "remastered",
    "demo",
    "karaoke",
    "sped up",
    "slowed",
    "nightcore",
    "radio edit",
    "extended",
)


def normalise_title(artist: str, title: str) -> str:
    """`artist | title` reduced to the part that identifies the recording."""
    kept = " ".join(_keep_meaningful_brackets(title.casefold()))
    kept = _FEATURING.sub(" ", kept)
    kept = _NOISE_WORDS.sub(" ", kept)
    kept = _PUNCTUATION.sub(" ", kept)
    title_part = _WHITESPACE.sub(" ", kept).strip()

    artist_part = _WHITESPACE.sub(
        " ", _PUNCTUATION.sub(" ", _FEATURING.sub(" ", artist.casefold()))
    ).strip()
    return f"{artist_part}|{title_part}"


def title_fingerprint(artist: str, title: str) -> str:
    digest = hashlib.sha256(normalise_title(artist, title).encode("utf-8"))
    return digest.hexdigest()[:_FINGERPRINT_LENGTH]


def _keep_meaningful_brackets(title: str) -> list[str]:
    """Drop `(Official Video)` but keep `(Live at Budokan)`."""
    parts: list[str] = []
    last_end = 0
    for match in _BRACKETED.finditer(title):
        parts.append(title[last_end : match.start()])
        inside = match.group()[1:-1]
        if any(word in inside for word in _MEANINGFUL):
            parts.append(inside)
        last_end = match.end()
    parts.append(title[last_end:])
    return parts
