"""Alembic runs this file for every migration command (upgrade, downgrade, revision)."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

import mcu_guide.db.models  # noqa: F401  (registers the tables on Base.metadata)
from mcu_guide.config import get_settings
from mcu_guide.db.base import Base

config = context.config

if config.config_file_name is not None:
    # Keep loggers that already exist (for example pytest's) working.
    fileConfig(config.config_file_name, disable_existing_loggers=False)

# `alembic revision --autogenerate` compares the database with these table models.
target_metadata = Base.metadata


def database_url() -> str:
    """The URL a caller set on the config (the tests do), otherwise DATABASE_URL."""
    return config.get_main_option("sqlalchemy.url") or get_settings().database_url


def run_migrations_offline() -> None:
    """`alembic upgrade --sql`: print the SQL instead of running it."""
    context.configure(
        url=database_url(),
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Connect to the database and run the migrations in one transaction."""
    engine = create_engine(database_url(), poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
