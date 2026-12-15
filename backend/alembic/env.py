import asyncio
from logging.config import fileConfig

from sqlalchemy import pool
from sqlalchemy.engine import Connection
from sqlalchemy.ext.asyncio import async_engine_from_config

from alembic import context

from app.core.config import MIGRATION_DATABASE_URL
from app.db.base import Base
from app.db import models as _models  # noqa: F401  (registers all tables on Base.metadata)

# this is the Alembic Config object, which provides
# access to the values within the .ini file in use.
config = context.config

# Interpret the config file for Python logging.
# This line sets up loggers basically.
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

# MIGRATION_DATABASE_URL (the schema-owning role, Phase O1) falling back to the app's own
# DATABASE_URL - never hardcode credentials in alembic.ini.
config.set_main_option("sqlalchemy.url", MIGRATION_DATABASE_URL)

target_metadata = Base.metadata


def include_name(name, type_, parent_names) -> bool:
    """A one-off data backup a migration keeps for the owner (DEF-0: `*_def0_backup`, rows kept as they were before the
    migration; the tables in MIGRATION_BACKUP_TABLES) is not a model table: autogenerate (the schema drift check) leaves it alone."""
    return not (type_ == "table" and name is not None and (name.endswith("_def0_backup") or name in MIGRATION_BACKUP_TABLES))


# One-off backups other data migrations keep for a downgrade (PREMIUM-FLOOR hotfix: the stand-in stops it reset).
MIGRATION_BACKUP_TABLES = frozenset({"premium_floor_standin_backup", "instruments_tick_fix_backup"})   # TICK-FIX: its own backup

# other values from the config, defined by the needs of env.py,
# can be acquired:
# my_important_option = config.get_main_option("my_important_option")
# ... etc.


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode.

    This configures the context with just a URL
    and not an Engine, though an Engine is acceptable
    here as well.  By skipping the Engine creation
    we don't even need a DBAPI to be available.

    Calls to context.execute() here emit the given string to the
    script output.

    """
    url = config.get_main_option("sqlalchemy.url")
    context.configure(
        url=url,
        target_metadata=target_metadata,
        include_name=include_name,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )

    with context.begin_transaction():
        context.run_migrations()


def do_run_migrations(connection: Connection) -> None:
    context.configure(connection=connection, target_metadata=target_metadata, include_name=include_name)

    with context.begin_transaction():
        context.run_migrations()


async def run_async_migrations() -> None:
    """In this scenario we need to create an Engine
    and associate a connection with the context.

    """

    connectable = async_engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )

    async with connectable.connect() as connection:
        await connection.run_sync(do_run_migrations)

    await connectable.dispose()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode."""

    asyncio.run(run_async_migrations())


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
