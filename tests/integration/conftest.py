"""Integration fixtures: a migrated PostgreSQL from KLARA_TEST_DSN."""

from __future__ import annotations

import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from psycopg.conninfo import conninfo_to_dict

ROOT = Path(__file__).resolve().parents[2]
BRANCHES = ("activity", "catalog", "guilds", "playback")


def alembic_config(dsn: str) -> Config:
    parts = conninfo_to_dict(dsn)
    os.environ["PGHOST"] = str(parts.get("host", "127.0.0.1"))
    os.environ["PGPORT"] = str(parts.get("port", 5432))
    os.environ["PGUSER"] = str(parts.get("user", "klara"))
    os.environ["PGDATABASE"] = str(parts.get("dbname", "klara"))
    os.environ["PGPASSWORD"] = str(parts.get("password", ""))
    os.environ.pop("PGPASSWORD_FILE", None)
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "klara/platform/db/migrations"))
    return config


@pytest.fixture(scope="session")
def migrated(postgres_dsn: str) -> Iterator[str]:
    config = alembic_config(postgres_dsn)
    command.upgrade(config, "heads")
    yield postgres_dsn
