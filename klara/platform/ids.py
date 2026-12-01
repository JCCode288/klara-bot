"""Klara IDs: UUIDv7 (time-ordered, index-friendly) and Discord snowflake helpers."""

from __future__ import annotations

import os
import time
import uuid
from typing import cast

# Python 3.14 ships uuid.uuid7; 3.13 (the runtime image) does not.
_UUID7_NATIVE = getattr(uuid, "uuid7", None)


def uuid7() -> uuid.UUID:
    """Time-ordered UUID: 48-bit unix millisecond prefix, version 7, 74 random bits."""
    if _UUID7_NATIVE is not None:
        return cast(uuid.UUID, _UUID7_NATIVE())

    unix_ms = time.time_ns() // 1_000_000
    rand = int.from_bytes(os.urandom(10), "big")
    value = (unix_ms & 0xFFFFFFFFFFFF) << 80
    value |= 0x7 << 76
    value |= ((rand >> 12) & 0xFFF) << 64
    value |= 0b10 << 62
    value |= rand & 0x3FFFFFFFFFFFFFFF
    return uuid.UUID(int=value)


def snowflake_timestamp_ms(snowflake: int) -> int:
    """Discord epoch is 2015-01-01T00:00:00Z."""
    return (snowflake >> 22) + 1_420_070_400_000
