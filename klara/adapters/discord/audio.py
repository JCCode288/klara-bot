"""LocalFfmpegEngine — the AudioEngine port over discord.py voice (04_player §7.5).

Opus sources are passed through unencoded via `FFmpegOpusAudio.from_probe`; this is the
only place in Klara that touches a voice client.
"""

from __future__ import annotations

import asyncio
import shlex
from collections.abc import Callable, Mapping

import discord
import structlog

from klara.modules.playback.api import StreamSpec

log = structlog.get_logger(module="adapters.discord.audio")

_BEFORE_OPTIONS = "-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5"
_OPTIONS = "-vn"


class LocalFfmpegEngine:
    def __init__(
        self,
        client_provider: Callable[[], discord.Client],
        *,
        executable: str = "ffmpeg",
        probe_method: str = "native",
    ) -> None:
        # A provider, not the client itself: the client needs the playback facade, which
        # needs the actors, which need this engine.
        self._client_provider = client_provider
        self._executable = executable
        self._probe_method = probe_method

    @property
    def _client(self) -> discord.Client:
        return self._client_provider()

    # ---------------------------------------------------------------- lifecycle

    async def connect(self, guild_id: int, channel_id: int) -> None:
        channel = self._client.get_channel(channel_id)
        if channel is None:
            channel = await self._client.fetch_channel(channel_id)
        if not isinstance(channel, discord.VoiceChannel | discord.StageChannel):
            raise RuntimeError(f"channel {channel_id} is not a voice channel")
        voice = self._voice(guild_id)
        if voice is not None and voice.is_connected():
            await voice.move_to(channel)
            return
        await channel.connect(self_deaf=True, reconnect=True)
        await self._await_encryption(guild_id)

    async def _await_encryption(self, guild_id: int, timeout_s: float = 10.0) -> bool:
        """Hold until the DAVE session can encrypt, when the channel negotiated E2EE.

        discord.py sends plain Opus while the MLS session is not ready, and a channel that
        requires DAVE (close code 4017) drops those frames without telling anyone, so the
        first song plays to nobody (ADR 017).
        """
        voice = self._voice(guild_id)
        connection = getattr(voice, "_connection", None)  # noqa: SLF001 - no public accessor
        if connection is None or not getattr(connection, "dave_protocol_version", 0):
            return True
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout_s
        while loop.time() < deadline:
            if getattr(connection, "can_encrypt", False):
                return True
            await asyncio.sleep(0.1)
        log.warning(
            "e2ee_session_not_ready",
            guild_id=guild_id,
            timeout_s=timeout_s,
            **_session_state(getattr(connection, "dave_session", None)),
        )
        return False

    async def disconnect(self, guild_id: int) -> None:
        voice = self._voice(guild_id)
        if voice is not None:
            await voice.disconnect(force=True)

    # ---------------------------------------------------------------- playback

    async def play(
        self,
        guild_id: int,
        stream: StreamSpec,
        on_end: Callable[[Exception | None], None],
    ) -> None:
        voice = self._voice(guild_id)
        if voice is None or not voice.is_connected():
            raise RuntimeError("not connected to voice")
        source = await discord.FFmpegOpusAudio.from_probe(
            stream.url,
            method=self._probe_method,
            executable=self._executable,
            before_options=_before_options(stream.headers),
            options=_OPTIONS,
        )
        if voice.is_playing() or voice.is_paused():
            voice.stop()
            await asyncio.sleep(0)  # let the previous after-callback fire first
        voice.play(source, after=on_end)
        log.info(
            "audio_started",
            guild_id=guild_id,
            opus=stream.is_opus,
            live=stream.is_live,
            mode=getattr(voice, "mode", None),
            e2ee=_end_to_end_encrypted(voice),
        )

    async def stop(self, guild_id: int) -> None:
        voice = self._voice(guild_id)
        if voice is not None and (voice.is_playing() or voice.is_paused()):
            voice.stop()

    def pause(self, guild_id: int) -> bool:
        voice = self._voice(guild_id)
        if voice is not None and voice.is_playing():
            voice.pause()
            return True
        return False

    def resume(self, guild_id: int) -> bool:
        voice = self._voice(guild_id)
        if voice is not None and voice.is_paused():
            voice.resume()
            return True
        return False

    # ---------------------------------------------------------------- queries

    def is_connected(self, guild_id: int) -> bool:
        voice = self._voice(guild_id)
        return bool(voice and voice.is_connected())

    def channel_id(self, guild_id: int) -> int | None:
        voice = self._voice(guild_id)
        return voice.channel.id if voice and voice.channel else None

    def listeners(self, guild_id: int) -> frozenset[int]:
        voice = self._voice(guild_id)
        if voice is None or voice.channel is None:
            return frozenset()
        return frozenset(
            member.id
            for member in voice.channel.members
            if not member.bot
            and not (member.voice and (member.voice.deaf or member.voice.self_deaf))
        )

    def _voice(self, guild_id: int) -> discord.VoiceClient | None:
        guild = self._client.get_guild(guild_id)
        voice = guild.voice_client if guild else None
        return voice if isinstance(voice, discord.VoiceClient) else None


def _session_state(session: object) -> dict[str, object]:
    """What davey thinks of its own MLS session, for the warning above."""
    if session is None:
        return {"session": None}
    try:
        members = len(session.get_user_ids())  # type: ignore[attr-defined]
    except Exception:  # noqa: BLE001 - diagnostics must not raise
        members = -1
    return {
        "ready": getattr(session, "ready", None),
        "session_can_encrypt": getattr(session, "can_encrypt", None),
        "epoch": getattr(session, "epoch", None),
        "status": str(getattr(session, "status", None)),
        "members": members,
    }


def _end_to_end_encrypted(voice: discord.VoiceClient) -> bool:
    """Whether frames leave DAVE-encrypted.

    discord.py sends plain Opus when the MLS session is not ready even though the channel
    negotiated E2EE, and clients then drop the audio without an error anywhere, so this
    belongs in the log. There is no public accessor for it.
    """
    connection = getattr(voice, "_connection", None)  # noqa: SLF001
    return bool(getattr(connection, "can_encrypt", False))


def _before_options(headers: Mapping[str, str]) -> str:
    if not headers:
        return _BEFORE_OPTIONS
    joined = "".join(f"{key}: {value}\r\n" for key, value in headers.items())
    return f"{_BEFORE_OPTIONS} -headers {shlex.quote(joined)}"
