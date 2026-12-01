"""Fitness function F8 — every column holding a user identifier is inventoried (16.5).

The forget-me saga lands in P4 with the `privacy` module. Until then this test pins the
inventory: a new personal column fails the build until it is listed here and, from P4,
until its module's forget handler covers it.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MODULES = ROOT / "klara" / "modules"

# schema.table.column — reviewed against 05_data §8.6 ("On forget-me").
PERSONAL_COLUMNS = {
    "guilds.guild_settings.updated_by",
    "guilds.audit_entries.actor_id",
    "playback.queue_items.added_by",
    "activity.events.user_id",
}

_TABLE = re.compile(r"CREATE TABLE (?:IF NOT EXISTS )?([a-z_]+)\.([a-z_]+)\s*\((.*?)\n\s*\)", re.S)
_PERSONAL = re.compile(
    r"^\s*(user_id|added_by|updated_by|actor_id|owner_id|skipped_by|requested_by)\b"
)


def scan() -> set[str]:
    found: set[str] = set()
    for path in MODULES.rglob("migrations/**/*.py"):
        text = path.read_text(encoding="utf-8")
        for schema, table, body in _TABLE.findall(text):
            for line in body.splitlines():
                match = _PERSONAL.match(line)
                if match:
                    found.add(f"{schema}.{table}.{match.group(1)}")
    return found


def test_the_inventory_matches_the_schema() -> None:
    found = scan()
    unlisted = sorted(found - PERSONAL_COLUMNS)
    stale = sorted(PERSONAL_COLUMNS - found)
    assert not unlisted, (
        f"{unlisted} hold personal data; add them here and to their module's forget handler"
    )
    assert not stale, f"{stale} no longer exist; drop them from the inventory"
