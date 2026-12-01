"""Composition root — the only place that wires anything (CLAUDE.md §4).

python -m klara --role bot|web|worker|all
"""

from __future__ import annotations

import argparse
import asyncio
import contextlib
import os
import signal
import socket
import sys
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass

import structlog
from aiohttp import web as aiohttp_web

from klara.adapters.discord.announcer import DiscordAnnouncer
from klara.adapters.discord.audio import LocalFfmpegEngine
from klara.adapters.discord.client import KlaraClient
from klara.adapters.web.app import build_ops_app, build_public_app, serve
from klara.adapters.worker.jobs import ensure_event_partitions_job, observe_backlog_job
from klara.adapters.worker.runner import SubscriptionRunner
from klara.adapters.worker.scheduler import Scheduler
from klara.modules.activity.api import ActivityFacade
from klara.modules.activity.infrastructure.pg_event_log import NOTIFY_CHANNEL, PgEventLog
from klara.modules.catalog.api import CatalogFacade
from klara.modules.catalog.application.get_stream import GetStream
from klara.modules.catalog.application.report_failure import ReportPlaybackFailure
from klara.modules.catalog.application.resolve import ResolveQuery
from klara.modules.catalog.infrastructure.pg_repository import (
    PgRecordingRepository,
    PgTrackRepository,
)
from klara.modules.catalog.infrastructure.provider_gateway import RegistrySourceGateway
from klara.modules.guilds.api import GuildsFacade
from klara.modules.guilds.application.mark_left import MarkGuildLeft
from klara.modules.guilds.application.register_guild import RegisterGuild
from klara.modules.guilds.application.update_settings import UpdateSettings
from klara.modules.guilds.infrastructure.pg_repository import (
    NOTIFY_CHANNEL as SETTINGS_CHANNEL,
)
from klara.modules.guilds.infrastructure.pg_repository import (
    PgGuildRepository,
    PgSettingsRepository,
)
from klara.modules.playback.api import PlaybackFacade
from klara.modules.playback.application.actor.guild_player import GuildPlayer
from klara.modules.playback.application.actor.supervisor import PlayerSupervisor
from klara.modules.playback.application.begin_play import BeginPlay
from klara.modules.playback.application.close_session import CloseVoiceSession
from klara.modules.playback.application.edit_queue import EditQueue
from klara.modules.playback.application.end_play import EndPlay
from klara.modules.playback.application.enqueue_tracks import EnqueueTracks
from klara.modules.playback.application.open_session import OpenVoiceSession
from klara.modules.playback.application.record_reaction import RecordReaction
from klara.modules.playback.application.restore_queue import RestoreQueue
from klara.modules.playback.application.update_now_playing import UpdateNowPlaying
from klara.modules.playback.infrastructure.catalog_gateway import CatalogFacadeGateway
from klara.modules.playback.infrastructure.pg_repository import (
    PgNowPlayingRepository,
    PgQueueRepository,
    PgVoiceSessionRepository,
)
from klara.modules.playback.infrastructure.settings_gateway import GuildsFacadeSettingsGateway
from klara.platform.clock import SystemClock
from klara.platform.config import ROLES, Settings
from klara.platform.db.notify import NotificationListener
from klara.platform.db.pool import Database
from klara.platform.db.uow import UnitOfWorkFactory, make_unit_of_work_factory
from klara.platform.db.write_session import WriteSessionFactory
from klara.platform.observability.health import Health, HealthState
from klara.platform.observability.logging import configure_logging
from klara.platform.observability.metrics import Metrics
from klara.platform.outbox.file_outbox import FileOutbox
from klara.platform.outbox.replayer import OutboxReplayer
from klara.providers.base import SourceProvider
from klara.providers.decorators.caching import Caching
from klara.providers.decorators.circuit_breaker import CircuitBreaker
from klara.providers.decorators.metrics import MeteredProvider
from klara.providers.decorators.rate_limited import RateLimited
from klara.providers.http_direct import HttpDirectProvider
from klara.providers.registry import ProviderRegistry
from klara.providers.ytdlp import YtDlpProvider

log = structlog.get_logger(module="main")

Task = Callable[[asyncio.Event], Awaitable[None]]


@dataclass
class Wiring:
    settings: Settings
    clock: SystemClock
    database: Database
    metrics: Metrics
    health: Health
    activity: ActivityFacade
    catalog: CatalogFacade
    guilds: GuildsFacade
    outbox: FileOutbox
    unit_of_work: UnitOfWorkFactory
    providers: tuple[YtDlpProvider, ...]


def build_wiring(settings: Settings) -> Wiring:
    clock = SystemClock()
    metrics = Metrics()
    health = Health()
    database = Database(settings.database, clock)
    outbox = FileOutbox(settings.outbox_dir)

    event_log = PgEventLog()
    unit_of_work = make_unit_of_work_factory(database, event_log)
    activity = ActivityFacade(
        database=database, repository=event_log, unit_of_work=unit_of_work, metrics=metrics
    )

    ytdlp = YtDlpProvider(pool_size=settings.providers.resolver_pool_size)
    ytdlp_cache = Caching(ytdlp, settings=settings.providers, clock=clock)
    http_direct = HttpDirectProvider(allowed_schemes=settings.providers.allowed_url_schemes)
    http_cache = Caching(http_direct, settings=settings.providers, clock=clock)
    registry = ProviderRegistry(
        (
            _decorate(ytdlp_cache, settings, clock, metrics),
            _decorate(http_cache, settings, clock, metrics),
        ),
        search_provider_id=ytdlp.id,
    )
    source_gateway = RegistrySourceGateway(
        registry, caches={ytdlp.id: ytdlp_cache, http_direct.id: http_cache}
    )

    tracks = PgTrackRepository()
    recordings = PgRecordingRepository()
    catalog = CatalogFacade(
        resolve_query=ResolveQuery(
            unit_of_work=unit_of_work,
            tracks=tracks,
            recordings=recordings,
            gateway=source_gateway,
            clock=clock,
            search_limit=settings.providers.search_result_limit,
        ),
        get_stream=GetStream(unit_of_work=unit_of_work, tracks=tracks, gateway=source_gateway),
        report_failure=ReportPlaybackFailure(unit_of_work=unit_of_work, tracks=tracks, clock=clock),
        tracks=tracks,
        recordings=recordings,
        unit_of_work=unit_of_work,
        metrics=metrics,
    )

    guild_repo = PgGuildRepository()
    settings_repo = PgSettingsRepository()
    guilds = GuildsFacade(
        register=RegisterGuild(
            unit_of_work=unit_of_work, guilds=guild_repo, settings=settings_repo, clock=clock
        ),
        mark_left=MarkGuildLeft(unit_of_work=unit_of_work, guilds=guild_repo, clock=clock),
        update=UpdateSettings(unit_of_work=unit_of_work, settings=settings_repo, clock=clock),
        settings=settings_repo,
        unit_of_work=unit_of_work,
        metrics=metrics,
    )

    health.register("database", _database_check(database))
    health.register("outbox", _outbox_check(outbox))

    return Wiring(
        settings=settings,
        clock=clock,
        database=database,
        metrics=metrics,
        health=health,
        activity=activity,
        catalog=catalog,
        guilds=guilds,
        outbox=outbox,
        unit_of_work=unit_of_work,
        providers=(ytdlp,),
    )


def _decorate(
    provider: SourceProvider, settings: Settings, clock: SystemClock, metrics: Metrics
) -> SourceProvider:
    """Metrics(CircuitBreaker(RateLimited(Caching(provider)))) - CLAUDE.md section 4."""
    limited = RateLimited(
        provider,
        clock=clock,
        rate_per_second=settings.providers.rate_per_second,
        burst=settings.providers.rate_burst,
    )
    breaker = CircuitBreaker(
        limited,
        clock=clock,
        failures=settings.providers.breaker_failures,
        window_s=settings.providers.breaker_window_s,
        probe_after_s=settings.providers.breaker_probe_after_s,
    )
    return MeteredProvider(breaker, metrics=metrics)


def build_bot(wiring: Wiring) -> tuple[KlaraClient, PlayerSupervisor, list[Task]]:
    settings = wiring.settings
    clock = wiring.clock
    unit_of_work = wiring.unit_of_work
    write_session = WriteSessionFactory(unit_of_work=unit_of_work, outbox=wiring.outbox)
    instance = f"{socket.gethostname()}:{settings.discord.shard_id}"

    queues = PgQueueRepository()
    now_playing = PgNowPlayingRepository()
    sessions = PgVoiceSessionRepository()
    catalog_gateway = CatalogFacadeGateway(wiring.catalog)
    settings_gateway = GuildsFacadeSettingsGateway(wiring.guilds)

    # The engine needs the client, the client needs the facade, the facade needs the
    # actors, and the actors need the engine: the cycle is broken with late binding.
    client: KlaraClient | None = None
    announcer: DiscordAnnouncer | None = None

    def current_client() -> KlaraClient:
        if client is None:
            raise RuntimeError("the gateway client is not built yet")
        return client

    engine = LocalFfmpegEngine(
        current_client,
        executable=settings.discord.ffmpeg_path,
        probe_method=settings.discord.ffmpeg_probe_method,
    )

    def make_player(guild_id: int) -> GuildPlayer:
        if announcer is None:
            raise RuntimeError("the announcer is not built yet")
        return GuildPlayer(
            guild_id=guild_id,
            engine=engine,
            catalog=catalog_gateway,
            settings=settings_gateway,
            clock=clock,
            config=settings.playback,
            enqueue_tracks=EnqueueTracks(write_session=write_session, queues=queues, clock=clock),
            edit_queue=EditQueue(write_session=write_session, queues=queues, clock=clock),
            begin_play=BeginPlay(
                write_session=write_session,
                now_playing=now_playing,
                queues=queues,
                clock=clock,
                instance=instance,
            ),
            end_play=EndPlay(
                write_session=write_session,
                now_playing=now_playing,
                queues=queues,
                clock=clock,
            ),
            update_now_playing=UpdateNowPlaying(
                write_session=write_session,
                now_playing=now_playing,
                clock=clock,
                instance=instance,
            ),
            open_session=OpenVoiceSession(
                write_session=write_session, sessions=sessions, clock=clock
            ),
            close_session=CloseVoiceSession(
                write_session=write_session,
                sessions=sessions,
                now_playing=now_playing,
                clock=clock,
            ),
            record_reaction=RecordReaction(write_session=write_session, clock=clock),
            restore_queue=RestoreQueue(
                unit_of_work=unit_of_work, queues=queues, catalog=catalog_gateway
            ),
            announcer=announcer,
            metrics=wiring.metrics,
        )

    supervisor = PlayerSupervisor(factory=make_player)
    playback = PlaybackFacade(supervisor=supervisor, metrics=wiring.metrics)
    client = KlaraClient(settings=settings, playback=playback, guilds=wiring.guilds, engine=engine)
    announcer = DiscordAnnouncer(client)

    replayer = OutboxReplayer(outbox=wiring.outbox, database=wiring.database, sink=wiring.activity)
    listener = NotificationListener(wiring.database.conninfo, [SETTINGS_CHANNEL])

    async def run_client(stop: asyncio.Event) -> None:
        token = settings.discord.token
        if not token:
            log.error("discord_token_missing")
            await stop.wait()
            return
        gateway = current_client()
        async with gateway:
            task = asyncio.create_task(gateway.start(token))
            stopper = asyncio.create_task(stop.wait())
            done, _ = await asyncio.wait({task, stopper}, return_when=asyncio.FIRST_COMPLETED)
            stopper.cancel()
            if task in done:
                # The gateway died (bad token, fatal close): bring the role down with it.
                stop.set()
                await task
                return
            await gateway.close()
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    async def invalidate_settings(stop: asyncio.Event) -> None:
        async for _channel in listener.listen(stop):
            wiring.guilds.invalidate()

    wiring.health.register("discord", _discord_check(current_client))
    return (
        client,
        supervisor,
        [
            run_client,
            supervisor.run_idle_ticks,
            replayer.run,
            invalidate_settings,
        ],
    )


def build_worker(wiring: Wiring) -> list[Task]:
    settings = wiring.settings
    unit_of_work = wiring.unit_of_work
    owner = f"{socket.gethostname()}:{os.getpid()}"
    runner = SubscriptionRunner(
        activity=wiring.activity,
        unit_of_work=unit_of_work,
        settings=settings.worker,
        metrics=wiring.metrics,
        owner=owner,
        # P1 has no business subscription yet: history and insights arrive in P3.
        subscriptions=(),
        listener=NotificationListener(wiring.database.conninfo, [NOTIFY_CHANNEL]),
    )
    scheduler = Scheduler(
        activity=wiring.activity,
        owner=owner,
        jobs=(
            ensure_event_partitions_job(wiring.activity),
            observe_backlog_job(wiring.activity, subscriptions=()),
        ),
        lease_seconds=settings.worker.lease_seconds,
    )
    return [runner.run, scheduler.run]


def build_web(wiring: Wiring) -> list[Task]:
    async def run_public(stop: asyncio.Event) -> None:
        runner = await serve(build_public_app(), wiring.settings.http_addr)
        try:
            await stop.wait()
        finally:
            await runner.cleanup()

    return [run_public]


async def run_role(role: str) -> None:
    settings = Settings.from_env(role)
    configure_logging(role=role, level=settings.log_level, fmt=settings.log_format)
    wiring = build_wiring(settings)
    await wiring.database.open()
    await _ensure_partitions(wiring)

    stop = asyncio.Event()
    _install_signal_handlers(stop)

    tasks: list[Task] = []
    supervisor: PlayerSupervisor | None = None
    if role in ("bot", "all"):
        _client, supervisor, bot_tasks = build_bot(wiring)
        tasks.extend(bot_tasks)
    if role in ("web", "all"):
        tasks.extend(build_web(wiring))
    if role in ("worker", "all"):
        tasks.extend(build_worker(wiring))

    ops_runner: aiohttp_web.AppRunner = await serve(
        build_ops_app(health=wiring.health, metrics=wiring.metrics), settings.health_addr
    )
    log.info("started", role=role, health=settings.health_addr)
    try:
        await asyncio.gather(*(task(stop) for task in tasks))
    finally:
        if supervisor is not None:
            await supervisor.shutdown()
        await ops_runner.cleanup()
        await wiring.database.close()
        log.info("stopped", role=role)


async def _ensure_partitions(wiring: Wiring) -> None:
    try:
        await wiring.activity.ensure_partitions(months_ahead=1)
    except Exception as exc:  # noqa: BLE001 - a missing partition is reported, not fatal
        log.warning("partition_check_failed", error=str(exc))


def _database_check(database: Database) -> Callable[[], Awaitable[tuple[HealthState, str]]]:
    async def check() -> tuple[HealthState, str]:
        if await database.check():
            return HealthState.OK, ""
        # Music keeps playing without Postgres, so this is degraded, never failed:
        # Swarm must not restart a bot that is still streaming (10.8).
        return HealthState.DEGRADED, "postgres unreachable"

    return check


def _outbox_check(outbox: FileOutbox) -> Callable[[], Awaitable[tuple[HealthState, str]]]:
    async def check() -> tuple[HealthState, str]:
        if outbox.pending():
            return HealthState.DEGRADED, "events buffered"
        return HealthState.OK, ""

    return check


def _discord_check(
    provider: Callable[[], KlaraClient],
) -> Callable[[], Awaitable[tuple[HealthState, str]]]:
    async def check() -> tuple[HealthState, str]:
        client = provider()
        if client.is_closed():
            return HealthState.FAILED, "gateway closed"
        if not client.is_ready():
            return HealthState.DEGRADED, "connecting"
        return HealthState.OK, ""

    return check


def _install_signal_handlers(stop: asyncio.Event) -> None:
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # Windows has no loop signal handlers
            signal.signal(sig, lambda *_: stop.set())


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="klara")
    parser.add_argument("--role", choices=sorted(ROLES), default=os.getenv("KLARA_ROLE", "all"))
    return parser.parse_args(argv)


def run() -> None:
    args = parse_args()
    os.environ["KLARA_ROLE"] = args.role
    if sys.platform == "win32":
        # psycopg's async mode refuses the Proactor loop Windows selects by default; the
        # selector loop is fine because the only subprocess (ffmpeg) is driven by
        # discord.py through a thread, not through asyncio.
        with asyncio.Runner(loop_factory=asyncio.SelectorEventLoop) as runner:
            runner.run(run_role(args.role))
        return
    asyncio.run(run_role(args.role))


if __name__ == "__main__":
    run()
