"""Guild settings with optimistic locking (05_data §8.3, 06_states §9.9)."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from typing import Any

from klara.platform.errors import Conflict, DomainError


class RepeatMode(StrEnum):
    OFF = "off"
    ONE = "one"
    QUEUE = "queue"


class ControlPolicy(StrEnum):
    ANYONE = "anyone"
    DJ_ROLE = "dj_role"
    VOTE_SKIP = "vote_skip"


class StatsVisibility(StrEnum):
    MEMBERS = "members"
    ADMINS = "admins"
    OFF = "off"


class SettingsOutOfDate(Conflict):
    code = "settings_out_of_date"

    def __init__(self) -> None:
        super().__init__("settings changed meanwhile, reload and try again")


class UnknownSetting(DomainError):
    code = "unknown_setting"


class InvalidSetting(DomainError):
    code = "invalid_setting"


_IDLE_TIMEOUT_RANGE = (30, 3600)
_VOTE_SKIP_RANGE = (1, 100)


@dataclass(frozen=True, slots=True)
class GuildSettings:
    guild_id: int
    repeat_mode: RepeatMode = RepeatMode.OFF
    control_policy: ControlPolicy = ControlPolicy.ANYONE
    dj_role_id: int | None = None
    vote_skip_pct: int = 50
    idle_timeout_s: int = 300
    stats_visibility: StatsVisibility = StatsVisibility.MEMBERS
    search_provider: str = "ytdlp"
    version: int = 1
    updated_by: int | None = None
    updated_at: datetime | None = None

    @classmethod
    def defaults(cls, guild_id: int) -> GuildSettings:
        return cls(guild_id=guild_id)

    def patched(
        self,
        patch: Mapping[str, Any],
        *,
        expected_version: int | None,
        actor_id: int | None,
        at: datetime,
    ) -> GuildSettings:
        if expected_version is not None and expected_version != self.version:
            raise SettingsOutOfDate
        changes = {key: _coerce(key, value) for key, value in patch.items()}
        return replace(
            self,
            **changes,
            version=self.version + 1,
            updated_by=actor_id,
            updated_at=at,
        )


def _coerce(key: str, value: Any) -> Any:
    match key:
        case "repeat_mode":
            return RepeatMode(value)
        case "control_policy":
            return ControlPolicy(value)
        case "stats_visibility":
            return StatsVisibility(value)
        case "dj_role_id":
            return int(value) if value is not None else None
        case "vote_skip_pct":
            return _in_range(key, int(value), _VOTE_SKIP_RANGE)
        case "idle_timeout_s":
            return _in_range(key, int(value), _IDLE_TIMEOUT_RANGE)
        case "search_provider":
            return str(value)
        case _:
            raise UnknownSetting(f"{key} is not a guild setting")


def _in_range(key: str, value: int, bounds: tuple[int, int]) -> int:
    low, high = bounds
    if not low <= value <= high:
        raise InvalidSetting(f"{key} must be between {low} and {high}")
    return value
