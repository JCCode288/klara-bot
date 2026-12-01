"""Degraded writes: events survive a database outage in the file outbox (10.8)."""

from __future__ import annotations

from pathlib import Path

from klara.modules.playback.events import QueueChanged
from klara.platform.clock import SystemClock
from klara.platform.db.write_session import WriteSessionFactory
from klara.platform.events.bus import NullEventBus
from klara.platform.events.envelope import envelope_for
from klara.platform.outbox.file_outbox import FileOutbox
from tests import fakes


def event() -> object:
    return envelope_for(
        QueueChanged(op="append", item_ids=("x",), size=1), clock=SystemClock(), guild_id=1
    )


async def test_a_healthy_session_commits_state_and_events_together(tmp_path: Path) -> None:
    unit_of_work = fakes.FakeUnitOfWorkFactory()
    factory = WriteSessionFactory(unit_of_work=unit_of_work, outbox=FileOutbox(tmp_path / "outbox"))

    async with factory() as session:
        assert session.persists
        session.record(event())  # type: ignore[arg-type]

    assert unit_of_work.types() == ["queue.changed"]
    assert unit_of_work.sessions[0].committed


async def test_a_dead_database_degrades_and_buffers(tmp_path: Path) -> None:
    outbox = FileOutbox(tmp_path / "outbox")
    factory = WriteSessionFactory(
        unit_of_work=fakes.FakeUnitOfWorkFactory(fail=True), outbox=outbox
    )

    async with factory() as session:
        assert not session.persists
        session.record(event())  # type: ignore[arg-type]

    assert outbox.pending()
    sink = NullEventBus()
    assert await outbox.replay(sink) == 1
    assert sink.published[0].type == "queue.changed"


async def test_a_failing_body_does_not_buffer(tmp_path: Path) -> None:
    outbox = FileOutbox(tmp_path / "outbox")
    factory = WriteSessionFactory(unit_of_work=fakes.FakeUnitOfWorkFactory(), outbox=outbox)

    try:
        async with factory() as session:
            session.record(event())  # type: ignore[arg-type]
            raise RuntimeError("the use case failed")
    except RuntimeError:
        pass

    assert not outbox.pending()
