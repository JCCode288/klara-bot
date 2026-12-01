"""Guild lifecycle (06_states §9.9)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum

from klara.platform.errors import IllegalTransition


class GuildStatus(StrEnum):
    ACTIVE = "active"
    LEFT = "left"
    PURGED = "purged"


@dataclass(slots=True)
class Guild:
    guild_id: int
    name: str
    icon_hash: str | None
    status: GuildStatus
    joined_at: datetime
    left_at: datetime | None = None

    def rejoin(self, *, name: str, icon_hash: str | None, at: datetime) -> None:
        if self.status is GuildStatus.PURGED:
            raise IllegalTransition(str(self.status), "rejoin")
        returning = self.status is GuildStatus.LEFT
        self.name = name
        self.icon_hash = icon_hash
        self.status = GuildStatus.ACTIVE
        self.left_at = None
        if returning:
            self.joined_at = at

    def mark_left(self, *, at: datetime) -> None:
        if self.status is not GuildStatus.ACTIVE:
            raise IllegalTransition(str(self.status), "mark_left")
        self.status = GuildStatus.LEFT
        self.left_at = at
