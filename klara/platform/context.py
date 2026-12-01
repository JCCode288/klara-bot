"""`Ctx` travels with every facade call: who acted, where, and which interaction."""

from __future__ import annotations

from dataclasses import dataclass, field

from klara.platform.events.envelope import CorrelationId
from klara.platform.ids import uuid7


@dataclass(frozen=True, slots=True)
class Ctx:
    guild_id: int | None = None
    user_id: int | None = None
    correlation_id: CorrelationId = field(default_factory=uuid7)
    locale: str = "en"
