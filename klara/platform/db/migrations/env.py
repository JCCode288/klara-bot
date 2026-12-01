"""Alembic environment. The database URL comes from platform.config, never from alembic.ini."""

from __future__ import annotations

from alembic import context
from sqlalchemy import engine_from_config, pool

from klara.platform.config import Settings

settings = Settings.from_env("worker")
config = context.config
config.set_main_option("sqlalchemy.url", settings.database.sqlalchemy_url)


def run_migrations_offline() -> None:
    context.configure(
        url=settings.database.sqlalchemy_url,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(connection=connection)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
