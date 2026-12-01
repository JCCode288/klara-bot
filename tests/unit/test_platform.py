"""Shared-kernel behaviour: ids, config, outbox, health, metrics."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import ClassVar

import pytest

from klara.platform.clock import SystemClock
from klara.platform.config import Settings, secret
from klara.platform.events.bus import NullEventBus
from klara.platform.events.envelope import envelope_for
from klara.platform.events.registry import event_registry
from klara.platform.events.upcasters import UpcasterChain
from klara.platform.ids import uuid7
from klara.platform.observability.health import Health, HealthState
from klara.platform.observability.metrics import Metrics, timed
from klara.platform.outbox.file_outbox import FileOutbox


def test_uuid7_is_time_ordered() -> None:
    values = [uuid7() for _ in range(50)]
    timestamps = [value.int >> 80 for value in values]
    assert timestamps == sorted(timestamps), "the millisecond prefix must never go back"
    assert all(value.version == 7 for value in values)
    assert len(set(values)) == len(values)


def test_secret_prefers_the_file_and_strips_quotes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "token.txt"
    path.write_text('  "from-file"  ', encoding="utf-8")
    monkeypatch.setenv("KLARA_X", "from-env")
    monkeypatch.setenv("KLARA_X_FILE", str(path))
    assert secret("KLARA_X") == "from-file"
    monkeypatch.delenv("KLARA_X_FILE")
    assert secret("KLARA_X") == "from-env"
    assert secret("KLARA_MISSING", "fallback") == "fallback"


def test_pool_size_follows_the_role_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    for variable in ("PG_POOL_MAX", "PGHOST", "PGPASSWORD", "PGPASSWORD_FILE"):
        monkeypatch.delenv(variable, raising=False)
    assert Settings.from_env("bot").database.pool_max == 5
    assert Settings.from_env("web").database.pool_max == 10
    assert Settings.from_env("worker").database.pool_max == 5
    with pytest.raises(ValueError):
        Settings.from_env("dashboard")


async def test_outbox_buffers_and_replays_in_order(tmp_path: Path) -> None:
    outbox = FileOutbox(tmp_path / "outbox")
    clock = SystemClock()
    payloads = [_payload(index) for index in range(3)]
    for payload in payloads:
        await outbox.append([envelope_for(payload, clock=clock, guild_id=1)])

    assert outbox.pending()
    sink = NullEventBus()
    assert await outbox.replay(sink) == 3
    assert [event.payload["index"] for event in sink.published] == [0, 1, 2]
    assert not outbox.pending()
    assert await outbox.replay(sink) == 0


async def test_health_is_degraded_but_serving_when_a_check_degrades() -> None:
    health = Health()

    async def ok() -> tuple[HealthState, str]:
        return HealthState.OK, ""

    async def degraded() -> tuple[HealthState, str]:
        return HealthState.DEGRADED, "postgres unreachable"

    health.register("a", ok)
    health.register("b", degraded)
    report = await health.report()
    assert report.state is HealthState.DEGRADED
    assert report.http_status == 200


async def test_health_reports_failed_when_a_check_raises() -> None:
    health = Health()

    async def boom() -> tuple[HealthState, str]:
        raise RuntimeError("nope")

    health.register("a", boom)
    report = await health.report()
    assert report.state is HealthState.FAILED
    assert report.http_status == 503


def test_metrics_render_red_counters() -> None:
    metrics = Metrics()
    with timed(metrics, "catalog", "resolve"):
        pass
    with pytest.raises(RuntimeError), timed(metrics, "catalog", "resolve"):
        raise RuntimeError("boom")
    rendered = metrics.render()
    assert 'klara_facade_requests_total{method="resolve",module="catalog"} 2.0' in rendered
    assert "klara_facade_errors_total" in rendered
    assert "klara_facade_duration_seconds_count" in rendered


def test_every_registered_event_has_a_stable_schema() -> None:
    schema = event_registry.schema()
    assert "play.ended.v1" in schema
    assert "track.discovered.v1" in schema
    assert UpcasterChain().apply  # the chain exists even with no upcasters yet


@dataclass(frozen=True)
class Probe:
    """A payload type used only here; deliberately not registered."""

    event_type: ClassVar[str] = "test.probe"
    event_version: ClassVar[int] = 1
    producer: ClassVar[str] = "tests"

    index: int


def _payload(index: int) -> Probe:
    return Probe(index=index)
