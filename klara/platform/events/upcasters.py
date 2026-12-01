"""Upcasters keep events recorded years ago readable by today's handlers (03_modules §6.5).

A breaking payload change creates version N+1 and one upcaster from N to N+1; the chain
is applied on read, in the activity module, never by rewriting the log.
"""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, Protocol

from klara.platform.events.envelope import EventEnvelope


class Upcaster(Protocol):
    event_type: str
    from_version: int
    to_version: int

    def upcast(self, payload: Mapping[str, Any]) -> Mapping[str, Any]: ...


class UpcasterChain:
    def __init__(self, upcasters: tuple[Upcaster, ...] = ()) -> None:
        self._by_key: dict[tuple[str, int], Upcaster] = {
            (u.event_type, u.from_version): u for u in upcasters
        }

    def apply(self, envelope: EventEnvelope) -> EventEnvelope:
        payload, version = envelope.payload, envelope.version
        while (upcaster := self._by_key.get((envelope.type, version))) is not None:
            payload = upcaster.upcast(payload)
            if upcaster.to_version <= version:
                raise ValueError(f"upcaster for {envelope.type} v{version} does not advance")
            version = upcaster.to_version
        return envelope if version == envelope.version else envelope.with_payload(payload, version)
