"""guilds use cases against fakes (16.4)."""

from __future__ import annotations

from typing import Any

import pytest

from klara.modules.guilds.api import GuildsFacade
from klara.modules.guilds.application.mark_left import MarkGuildLeft
from klara.modules.guilds.application.register_guild import RegisterGuild
from klara.modules.guilds.application.update_settings import UpdateSettings
from klara.modules.guilds.domain.guild import Guild, GuildStatus
from klara.modules.guilds.domain.settings import GuildSettings, SettingsOutOfDate
from klara.platform.clock import FrozenClock
from klara.platform.context import Ctx
from klara.platform.errors import NotFound
from klara.platform.observability.metrics import Metrics
from tests import fakes


class FakeGuildRepository:
    def __init__(self) -> None:
        self.stored: dict[int, Guild] = {}

    async def by_id(self, conn: Any, guild_id: int) -> Guild | None:
        return self.stored.get(guild_id)

    async def save(self, conn: Any, guild: Guild) -> None:
        self.stored[guild.guild_id] = guild


class FakeSettingsRepository:
    def __init__(self) -> None:
        self.stored: dict[int, GuildSettings] = {}
        self.notified: list[int] = []

    async def by_guild(self, conn: Any, guild_id: int) -> GuildSettings | None:
        return self.stored.get(guild_id)

    async def save(self, conn: Any, settings: GuildSettings) -> None:
        self.stored[settings.guild_id] = settings

    async def notify_changed(self, conn: Any, guild_id: int) -> None:
        self.notified.append(guild_id)


def build() -> tuple[
    GuildsFacade, FakeGuildRepository, FakeSettingsRepository, fakes.FakeUnitOfWorkFactory
]:
    clock = FrozenClock(fakes.at(0))
    unit_of_work = fakes.FakeUnitOfWorkFactory()
    guilds = FakeGuildRepository()
    settings = FakeSettingsRepository()
    facade = GuildsFacade(
        register=RegisterGuild(
            unit_of_work=unit_of_work, guilds=guilds, settings=settings, clock=clock
        ),
        mark_left=MarkGuildLeft(unit_of_work=unit_of_work, guilds=guilds, clock=clock),
        update=UpdateSettings(unit_of_work=unit_of_work, settings=settings, clock=clock),
        settings=settings,
        unit_of_work=unit_of_work,
        metrics=Metrics(),
    )
    return facade, guilds, settings, unit_of_work


async def test_registering_a_new_guild_creates_settings_and_publishes_joined() -> None:
    facade, guilds, settings, unit_of_work = build()

    dto = await facade.register_guild(guild_id=7, name="test", icon_hash="abc")

    assert dto.repeat_mode == "off"
    assert guilds.stored[7].status is GuildStatus.ACTIVE
    assert settings.stored[7].version == 1
    assert unit_of_work.types() == ["guild.joined"]


async def test_registering_a_known_guild_does_not_publish_again() -> None:
    facade, _, _, unit_of_work = build()

    await facade.register_guild(guild_id=7, name="test", icon_hash=None)
    await facade.register_guild(guild_id=7, name="renamed", icon_hash=None)

    assert unit_of_work.types() == ["guild.joined"]


async def test_leaving_and_rejoining_a_guild() -> None:
    facade, guilds, _, unit_of_work = build()
    await facade.register_guild(guild_id=7, name="test", icon_hash=None)

    await facade.mark_guild_left(7)
    assert guilds.stored[7].status is GuildStatus.LEFT
    assert unit_of_work.types() == ["guild.joined", "guild.left"]

    await facade.register_guild(guild_id=7, name="test", icon_hash=None)
    assert guilds.stored[7].status is GuildStatus.ACTIVE


async def test_leaving_an_unknown_guild_is_an_error() -> None:
    facade, _, _, _ = build()
    with pytest.raises(NotFound):
        await facade.mark_guild_left(999)


async def test_updating_settings_publishes_and_notifies() -> None:
    facade, _, settings, unit_of_work = build()
    await facade.register_guild(guild_id=7, name="test", icon_hash=None)

    dto = await facade.update_settings(
        Ctx(guild_id=7, user_id=5), guild_id=7, patch={"repeat_mode": "queue"}, expected_version=1
    )

    assert dto.repeat_mode == "queue"
    assert dto.version == 2
    assert settings.notified == [7]
    changed = [event for event in unit_of_work.events if event.type == "settings.changed"]
    assert changed[0].payload["changed"] == ["repeat_mode"]
    assert changed[0].payload["actor_id"] == 5


async def test_a_stale_dashboard_form_is_rejected() -> None:
    facade, _, _, _ = build()
    await facade.register_guild(guild_id=7, name="test", icon_hash=None)
    with pytest.raises(SettingsOutOfDate):
        await facade.update_settings(
            Ctx(guild_id=7), guild_id=7, patch={"repeat_mode": "one"}, expected_version=99
        )


async def test_settings_are_cached_and_invalidated() -> None:
    facade, _, settings, _ = build()
    await facade.register_guild(guild_id=7, name="test", icon_hash=None)

    # A change made by another process: the cache must not keep serving the old value.
    settings.stored[7] = settings.stored[7].patched(
        {"idle_timeout_s": 60}, expected_version=None, actor_id=None, at=fakes.at(1)
    )
    assert (await facade.get_settings(7)).idle_timeout_s == 300

    facade.invalidate(7)
    assert (await facade.get_settings(7)).idle_timeout_s == 60
    assert facade.cached_settings(7) is not None
    facade.invalidate()
    assert facade.cached_settings(7) is None


async def test_settings_fall_back_to_defaults_for_an_unknown_guild() -> None:
    facade, _, _, _ = build()
    assert (await facade.get_settings(123)).repeat_mode == "off"
