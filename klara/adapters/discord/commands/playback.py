"""Slash commands.

Every command defers first and edits its reply afterwards: Discord gives an interaction
3 seconds, and a cold resolve takes longer (03_context §3.3, 07_runtime_patterns §10.1).
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

import discord
import structlog
from discord import app_commands

from klara.adapters.discord import presenters
from klara.adapters.discord.views.duplicate import duplicate_view
from klara.modules.playback.api import ControlResult, PlayResult
from klara.platform.context import Ctx
from klara.platform.errors import DomainError

if TYPE_CHECKING:
    from klara.adapters.discord.client import KlaraClient

log = structlog.get_logger(module="adapters.discord")


def register_playback_commands(tree: app_commands.CommandTree, client: KlaraClient) -> None:
    @tree.command(name="play", description="Play a song or add it to the queue")
    @app_commands.describe(query="Search words or a link", next="Put it next instead of last")
    async def play(interaction: discord.Interaction, query: str, next: bool = False) -> None:
        await _run(
            interaction,
            lambda ctx: client.playback.play(
                ctx,
                query,
                channel_id=client.voice_channel_id(interaction),
                actor_in_voice=client.actor_in_voice(interaction),
                text_channel_id=interaction.channel_id,
                mode="next" if next else "append",
            ),
            render=presenters.play_text,
            view_for=_duplicate_buttons,
        )

    @tree.command(name="skip", description="Skip the current song")
    async def skip(interaction: discord.Interaction) -> None:
        await _control(interaction, client, "skip", done="Skipped")

    @tree.command(name="pause", description="Pause playback")
    async def pause(interaction: discord.Interaction) -> None:
        await _control(interaction, client, "pause", done="Paused")

    @tree.command(name="resume", description="Resume playback")
    async def resume(interaction: discord.Interaction) -> None:
        await _control(interaction, client, "resume", done="Resumed")

    @tree.command(name="stop", description="Stop playback and clear the queue")
    async def stop(interaction: discord.Interaction) -> None:
        await _control(interaction, client, "stop", done="Stopped and cleared the queue")

    @tree.command(name="join", description="Join your voice channel")
    async def join(interaction: discord.Interaction) -> None:
        await _run(
            interaction,
            lambda ctx: client.playback.join(
                ctx,
                channel_id=client.voice_channel_id(interaction),
                actor_in_voice=client.actor_in_voice(interaction),
            ),
            render=lambda result: presenters.control_text(result, done="Joined your channel"),
        )

    @tree.command(name="leave", description="Leave the voice channel")
    async def leave(interaction: discord.Interaction) -> None:
        await _control(interaction, client, "leave", done="Left the voice channel")

    @tree.command(name="queue", description="Show the queue")
    async def queue(interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.edit_original_response(content="Use this in a server.")
            return
        snapshot = await client.playback.snapshot(guild_id)
        await interaction.edit_original_response(embed=presenters.queue_embed(snapshot))

    @tree.command(name="nowplaying", description="Show what is playing")
    async def nowplaying(interaction: discord.Interaction) -> None:
        await interaction.response.defer(thinking=True)
        guild_id = interaction.guild_id
        if guild_id is None:
            await interaction.edit_original_response(content="Use this in a server.")
            return
        snapshot = await client.playback.snapshot(guild_id)
        if snapshot.now_playing is None:
            await interaction.edit_original_response(content="Nothing is playing.")
            return
        await interaction.edit_original_response(
            embed=presenters.now_playing_embed(snapshot.now_playing)
        )

    @tree.command(name="remove", description="Remove a song from the queue")
    @app_commands.describe(position="Position in the queue, as shown by /queue")
    async def remove(
        interaction: discord.Interaction, position: app_commands.Range[int, 1]
    ) -> None:
        await _run(
            interaction,
            lambda ctx: client.playback.remove(
                ctx,
                position=position - 1,
                actor_in_voice=client.actor_in_voice(interaction),
            ),
            render=lambda result: presenters.control_text(result, done="Removed"),
        )

    @tree.command(name="repeat", description="Set the repeat mode for this server")
    @app_commands.choices(
        mode=[
            app_commands.Choice(name="off", value="off"),
            app_commands.Choice(name="one song", value="one"),
            app_commands.Choice(name="whole queue", value="queue"),
        ]
    )
    async def repeat(interaction: discord.Interaction, mode: app_commands.Choice[str]) -> None:
        await _run(
            interaction,
            lambda ctx: client.playback.set_repeat(
                ctx, mode=mode.value, actor_in_voice=client.actor_in_voice(interaction)
            ),
            render=lambda result: presenters.control_text(result, done="Repeat is now"),
        )


async def _control(
    interaction: discord.Interaction, client: KlaraClient, action: str, *, done: str
) -> None:
    def call(ctx: Ctx) -> Awaitable[ControlResult]:
        command = getattr(client.playback, action)
        return command(ctx, actor_in_voice=client.actor_in_voice(interaction))

    await _run(interaction, call, render=lambda result: presenters.control_text(result, done=done))


def _duplicate_buttons(result: PlayResult) -> discord.ui.View | None:
    return duplicate_view(result.duplicate) if result.duplicate is not None else None


async def _run[T](
    interaction: discord.Interaction,
    call: Callable[[Ctx], Awaitable[T]],
    *,
    render: Callable[[T], str],
    view_for: Callable[[T], discord.ui.View | None] | None = None,
) -> None:
    await interaction.response.defer(thinking=True)
    if interaction.guild_id is None:
        await interaction.edit_original_response(content="Use this in a server.")
        return
    ctx = Ctx(guild_id=interaction.guild_id, user_id=interaction.user.id)
    try:
        result = await call(ctx)
    except DomainError as exc:
        await interaction.edit_original_response(content=presenters.error_text(exc))
        return
    except Exception as exc:  # noqa: BLE001 - the user always gets an answer
        log.error(
            "command_error",
            command=interaction.command.name if interaction.command else None,
            guild_id=interaction.guild_id,
            correlation_id=str(ctx.correlation_id),
            error=str(exc),
        )
        await interaction.edit_original_response(content=presenters.error_text(exc))
        return
    view = view_for(result) if view_for is not None else None
    if view is None:
        await interaction.edit_original_response(content=render(result))
        return
    await interaction.edit_original_response(content=render(result), view=view)
