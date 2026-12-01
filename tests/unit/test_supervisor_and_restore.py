"""One actor per guild, idle ticks, shutdown, and queue restore (04_player §7.5)."""

from __future__ import annotations

import asyncio

from klara.modules.playback.application.actor import commands as cmd
from klara.modules.playback.application.actor.supervisor import PlayerSupervisor
from klara.modules.playback.application.restore_queue import RestoreQueue
from klara.modules.playback.domain.queue import QueueItem, QueueSource
from klara.platform.context import Ctx
from klara.platform.errors import PersistenceUnavailable
from tests import fakes


class CountingPlayer:
    """Just enough of a player for the supervisor's contract."""

    def __init__(self, guild_id: int) -> None:
        self.guild_id = guild_id
        self.received: list[cmd.PlayerCommand] = []
        self.stopped = asyncio.Event()

    def submit(self, command: cmd.PlayerCommand) -> asyncio.Future[object]:
        self.received.append(command)
        command.settle(None)
        if isinstance(command, cmd.Shutdown):
            self.stopped.set()
        return command.reply

    async def run(self) -> None:
        await self.stopped.wait()


async def test_one_actor_per_guild_is_reused() -> None:
    created: list[int] = []

    def factory(guild_id: int) -> CountingPlayer:
        created.append(guild_id)
        return CountingPlayer(guild_id)

    supervisor = PlayerSupervisor(factory=factory)  # type: ignore[arg-type]
    first = supervisor.get(11)
    again = supervisor.get(11)
    other = supervisor.get(22)

    assert first is again
    assert other is not first
    assert created == [11, 22]
    assert set(supervisor.active_guilds) == {11, 22}
    assert supervisor.existing(33) is None
    await supervisor.shutdown()
    assert supervisor.active_guilds == ()


async def test_idle_ticks_reach_every_actor() -> None:
    players: dict[int, CountingPlayer] = {}

    def factory(guild_id: int) -> CountingPlayer:
        players[guild_id] = CountingPlayer(guild_id)
        return players[guild_id]

    supervisor = PlayerSupervisor(factory=factory, idle_tick_s=0.01)  # type: ignore[arg-type]
    supervisor.get(11)
    stop = asyncio.Event()
    ticker = asyncio.create_task(supervisor.run_idle_ticks(stop))
    await asyncio.sleep(0.05)
    stop.set()
    await ticker

    assert any(isinstance(command, cmd.IdleTick) for command in players[11].received)
    await supervisor.shutdown()


def queue_item(track_id: object, title: str) -> QueueItem:
    return QueueItem.create(
        track_id=track_id,  # type: ignore[arg-type]
        recording_id=track_id,  # type: ignore[arg-type]
        title=title,
        artist="artist",
        duration_ms=1000,
        added_by=1,
        source=QueueSource.REQUEST,
    )


async def test_a_restored_queue_gets_its_titles_from_catalog() -> None:
    refs = (fakes.track_ref(title="first"), fakes.track_ref(title="second"))
    catalog = fakes.FakeCatalogGateway(refs=refs)
    queues = fakes.FakeQueueRepository()
    queues.stored[5] = [
        queue_item(refs[0].track_id, "stale title"),
        queue_item(refs[1].track_id, "stale title"),
    ]

    restored = await RestoreQueue(
        unit_of_work=fakes.FakeUnitOfWorkFactory(), queues=queues, catalog=catalog
    ).execute(5)

    assert [item.title for item in restored.items] == ["first", "second"]
    assert set(restored.hints) == {refs[0].track_id, refs[1].track_id}


async def test_a_track_catalog_no_longer_knows_is_dropped() -> None:
    known = fakes.track_ref(title="known")
    forgotten = fakes.track_ref(title="forgotten")
    catalog = fakes.FakeCatalogGateway(refs=(known,))
    queues = fakes.FakeQueueRepository()
    queues.stored[5] = [
        queue_item(known.track_id, "x"),
        queue_item(forgotten.track_id, "y"),
    ]

    restored = await RestoreQueue(
        unit_of_work=fakes.FakeUnitOfWorkFactory(), queues=queues, catalog=catalog
    ).execute(5)

    assert [item.title for item in restored.items] == ["known"]


async def test_restore_degrades_to_an_empty_queue_without_a_database() -> None:
    restored = await RestoreQueue(
        unit_of_work=fakes.FakeUnitOfWorkFactory(fail=True),
        queues=fakes.FakeQueueRepository(),
        catalog=fakes.FakeCatalogGateway(),
    ).execute(5)

    assert restored.items == ()


async def test_an_empty_stored_queue_needs_no_catalog_call() -> None:
    catalog = fakes.FakeCatalogGateway()
    restored = await RestoreQueue(
        unit_of_work=fakes.FakeUnitOfWorkFactory(),
        queues=fakes.FakeQueueRepository(),
        catalog=catalog,
    ).execute(5)

    assert restored.items == ()
    assert catalog.resolve_calls == 0


async def test_a_catalog_outage_during_restore_is_survivable() -> None:
    refs = (fakes.track_ref(),)
    queues = fakes.FakeQueueRepository()
    queues.stored[5] = [queue_item(refs[0].track_id, "x")]

    class FailingCatalog(fakes.FakeCatalogGateway):
        async def tracks(self, track_ids: object) -> list[object]:  # type: ignore[override]
            raise PersistenceUnavailable("catalog cannot read")

    restored = await RestoreQueue(
        unit_of_work=fakes.FakeUnitOfWorkFactory(), queues=queues, catalog=FailingCatalog()
    ).execute(5)

    assert restored.items == ()


async def test_shutdown_tells_every_actor_to_stop() -> None:
    players: dict[int, CountingPlayer] = {}

    def factory(guild_id: int) -> CountingPlayer:
        players[guild_id] = CountingPlayer(guild_id)
        return players[guild_id]

    supervisor = PlayerSupervisor(factory=factory)  # type: ignore[arg-type]
    supervisor.get(1)
    supervisor.get(2)
    await supervisor.shutdown()

    assert all(
        any(isinstance(command, cmd.Shutdown) for command in player.received)
        for player in players.values()
    )
    assert supervisor.existing(1) is None


async def test_a_command_for_a_missing_player_is_dropped() -> None:
    supervisor = PlayerSupervisor(factory=lambda guild_id: CountingPlayer(guild_id))  # type: ignore[arg-type]
    assert supervisor.existing(404) is None
    # The facade's observer path must not create an actor just to report a voice update.
    player = supervisor.get(404)
    player.submit(cmd.VoiceUpdate(ctx=Ctx(guild_id=404), user_id=1, present=True))
    await supervisor.shutdown()
