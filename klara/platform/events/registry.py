"""Declared event types, by `(type, version)`.

This is a type registry, not an injected dependency: payload classes register themselves
at import time so the event-schema compatibility check (fitness function F4) and the
subscription runner can decode stored rows into typed payloads.
"""

from __future__ import annotations

import dataclasses
from collections.abc import Iterator, Mapping
from typing import Any, TypeVar

from klara.platform.events.envelope import EventPayload

P = TypeVar("P", bound=EventPayload)


class EventRegistry:
    def __init__(self) -> None:
        self._by_key: dict[tuple[str, int], type[EventPayload]] = {}

    def register(self, payload_cls: type[P]) -> type[P]:
        if not dataclasses.is_dataclass(payload_cls):
            raise TypeError(f"{payload_cls.__name__} must be a frozen dataclass")
        key = (payload_cls.event_type, payload_cls.event_version)
        existing = self._by_key.get(key)
        if existing is not None and existing is not payload_cls:
            raise ValueError(f"event {key} already registered by {existing.__name__}")
        self._by_key[key] = payload_cls
        return payload_cls

    def payload_class(self, event_type: str, version: int) -> type[EventPayload] | None:
        return self._by_key.get((event_type, version))

    def latest_version(self, event_type: str) -> int:
        versions = [v for (t, v) in self._by_key if t == event_type]
        if not versions:
            raise KeyError(event_type)
        return max(versions)

    def decode(self, event_type: str, version: int, payload: Mapping[str, Any]) -> Any:
        payload_cls = self.payload_class(event_type, version)
        if payload_cls is None:
            return payload
        fields = {f.name for f in dataclasses.fields(payload_cls)}  # type: ignore[arg-type]
        # Consumers ignore unknown fields (03_modules §6.5 evolution rules).
        return payload_cls(**{k: v for k, v in payload.items() if k in fields})  # type: ignore[call-arg]

    def schema(self) -> dict[str, dict[str, str]]:
        return {
            f"{event_type}.v{version}": {
                f.name: _type_name(f.type)
                for f in dataclasses.fields(cls)  # type: ignore[arg-type]
            }
            for (event_type, version), cls in sorted(self._by_key.items())
        }

    def __iter__(self) -> Iterator[tuple[tuple[str, int], type[EventPayload]]]:
        return iter(sorted(self._by_key.items()))


def _type_name(annotation: Any) -> str:
    return (
        annotation
        if isinstance(annotation, str)
        else getattr(annotation, "__name__", str(annotation))
    )


event_registry = EventRegistry()
