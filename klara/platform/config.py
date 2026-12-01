"""The only place in Klara that reads the environment (CLAUDE.md §4).

Secrets come from `<NAME>_FILE` (Docker/Swarm secret) when present, otherwise `<NAME>`.
Everything else is plain environment with a documented default.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Final

import psycopg.conninfo

Role = str

ROLES: Final = ("bot", "web", "worker", "all")

_POOL_MAX_BY_ROLE: Final = {"bot": 5, "web": 10, "worker": 5, "all": 10}


def secret(name: str, default: str | None = None) -> str | None:
    path = os.getenv(f"{name}_FILE")
    if path and os.path.exists(path):
        value = Path(path).read_text(encoding="utf-8")
    else:
        value = os.getenv(name) or ""
        if not value:
            return default
    return _unquote(value.strip()) or default


def _unquote(value: str) -> str:
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


def _env(name: str, default: str) -> str:
    return (os.getenv(name) or "").strip() or default


def _int(name: str, default: int) -> int:
    return int(_env(name, str(default)))


def _float(name: str, default: float) -> float:
    return float(_env(name, str(default)))


def _optional_int(name: str) -> int | None:
    raw = _env(name, "")
    return int(raw) if raw else None


@dataclass(frozen=True, slots=True)
class DatabaseSettings:
    conninfo: str
    host: str
    port: int
    dbname: str
    user: str
    password: str
    pool_min: int
    pool_max: int
    connect_timeout_s: int
    statement_timeout_ms: int

    @property
    def sqlalchemy_url(self) -> str:
        """Alembic drives migrations through SQLAlchemy; the app itself uses plain psycopg."""
        from sqlalchemy.engine import URL

        return URL.create(
            "postgresql+psycopg",
            username=self.user,
            password=self.password,
            host=None if self.host.startswith("/") else self.host,
            port=None if self.host.startswith("/") else self.port,
            database=self.dbname,
            query={"host": self.host} if self.host.startswith("/") else {},
        ).render_as_string(hide_password=False)


@dataclass(frozen=True, slots=True)
class ProviderSettings:
    resolver_pool_size: int
    search_ttl_s: int
    metadata_ttl_s: int
    negative_ttl_s: int
    descriptor_margin_s: int
    rate_per_second: float
    rate_burst: int
    breaker_failures: int
    breaker_window_s: float
    breaker_probe_after_s: float
    search_result_limit: int
    max_duration_s: int
    allowed_url_schemes: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class DiscordSettings:
    token: str | None
    dev_guild_id: int | None
    shard_id: int
    shard_count: int
    ffmpeg_path: str
    ffmpeg_probe_method: str
    max_queries_per_command: int


@dataclass(frozen=True, slots=True)
class PlaybackSettings:
    idle_timeout_s: int
    max_queue_items: int
    prefetch_enabled: bool
    min_exposure_ms: int


@dataclass(frozen=True, slots=True)
class WorkerSettings:
    batch_size: int
    lease_seconds: int
    lease_renew_seconds: int
    poll_interval_s: float
    max_attempts: int
    backoff_cap_s: float
    partitions: int
    partition_index: int


@dataclass(frozen=True, slots=True)
class Settings:
    role: Role
    environment: str
    log_level: str
    log_format: str
    health_addr: str
    http_addr: str
    outbox_dir: Path
    database: DatabaseSettings
    providers: ProviderSettings
    discord: DiscordSettings
    playback: PlaybackSettings
    worker: WorkerSettings

    @property
    def is_development(self) -> bool:
        return self.environment != "production"

    @classmethod
    def from_env(cls, role: Role) -> Settings:
        if role not in ROLES:
            raise ValueError(f"unknown role {role!r}, expected one of {ROLES}")

        connect_timeout = _int("PGCONNECT_TIMEOUT", 5)
        # PGHOST is a socket directory for the bot (/var/run/postgresql) and a hostname
        # for web/worker; libpq handles both.
        host = _env("PGHOST", "postgres")
        port = _int("PGPORT", 5432)
        dbname = _env("PGDATABASE", "klara")
        user = _env("PGUSER", "klara")
        password = secret("PGPASSWORD") or ""
        conninfo = psycopg.conninfo.make_conninfo(
            host=host,
            port=port,
            dbname=dbname,
            user=user,
            password=password,
            application_name=f"klara-{role}",
            connect_timeout=connect_timeout,
        )
        shard_count = _int("SHARD_COUNT", 1)
        task_slot = _int("TASK_SLOT", 1)

        return cls(
            role=role,
            environment=_env("PY_ENV", "development"),
            log_level=_env("LOG_LEVEL", "INFO"),
            log_format=_env(
                "LOG_FORMAT", "json" if _env("PY_ENV", "development") == "production" else "console"
            ),
            health_addr=_env("HEALTH_ADDR", "0.0.0.0:8081"),
            http_addr=_env("HTTP_ADDR", "0.0.0.0:8080"),
            outbox_dir=Path(_env("OUTBOX_DIR", "/var/lib/klara/outbox")),
            database=DatabaseSettings(
                conninfo=conninfo,
                host=host,
                port=port,
                dbname=dbname,
                user=user,
                password=password,
                pool_min=_int("PG_POOL_MIN", 1),
                pool_max=_int("PG_POOL_MAX", _POOL_MAX_BY_ROLE[role]),
                connect_timeout_s=connect_timeout,
                # Long transactions pin the event-log snapshot (05_data §8.4, risk R15).
                statement_timeout_ms=_int("PG_STATEMENT_TIMEOUT_MS", 10_000),
            ),
            providers=ProviderSettings(
                resolver_pool_size=_int("RESOLVER_POOL_SIZE", 4),
                search_ttl_s=_int("CACHE_SEARCH_TTL_S", 24 * 3600),
                metadata_ttl_s=_int("CACHE_METADATA_TTL_S", 30 * 24 * 3600),
                negative_ttl_s=_int("CACHE_NEGATIVE_TTL_S", 600),
                descriptor_margin_s=_int("STREAM_REFRESH_MARGIN_S", 300),
                rate_per_second=_float("PROVIDER_RATE_PER_S", 2.0),
                rate_burst=_int("PROVIDER_RATE_BURST", 4),
                breaker_failures=_int("PROVIDER_BREAKER_FAILURES", 5),
                breaker_window_s=_float("PROVIDER_BREAKER_WINDOW_S", 60.0),
                breaker_probe_after_s=_float("PROVIDER_BREAKER_PROBE_S", 30.0),
                search_result_limit=_int("SEARCH_RESULT_LIMIT", 5),
                max_duration_s=_int("MAX_TRACK_DURATION_S", 4 * 3600),
                allowed_url_schemes=tuple(_env("ALLOWED_URL_SCHEMES", "http,https").split(",")),
            ),
            discord=DiscordSettings(
                token=secret("DISCORD_TOKEN"),
                dev_guild_id=_optional_int("KLARA_DEV_GUILD_ID"),
                shard_id=max(task_slot - 1, 0),
                shard_count=shard_count,
                # Absolute path when ffmpeg is not on PATH (a fresh Windows install until
                # the shell is reopened); "ffmpeg" everywhere else.
                ffmpeg_path=_env("FFMPEG_PATH", "ffmpeg"),
                ffmpeg_probe_method=_env("FFMPEG_PROBE_METHOD", "native"),
                max_queries_per_command=_int("MAX_QUERIES_PER_COMMAND", 10),
            ),
            playback=PlaybackSettings(
                idle_timeout_s=_int("IDLE_TIMEOUT_S", 300),
                max_queue_items=_int("MAX_QUEUE_ITEMS", 500),
                prefetch_enabled=_env("PREFETCH", "1") not in ("0", "false", "no"),
                min_exposure_ms=_int("MIN_EXPOSURE_MS", 1000),
            ),
            worker=WorkerSettings(
                batch_size=_int("SUBSCRIPTION_BATCH", 500),
                lease_seconds=_int("LEASE_SECONDS", 60),
                lease_renew_seconds=_int("LEASE_RENEW_SECONDS", 20),
                poll_interval_s=_float("SUBSCRIPTION_POLL_S", 1.0),
                max_attempts=_int("SUBSCRIPTION_MAX_ATTEMPTS", 8),
                backoff_cap_s=_float("SUBSCRIPTION_BACKOFF_CAP_S", 600.0),
                partitions=_int("SUBSCRIPTION_PARTITIONS", 1),
                partition_index=_int("SUBSCRIPTION_PARTITION_INDEX", 0),
            ),
        )
