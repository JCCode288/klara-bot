"""Owns the actor per guild: creation, the idle tick, and shutdown.

One actor per guild is the invariant that keeps a guild's queue single-writer
(03_modules §18, 04_player §7.5).
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

import structlog

from klara.modules.playback.application.actor import commands as cmd
from klara.modules.playback.application.actor.guild_player import GuildPlayer
from klara.platform.context import Ctx

log = structlog.get_logger(module="playback")

PlayerFactory = Callable[[int], GuildPlayer]


class PlayerSupervisor:
    def __init__(self, *, factory: PlayerFactory, idle_tick_s: float = 30.0) -> None:
        self._factory = factory
        self._idle_tick_s = idle_tick_s
        self._players: dict[int, GuildPlayer] = {}
        self._tasks: dict[int, asyncio.Task[None]] = {}

    def get(self, guild_id: int) -> GuildPlayer:
        player = self._players.get(guild_id)
        if player is None:
            player = self._factory(guild_id)
            self._players[guild_id] = player
            self._tasks[guild_id] = asyncio.create_task(
                self._supervise(player), name=f"player-{guild_id}"
            )
        return player

    def existing(self, guild_id: int) -> GuildPlayer | None:
        return self._players.get(guild_id)

    @property
    def active_guilds(self) -> tuple[int, ...]:
        return tuple(self._players)

    async def _supervise(self, player: GuildPlayer) -> None:
        try:
            await player.run()
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - an actor crash must be visible, not silent
            log.error("player_crashed", guild_id=player.guild_id, error=str(exc))
        finally:
            self._players.pop(player.guild_id, None)
            self._tasks.pop(player.guild_id, None)

    async def run_idle_ticks(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                await asyncio.wait_for(stop.wait(), timeout=self._idle_tick_s)
                return
            except TimeoutError:
                pass
            for guild_id in self.active_guilds:
                player = self._players.get(guild_id)
                if player is None:
                    continue
                player.submit(cmd.IdleTick(ctx=Ctx(guild_id=guild_id)))

    async def shutdown(self) -> None:
        for guild_id, player in list(self._players.items()):
            try:
                await asyncio.wait_for(
                    player.submit(cmd.Shutdown(ctx=Ctx(guild_id=guild_id))), timeout=10
                )
            except (TimeoutError, asyncio.CancelledError):
                log.warning("player_shutdown_timeout", guild_id=guild_id)
        for task in list(self._tasks.values()):
            task.cancel()
        self._players.clear()
        self._tasks.clear()
