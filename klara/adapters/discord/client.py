"""The gateway client.

Intents are `guilds` + `voice_states` only — no privileged intents, no message content
(09_security_ops §13). Slash commands only.
"""

from __future__ import annotations

import discord
import structlog
from discord import app_commands

from klara.adapters.discord.audio import LocalFfmpegEngine
from klara.adapters.discord.commands.playback import register_playback_commands
from klara.adapters.discord.views.duplicate import MoveToNextButton, PlayNowButton
from klara.adapters.discord.views.now_playing import SkipButton
from klara.modules.guilds.api import GuildsFacade
from klara.modules.playback.api import PlaybackFacade
from klara.platform.config import Settings

log = structlog.get_logger(module="adapters.discord")


def klara_intents() -> discord.Intents:
    intents = discord.Intents.none()
    intents.guilds = True
    intents.voice_states = True
    return intents


class KlaraClient(discord.Client):
    def __init__(
        self,
        *,
        settings: Settings,
        playback: PlaybackFacade,
        guilds: GuildsFacade,
        engine: LocalFfmpegEngine,
    ) -> None:
        if settings.discord.shard_count > 1:
            super().__init__(
                intents=klara_intents(),
                shard_id=settings.discord.shard_id,
                shard_count=settings.discord.shard_count,
            )
        else:
            super().__init__(intents=klara_intents())
        self._settings = settings
        self.playback = playback
        self.guilds_facade = guilds
        self.engine = engine
        self.tree = app_commands.CommandTree(self)

    async def setup_hook(self) -> None:
        register_playback_commands(self.tree, self)
        self.add_dynamic_items(SkipButton, MoveToNextButton, PlayNowButton)
        dev_guild = self._settings.discord.dev_guild_id
        if dev_guild:
            guild = discord.Object(id=dev_guild)
            self.tree.copy_global_to(guild=guild)
            await self.tree.sync(guild=guild)
            log.info("commands_synced", scope="guild", guild_id=dev_guild)
        else:
            await self.tree.sync()
            log.info("commands_synced", scope="global")

    async def on_ready(self) -> None:
        user = self.user
        log.info(
            "bot_ready",
            user=user.name if user else None,
            shard=self._settings.discord.shard_id,
            guilds=len(self.guilds),
        )
        for guild in self.guilds:
            await self._register_guild(guild)

    async def on_guild_join(self, guild: discord.Guild) -> None:
        await self._register_guild(guild)

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        await self.guilds_facade.mark_guild_left(guild.id)

    async def on_voice_state_update(
        self,
        member: discord.Member,
        before: discord.VoiceState,
        after: discord.VoiceState,
    ) -> None:
        guild_id = member.guild.id
        if self.user is not None and member.id == self.user.id:
            self.playback.notify_voice_update(
                guild_id,
                user_id=member.id,
                present=after.channel is not None,
                deafened=False,
                channel_id=after.channel.id if after.channel else None,
                bot_disconnected=after.channel is None,
            )
            return
        if member.bot:
            return
        our_channel = self.engine.channel_id(guild_id)
        if our_channel is None:
            return
        in_our_channel = after.channel is not None and after.channel.id == our_channel
        self.playback.notify_voice_update(
            guild_id,
            user_id=member.id,
            present=in_our_channel,
            deafened=bool(after.deaf or after.self_deaf),
            channel_id=after.channel.id if after.channel else None,
        )

    # ---------------------------------------------------------------- helpers

    def voice_channel_id(self, interaction: discord.Interaction) -> int | None:
        member = interaction.user
        if isinstance(member, discord.Member) and member.voice and member.voice.channel:
            return member.voice.channel.id
        return None

    def actor_in_voice(self, interaction: discord.Interaction) -> bool:
        """True when the user shares my voice channel, or I am not in one yet."""
        if interaction.guild_id is None:
            return False
        mine = self.engine.channel_id(interaction.guild_id)
        theirs = self.voice_channel_id(interaction)
        return mine is None or mine == theirs

    async def _register_guild(self, guild: discord.Guild) -> None:
        try:
            await self.guilds_facade.register_guild(
                guild_id=guild.id, name=guild.name, icon_hash=guild.icon.key if guild.icon else None
            )
        except Exception as exc:  # noqa: BLE001 - a guild we cannot register still works
            log.warning("guild_register_failed", guild_id=guild.id, error=str(exc))
