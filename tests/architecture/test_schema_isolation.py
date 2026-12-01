"""Fitness function F3 — data ownership (16.5).

No foreign key whose schemas differ, no query that reads another module's schema.
`activity.events` is the one exception: every module inserts its events there through the
Unit of Work, which is how the transactional outbox works (05_data §8.1).
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
MODULES = ROOT / "klara" / "modules"
SCHEMAS = {"activity", "catalog", "guilds", "playback"}

_REFERENCES = re.compile(r"REFERENCES\s+([a-z_]+)\.", re.IGNORECASE)
# Only SQL positions, so `klara.modules.catalog.api` imports are not mistaken for queries.
_QUALIFIED = re.compile(
    r"\b(?:FROM|JOIN|INTO|UPDATE|TABLE|DELETE FROM)\s+(" + "|".join(SCHEMAS) + r")\.[a-z_]+",
    re.IGNORECASE,
)
_VIEW = re.compile(r"CREATE\s+(OR\s+REPLACE\s+)?VIEW", re.IGNORECASE)


def module_names() -> list[str]:
    return sorted(path.name for path in MODULES.iterdir() if (path / "__init__.py").exists())


@pytest.mark.parametrize("module", module_names())
def test_no_cross_schema_foreign_keys(module: str) -> None:
    for path in (MODULES / module / "infrastructure" / "migrations").rglob("*.py"):
        for referenced in _REFERENCES.findall(path.read_text(encoding="utf-8")):
            assert referenced.lower() == module, (
                f"{path.name} references {referenced}.*; references across schemas are by ID"
                " only (CLAUDE.md §2.5)"
            )


@pytest.mark.parametrize("module", module_names())
def test_queries_touch_only_the_owning_schema(module: str) -> None:
    allowed = {module, "activity"} if module != "activity" else {"activity"}
    for path in (MODULES / module / "infrastructure").rglob("*.py"):
        if "migrations" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        for match in _QUALIFIED.findall(text):
            assert match.lower() in allowed, (
                f"{path.relative_to(ROOT)} reads {match}.*; cross-schema reads go through the"
                " owning facade (03_modules §6.6)"
            )


@pytest.mark.parametrize("module", module_names())
def test_no_views_spanning_schemas(module: str) -> None:
    for path in (MODULES / module / "infrastructure").rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        if not _VIEW.search(text):
            continue
        schemas = {match.lower() for match in _QUALIFIED.findall(text)}
        assert len(schemas - {module}) == 0, f"{path.name} defines a view over {schemas}"


def test_every_module_owns_exactly_one_schema() -> None:
    for module in module_names():
        migrations = list((MODULES / module / "infrastructure" / "migrations").rglob("*.py"))
        assert migrations, f"{module} has no migration branch"
        created = {
            match.lower()
            for path in migrations
            for match in re.findall(
                r"CREATE SCHEMA IF NOT EXISTS ([a-z_]+)", path.read_text(encoding="utf-8")
            )
        }
        assert created == {module}, f"{module} creates {created}"
