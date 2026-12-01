"""Shared fixtures: a player actor wired entirely to fakes, plus a Postgres gate."""

from __future__ import annotations

import asyncio
import contextlib
import os
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from klara.modules.playback.application.actor import commands as cmd
from klara.modules.playback.application.actor.guild_player import GuildPlayer
from klara.modules.playback.application.begin_play import BeginPlay
from klara.modules.playback.application.close_session import CloseVoiceSession
from klara.modules.playback.application.edit_queue import EditQueue
from klara.modules.playback.application.end_play import EndPlay
from klara.modules.playback.application.enqueue_tracks import EnqueueTracks
from klara.modules.playback.application.open_session import OpenVoiceSession
from klara.modules.playback.application.record_reaction import RecordReaction
from klara.modules.playback.application.restore_queue import RestoreQueue
from klara.modules.playback.application.update_now_playing import UpdateNowPlaying
from klara.platform.clock import FrozenClock
from klara.platform.config import PlaybackSettings
from klara.platform.db.write_session import WriteSessionFactory
from klara.platform.observability.metrics import Metrics
from klara.platform.outbox.file_outbox import FileOutbox
from tests import fakes

GUILD_ID = 424242
VOICE_CHANNEL_ID = 7777
TEXT_CHANNEL_ID = 8888


@dataclass
class PlayerHarness:
    player: GuildPlayer
    clock: FrozenClock
    engine: fakes.FakeAudioEngine
    catalog: fakes.FakeCatalogGateway
    settings: fakes.FakeSettingsGateway
    queues: fakes.FakeQueueRepository
    now_playing: fakes.FakeNowPlayingRepository
    sessions: fakes.FakeVoiceSessionRepository
    announcer: fakes.FakeAnnouncer
    unit_of_work: fakes.FakeUnitOfWorkFactory
    outbox: FileOutbox
    task: asyncio.Task[None]

    async def send(self, command: cmd.PlayerCommand) -> object:
        return await asyncio.wait_for(self.player.submit(command), timeout=5)

    async def settle(self) -> None:
        """Let the actor drain internal commands (track ends, voice updates)."""
        for _ in range(10):
            await asyncio.sleep(0)

    async def wait_until(self, predicate: Callable[[], bool], *, timeout: float = 2.0) -> None:
        """Some work finishes off the loop (the outbox fsyncs in a thread)."""
        deadline = asyncio.get_running_loop().time() + timeout
        while asyncio.get_running_loop().time() < deadline:
            if predicate():
                return
            await asyncio.sleep(0.01)
        raise AssertionError("condition was never met")

    def advance(self, seconds: float) -> None:
        self.clock.advance(seconds)

    def event_types(self) -> list[str]:
        return self.unit_of_work.types()


@pytest.fixture
async def harness(tmp_path: Path) -> AsyncIterator[PlayerHarness]:
    clock = FrozenClock(fakes.at(0))
    metrics = Metrics()
    unit_of_work = fakes.FakeUnitOfWorkFactory()
    outbox = FileOutbox(tmp_path / "outbox")
    write_session = WriteSessionFactory(unit_of_work=unit_of_work, outbox=outbox)

    engine = fakes.FakeAudioEngine()
    catalog = fakes.FakeCatalogGateway()
    settings_gateway = fakes.FakeSettingsGateway()
    queues = fakes.FakeQueueRepository()
    now_playing = fakes.FakeNowPlayingRepository()
    sessions = fakes.FakeVoiceSessionRepository()
    announcer = fakes.FakeAnnouncer()

    player = GuildPlayer(
        guild_id=GUILD_ID,
        engine=engine,
        catalog=catalog,
        settings=settings_gateway,
        clock=clock,
        config=PlaybackSettings(
            idle_timeout_s=300, max_queue_items=50, prefetch_enabled=False, min_exposure_ms=1000
        ),
        enqueue_tracks=EnqueueTracks(write_session=write_session, queues=queues, clock=clock),
        edit_queue=EditQueue(write_session=write_session, queues=queues, clock=clock),
        begin_play=BeginPlay(
            write_session=write_session,
            now_playing=now_playing,
            queues=queues,
            clock=clock,
            instance="test",
        ),
        end_play=EndPlay(
            write_session=write_session, now_playing=now_playing, queues=queues, clock=clock
        ),
        update_now_playing=UpdateNowPlaying(
            write_session=write_session, now_playing=now_playing, clock=clock, instance="test"
        ),
        open_session=OpenVoiceSession(write_session=write_session, sessions=sessions, clock=clock),
        close_session=CloseVoiceSession(
            write_session=write_session,
            sessions=sessions,
            now_playing=now_playing,
            clock=clock,
        ),
        record_reaction=RecordReaction(write_session=write_session, clock=clock),
        restore_queue=RestoreQueue(unit_of_work=unit_of_work, queues=queues, catalog=catalog),
        announcer=announcer,
        metrics=metrics,
    )
    task = asyncio.create_task(player.run())
    harness = PlayerHarness(
        player=player,
        clock=clock,
        engine=engine,
        catalog=catalog,
        settings=settings_gateway,
        queues=queues,
        now_playing=now_playing,
        sessions=sessions,
        announcer=announcer,
        unit_of_work=unit_of_work,
        outbox=outbox,
        task=task,
    )
    try:
        yield harness
    finally:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError, Exception):
            await task


@pytest.fixture(scope="session")
def postgres_dsn() -> str:
    dsn = os.getenv("KLARA_TEST_DSN")
    if not dsn:
        pytest.skip("set KLARA_TEST_DSN to run integration tests")
    return dsn
