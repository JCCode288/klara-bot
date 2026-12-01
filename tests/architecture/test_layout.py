"""The repository shape from 16.1 / CLAUDE.md §1 — a new top-level package needs an ADR."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
KLARA = ROOT / "klara"

ALLOWED_PACKAGES = {"platform", "modules", "adapters", "providers"}
# The ten business modules plus activity (03_modules §6.1). Later phases add the rest.
PLANNED_MODULES = {
    "identity",
    "guilds",
    "catalog",
    "playback",
    "library",
    "history",
    "insights",
    "recommendations",
    "enrichment",
    "privacy",
    "activity",
}
BUILT_IN_P1 = {"activity", "catalog", "guilds", "playback"}


def packages() -> set[str]:
    return {
        path.name for path in KLARA.iterdir() if path.is_dir() and (path / "__init__.py").exists()
    }


def modules() -> set[str]:
    return {
        path.name
        for path in (KLARA / "modules").iterdir()
        if path.is_dir() and (path / "__init__.py").exists()
    }


def test_only_the_planned_top_level_packages_exist() -> None:
    assert packages() == ALLOWED_PACKAGES


def test_only_planned_modules_exist_and_only_this_phase_is_built() -> None:
    assert modules() <= PLANNED_MODULES, "a new module needs an ADR (CLAUDE.md §1)"
    assert modules() == BUILT_IN_P1, "do not build a module before its phase (YAGNI, risk R6)"


def test_every_module_has_a_facade_and_the_expected_layers() -> None:
    for module in modules():
        root = KLARA / "modules" / module
        assert (root / "api.py").exists(), f"{module} has no facade"
        for layer in ("domain", "application", "infrastructure"):
            assert (root / layer).is_dir(), f"{module} is missing its {layer} layer"


def test_modules_that_publish_events_declare_them() -> None:
    for module in modules() - {"activity"}:
        assert (KLARA / "modules" / module / "events.py").exists()


def test_the_composition_root_is_the_only_wiring_file() -> None:
    assert (KLARA / "main.py").exists()
    for path in KLARA.rglob("*.py"):
        if path.name == "main.py" or "tests" in path.parts:
            continue
        text = path.read_text(encoding="utf-8")
        assert (
            "Settings.from_env" not in text or "config.py" in path.name or "env.py" in path.name
        ), f"{path.relative_to(ROOT)} reads configuration; only platform.config does (CLAUDE.md §4)"
