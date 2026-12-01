"""Cursor ordering and the retry policy (05_data §8.4)."""

from __future__ import annotations

import pytest

from klara.modules.activity.domain.cursor import Cursor
from klara.modules.activity.domain.retry import is_exhausted, next_attempt_delay_s


def test_cursor_orders_by_transaction_then_position() -> None:
    assert Cursor(tx_id=5, position=100) > Cursor(tx_id=4, position=999)
    assert Cursor(tx_id=5, position=101) > Cursor(tx_id=5, position=100)
    assert Cursor.start() == Cursor(tx_id=0, position=0)


def test_a_cursor_never_moves_backwards() -> None:
    cursor = Cursor(tx_id=10, position=50)
    assert cursor.advanced_to(9, 999) == cursor
    assert cursor.advanced_to(11, 1) == Cursor(tx_id=11, position=1)


def test_backoff_grows_and_is_capped() -> None:
    assert next_attempt_delay_s(1, base_s=2.0, cap_s=600) == 2.0
    assert next_attempt_delay_s(3, base_s=2.0, cap_s=600) == 8.0
    assert next_attempt_delay_s(20, base_s=2.0, cap_s=600) == 600.0
    with pytest.raises(ValueError):
        next_attempt_delay_s(0)


def test_exhaustion_matches_the_configured_limit() -> None:
    assert not is_exhausted(7, max_attempts=8)
    assert is_exhausted(8, max_attempts=8)
