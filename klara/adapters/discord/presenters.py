"""Wording lives here. The actor answers with codes; this file turns them into messages
and embeds (CLAUDE.md §2.8 — adapters hold no rules).
"""

from __future__ import annotations

import discord

from klara.modules.playback.api import (
    ControlResult,
    DuplicateView,
    NowPlayingView,
    PlaybackSnapshot,
    PlayResult,
    QueuedItemView,
    Refusal,
)
from klara.platform.errors import DomainError, KlaraError

COLOUR = discord.Colour.from_rgb(126, 87, 194)

_REFUSALS = {
    "join_voice": "Join a voice channel first.",
    "cannot_join": "I could not join that voice channel.",
    "not_now": "I can't do that right now.",
    "no_permission": "You need to be in my voice channel to control playback.",
    "nothing_playing": "Nothing is playing.",
    "queue_empty": "The queue is empty.",
    "not_in_queue": "There is no song at that position.",
    "not_current_play": "That song is no longer playing.",
    "nothing_resolved": "I could not find anything for that.",
    "resolve_failed": "That source did not give me a usable track.",
    "source_unavailable": "That source is temporarily unavailable — try again shortly.",
    "temporarily_unavailable": "Storage is temporarily unavailable; the current music keeps playing.",
    "unsupported": "That command is not supported yet.",
}

_STATE_LABELS = {
    "idle": "not in voice",
    "connecting": "joining",
    "ready": "connected",
    "buffering": "loading the next song",
    "playing": "playing",
    "paused": "paused",
    "reconnecting": "reconnecting",
    "disconnecting": "leaving",
}


def refusal_text(refusal: Refusal) -> str:
    base = _REFUSALS.get(refusal.code, "I can't do that right now.")
    if refusal.code == "not_now" and refusal.detail:
        return f"{base} (I'm {_STATE_LABELS.get(refusal.detail, refusal.detail)}.)"
    return base


def error_text(error: BaseException) -> str:
    if isinstance(error, DomainError):
        return str(error)
    if isinstance(error, KlaraError):
        return "Something went wrong on my side. Please try again."
    return "Unexpected error. Please try again."


def duplicate_text(duplicate: DuplicateView) -> str:
    if duplicate.now_playing:
        return f"♪ **{duplicate.item.title}** is playing right now."
    position = duplicate.item.position
    where = "next up" if position <= 1 else f"#{position} in the queue"
    return f"**{duplicate.item.title}** is already {where}."


def play_text(result: PlayResult) -> str:
    if result.refusal is not None:
        return refusal_text(result.refusal)
    if result.duplicate is not None:
        return duplicate_text(result.duplicate)
    if not result.queued:
        return "Nothing was added."
    first = result.queued[0]
    if result.collection_title and len(result.queued) > 1:
        return f"Added **{len(result.queued)}** songs from *{result.collection_title}*."
    if result.started:
        return f"Playing **{first.title}**."
    return f"Added **{first.title}** at position {first.position}."


def control_text(result: ControlResult, *, done: str) -> str:
    if result.refusal is not None:
        return refusal_text(result.refusal)
    if result.title:
        return f"{done} **{result.title}**."
    if result.detail:
        return f"{done} {result.detail}."
    return f"{done}."


def duration(ms: int | None) -> str:
    if not ms:
        return "live"
    total = ms // 1000
    hours, remainder = divmod(total, 3600)
    minutes, seconds = divmod(remainder, 60)
    if hours:
        return f"{hours:02}:{minutes:02}:{seconds:02}"
    return f"{minutes:02}:{seconds:02}"


def started_embed(
    *, title: str, artist: str, duration_ms: int | None, requested_by: int | None
) -> discord.Embed:
    embed = discord.Embed(title=title, description=artist or None, colour=COLOUR)
    embed.add_field(name="Length", value=duration(duration_ms), inline=True)
    if requested_by:
        embed.add_field(name="Requested by", value=f"<@{requested_by}>", inline=True)
    return embed


def now_playing_embed(now: NowPlayingView) -> discord.Embed:
    embed = discord.Embed(
        title=now.title,
        description=now.artist or None,
        colour=COLOUR,
    )
    embed.add_field(
        name="Position",
        value=f"{duration(now.position_ms)} / {duration(now.duration_ms)}",
        inline=True,
    )
    embed.add_field(name="State", value="paused" if now.paused else "playing", inline=True)
    if now.requested_by:
        embed.add_field(name="Requested by", value=f"<@{now.requested_by}>", inline=True)
    return embed


def queue_embed(snapshot: PlaybackSnapshot, *, limit: int = 20) -> discord.Embed:
    embed = discord.Embed(title="Queue", colour=COLOUR)
    if snapshot.now_playing is not None:
        current = snapshot.now_playing
        embed.add_field(
            name="Now playing",
            value=f"**{current.title}** ({duration(current.duration_ms)})",
            inline=False,
        )
    if snapshot.upcoming:
        embed.add_field(
            name="Up next", value=_upcoming_lines(snapshot.upcoming, limit), inline=False
        )
    elif snapshot.now_playing is None:
        embed.description = "The queue is empty."
    embed.set_footer(text=f"{snapshot.size} in queue · repeat {snapshot.repeat_mode}")
    return embed


def _upcoming_lines(items: tuple[QueuedItemView, ...], limit: int) -> str:
    lines = [
        f"{index}. {item.title} ({duration(item.duration_ms)})"
        for index, item in enumerate(items[:limit], start=1)
    ]
    if len(items) > limit:
        lines.append(f"… and {len(items) - limit} more")
    return "\n".join(lines)
