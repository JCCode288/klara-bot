"""Buttons offered when a song is already queued (ADR 018).

`custom_id = "dup:<action>:<item_id>"` through `DynamicItem`, so the buttons keep working
after a restart, like the now-playing ones.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any
from uuid import UUID

import discord

from klara.adapters.discord import presenters
from klara.modules.playback.api import DuplicateView
from klara.platform.context import Ctx

if TYPE_CHECKING:
    from klara.adapters.discord.client import KlaraClient

_NEXT_TEMPLATE = re.compile(r"dup:next:(?P<item_id>[0-9a-fA-F-]{36})")
_NOW_TEMPLATE = re.compile(r"dup:now:(?P<item_id>[0-9a-fA-F-]{36})")


async def _promote(
    interaction: discord.Interaction, item_id: UUID, *, immediate: bool, done: str
) -> None:
    await interaction.response.defer(ephemeral=True, thinking=True)
    client: KlaraClient = interaction.client  # type: ignore[assignment]
    guild_id = interaction.guild_id
    if guild_id is None:
        await interaction.edit_original_response(content="Use this in a server.")
        return
    result = await client.playback.promote(
        Ctx(guild_id=guild_id, user_id=interaction.user.id),
        item_id=item_id,
        immediate=immediate,
        actor_in_voice=client.actor_in_voice(interaction),
    )
    await interaction.edit_original_response(content=presenters.control_text(result, done=done))


class MoveToNextButton(discord.ui.DynamicItem[discord.ui.Button[Any]], template=_NEXT_TEMPLATE):
    def __init__(self, item_id: UUID) -> None:
        self.item_id = item_id
        super().__init__(
            discord.ui.Button(
                label="Move to next",
                emoji="⬆",
                style=discord.ButtonStyle.secondary,
                custom_id=f"dup:next:{item_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Item[Any],
        match: re.Match[str],
        /,
    ) -> MoveToNextButton:
        return cls(UUID(match["item_id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await _promote(interaction, self.item_id, immediate=False, done="Moved to next:")


class PlayNowButton(discord.ui.DynamicItem[discord.ui.Button[Any]], template=_NOW_TEMPLATE):
    def __init__(self, item_id: UUID) -> None:
        self.item_id = item_id
        super().__init__(
            discord.ui.Button(
                label="Play now",
                emoji="▶",
                style=discord.ButtonStyle.primary,
                custom_id=f"dup:now:{item_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Item[Any],
        match: re.Match[str],
        /,
    ) -> PlayNowButton:
        return cls(UUID(match["item_id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await _promote(interaction, self.item_id, immediate=True, done="Playing")


def duplicate_view(duplicate: DuplicateView) -> discord.ui.View | None:
    """No buttons for the song already on air, and none when there is nothing to reorder."""
    if duplicate.now_playing or not duplicate.can_move:
        return None
    view = discord.ui.View(timeout=None)
    view.add_item(MoveToNextButton(duplicate.item.item_id))
    view.add_item(PlayNowButton(duplicate.item.item_id))
    return view
