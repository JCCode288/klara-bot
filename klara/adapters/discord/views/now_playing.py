"""Now-playing buttons (07_runtime_patterns §10.3).

`custom_id = "np:<action>:<play_id>"` through `DynamicItem`, so the buttons keep working
after a restart. P1 wires ⏭ only; ❤️ 👎 ➕ arrive with history and library in P2/P3.
"""

from __future__ import annotations

import re
from typing import TYPE_CHECKING, Any
from uuid import UUID

import discord

from klara.adapters.discord import presenters
from klara.platform.context import Ctx

if TYPE_CHECKING:
    from klara.adapters.discord.client import KlaraClient

_TEMPLATE = re.compile(r"np:skip:(?P<play_id>[0-9a-fA-F-]{36})")


class SkipButton(discord.ui.DynamicItem[discord.ui.Button[Any]], template=_TEMPLATE):
    def __init__(self, play_id: UUID) -> None:
        self.play_id = play_id
        super().__init__(
            discord.ui.Button(
                label="Skip",
                emoji="⏭",
                style=discord.ButtonStyle.secondary,
                custom_id=f"np:skip:{play_id}",
            )
        )

    @classmethod
    async def from_custom_id(
        cls,
        interaction: discord.Interaction,
        item: discord.ui.Item[Any],
        match: re.Match[str],
        /,
    ) -> SkipButton:
        return cls(UUID(match["play_id"]))

    async def callback(self, interaction: discord.Interaction) -> None:
        await interaction.response.defer(ephemeral=True, thinking=True)
        client: KlaraClient = interaction.client  # type: ignore[assignment]
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.edit_original_response(content="Use this in a server.")
            return
        result = await client.playback.skip(
            Ctx(guild_id=guild_id, user_id=interaction.user.id),
            actor_in_voice=client.actor_in_voice(interaction),
        )
        await interaction.edit_original_response(
            content=presenters.control_text(result, done="Skipped")
        )


def now_playing_view(play_id: UUID) -> discord.ui.View:
    view = discord.ui.View(timeout=None)
    view.add_item(SkipButton(play_id))
    return view
