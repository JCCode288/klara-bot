"""Settings: optimistic locking and validation (05_data §8.3, 06_states §9.9)."""

from __future__ import annotations

import pytest

from klara.modules.guilds.domain.guild import Guild, GuildStatus
from klara.modules.guilds.domain.settings import (
    ControlPolicy,
    GuildSettings,
    InvalidSetting,
    RepeatMode,
    SettingsOutOfDate,
    UnknownSetting,
)
from klara.platform.errors import IllegalTransition
from tests.fakes import at


def test_defaults_match_the_specification() -> None:
    settings = GuildSettings.defaults(1)
    assert settings.repeat_mode is RepeatMode.OFF
    assert settings.control_policy is ControlPolicy.ANYONE
    assert settings.idle_timeout_s == 300
    assert settings.vote_skip_pct == 50
    assert settings.version == 1


def test_patch_bumps_the_version_and_records_the_actor() -> None:
    settings = GuildSettings.defaults(1)
    updated = settings.patched({"repeat_mode": "queue"}, expected_version=1, actor_id=42, at=at(0))
    assert updated.repeat_mode is RepeatMode.QUEUE
    assert updated.version == 2
    assert updated.updated_by == 42
    assert settings.repeat_mode is RepeatMode.OFF  # the original is frozen


def test_a_stale_version_is_rejected() -> None:
    settings = GuildSettings.defaults(1)
    with pytest.raises(SettingsOutOfDate):
        settings.patched({"repeat_mode": "one"}, expected_version=7, actor_id=1, at=at(0))


def test_unknown_keys_and_out_of_range_values_are_rejected() -> None:
    settings = GuildSettings.defaults(1)
    with pytest.raises(UnknownSetting):
        settings.patched({"volume": 11}, expected_version=None, actor_id=1, at=at(0))
    with pytest.raises(InvalidSetting):
        settings.patched({"idle_timeout_s": 5}, expected_version=None, actor_id=1, at=at(0))
    with pytest.raises(InvalidSetting):
        settings.patched({"vote_skip_pct": 0}, expected_version=None, actor_id=1, at=at(0))


def test_guild_lifecycle() -> None:
    guild = Guild(guild_id=1, name="g", icon_hash=None, status=GuildStatus.ACTIVE, joined_at=at(0))
    guild.mark_left(at=at(10))
    assert guild.status is GuildStatus.LEFT
    with pytest.raises(IllegalTransition):
        guild.mark_left(at=at(20))
    guild.rejoin(name="g2", icon_hash="h", at=at(30))
    assert guild.status is GuildStatus.ACTIVE
    assert guild.joined_at == at(30)
    assert guild.left_at is None


def test_a_purged_guild_cannot_rejoin() -> None:
    guild = Guild(guild_id=1, name="g", icon_hash=None, status=GuildStatus.PURGED, joined_at=at(0))
    with pytest.raises(IllegalTransition):
        guild.rejoin(name="g", icon_hash=None, at=at(1))
