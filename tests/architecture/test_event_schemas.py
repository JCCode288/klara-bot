"""Fitness function F4 — event-schema compatibility (16.5).

Within a version, events may only gain optional fields. A breaking change needs `vN+1`
plus an upcaster, which shows up here as a new key, never as a changed one.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

# Importing the modules registers their payload types.
import klara.modules.catalog.events  # noqa: F401
import klara.modules.guilds.events  # noqa: F401
import klara.modules.playback.events  # noqa: F401
from klara.platform.events.registry import event_registry

SNAPSHOT = Path(__file__).with_name("event_schemas.json")


def recorded() -> dict[str, dict[str, str]]:
    return json.loads(SNAPSHOT.read_text(encoding="utf-8"))


def current() -> dict[str, dict[str, str]]:
    return event_registry.schema()


def test_no_published_event_version_disappeared() -> None:
    missing = sorted(set(recorded()) - set(current()))
    assert not missing, (
        f"{missing} are still in the event log; keep the payload type and add a new version"
    )


@pytest.mark.parametrize("key", sorted(recorded()))
def test_fields_are_only_added(key: str) -> None:
    before, after = recorded()[key], current()[key]
    for field, annotation in before.items():
        assert field in after, f"{key}.{field} was removed; that needs a new version"
        assert after[field] == annotation, (
            f"{key}.{field} changed from {annotation} to {after[field]}; that needs a new version"
        )


def test_new_fields_are_optional() -> None:
    for key, fields in current().items():
        added = set(fields) - set(recorded().get(key, {}))
        if key not in recorded():
            continue
        for field in sorted(added):
            assert "None" in fields[field], (
                f"{key}.{field} is new and required; additive changes must be optional"
            )


def test_the_snapshot_is_up_to_date() -> None:
    """Refresh with:
    python -c "import json,klara.modules.catalog.events,klara.modules.guilds.events,\
klara.modules.playback.events;from klara.platform.events.registry import event_registry;\
print(json.dumps(event_registry.schema(), indent=2, sort_keys=True))"
    """
    assert set(current()) == set(recorded()), (
        "new event types must be added to tests/architecture/event_schemas.json"
    )
