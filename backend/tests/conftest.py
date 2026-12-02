"""Shared test fixtures: a migrated test database, emptied before every test."""

from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import Engine, text
from sqlalchemy.orm import Session, sessionmaker

import mcu_guide.db.models  # noqa: F401  (registers the tables on Base.metadata)
from mcu_guide.config import get_settings
from mcu_guide.db.base import Base, make_engine, make_session_factory
from tests.db_guard import unsafe_test_database_reason
from tests.fakes.catalog import seed_catalog

BACKEND_DIR = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def engine() -> Iterator[Engine]:
    """Rebuilds the test database schema once per test run, using the real migrations."""
    settings = get_settings()
    url = settings.test_database_url
    # The tests empty every table, so never let them run against the main database.
    if reason := unsafe_test_database_reason(url, settings.database_url):
        pytest.exit(reason, returncode=2)

    config = Config(str(BACKEND_DIR / "alembic.ini"))
    # Alembic's config file format treats "%" as special, so escape it.
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.downgrade(config, "base")
    command.upgrade(config, "head")

    engine = make_engine(url)
    yield engine
    engine.dispose()


@pytest.fixture
def session_factory(engine: Engine) -> sessionmaker[Session]:
    """Empties all tables, then hands the test a factory for new sessions."""
    table_names = ", ".join(table.name for table in Base.metadata.sorted_tables)
    with engine.begin() as connection:
        connection.execute(text(f"TRUNCATE {table_names} RESTART IDENTITY CASCADE"))
    return make_session_factory(engine)


@pytest.fixture
def catalog_session(session_factory: sessionmaker[Session]) -> Iterator[Session]:
    """A session over the small invented catalog in `tests/fakes/catalog.py`."""
    seed_catalog(session_factory)
    with session_factory() as session:
        yield session
