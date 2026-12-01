"""guilds' published contract (03_modules §6.5)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import ClassVar

from klara.platform.events.registry import event_registry


@event_registry.register
@dataclass(frozen=True, slots=True)
class GuildJoined:
    event_type: ClassVar[str] = "guild.joined"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = "guilds"

    name: str


@event_registry.register
@dataclass(frozen=True, slots=True)
class GuildLeft:
    event_type: ClassVar[str] = "guild.left"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = "guilds"

    name: str


@event_registry.register
@dataclass(frozen=True, slots=True)
class SettingsChanged:
    event_type: ClassVar[str] = "settings.changed"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = "guilds"

    changed: tuple[str, ...]
    version: int
    actor_id: int | None
