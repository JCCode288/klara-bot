"""Subscription cursor.

Ordering is `(tx_id, position)`, never `position` alone: identity values are handed out
before commit, so a slow transaction can commit an earlier position after a faster one
committed a later one. A reader that remembered only the position would skip it forever
(05_data §8.4).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Self


@dataclass(frozen=True, order=True, slots=True)
class Cursor:
    tx_id: int
    position: int

    @classmethod
    def start(cls) -> Self:
        return cls(tx_id=0, position=0)

    def advanced_to(self, tx_id: int, position: int) -> Cursor:
        candidate = Cursor(tx_id=tx_id, position=position)
        return candidate if candidate > self else self
