"""Posts the now-playing message with its buttons (07_runtime_patterns §10.3).

The message is only sent when a song starts — never edited on a timer, so a long queue
stays far below Discord's per-channel limits (08_performance §12.8).
"""

from __future__ import annotations

from uuid import UUID

import discord
import structlog

from klara.adapters.discord import presenters
from klara.adapters.discord.views.now_playing import now_playing_view

log = structlog.get_logger(module="adapters.discord")


class DiscordAnnouncer:
    def __init__(self, client: discord.Client) -> None:
        self._client = client

    async def now_playing(
        self,
        guild_id: int,
        *,
        channel_id: int | None,
        play_id: UUID,
        title: str,
        artist: str,
        duration_ms: int | None,
        requested_by: int | None,
    ) -> None:
        if channel_id is None:
            return
        channel = self._client.get_channel(channel_id)
        if not isinstance(channel, discord.abc.Messageable):
            log.info("announce_skipped", guild_id=guild_id, channel_id=channel_id)
            return
        embed = presenters.started_embed(
            title=title, artist=artist, duration_ms=duration_ms, requested_by=requested_by
        )
        await channel.send(embed=embed, view=now_playing_view(play_id))
