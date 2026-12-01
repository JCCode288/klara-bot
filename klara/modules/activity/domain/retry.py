"""Handler retry policy: exponential backoff, capped, then dead-lettered (05_data §8.4)."""

from __future__ import annotations


def next_attempt_delay_s(attempts: int, *, base_s: float = 2.0, cap_s: float = 600.0) -> float:
    if attempts < 1:
        raise ValueError("attempts starts at 1")
    return min(base_s * 2.0 ** (attempts - 1), cap_s)


def is_exhausted(attempts: int, *, max_attempts: int) -> bool:
    return attempts >= max_attempts
