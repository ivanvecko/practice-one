"""Checks that the database schema matches the code, before a command does any work.

Alembic records the database's migration revision in its `alembic_version` table. If the
code has newer migrations than the database (for example after pulling a new stage), a
command would otherwise run until its first query of a missing table, which for
`mcu-guide wiki` is after about 50 minutes of Wikipedia requests.
"""

from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Engine

# schema_version.py -> db -> mcu_guide -> src -> backend
ALEMBIC_INI = Path(__file__).resolve().parents[3] / "alembic.ini"


def latest_revision() -> str | None:
    """The newest migration in backend/migrations (for example "0002")."""
    return ScriptDirectory.from_config(Config(str(ALEMBIC_INI))).get_current_head()


def database_revision(engine: Engine) -> str | None:
    """The migration the database is at, or None if it was never migrated."""
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def schema_problem(engine: Engine) -> str | None:
    """None if the database is at the newest migration, else what to do about it."""
    current = database_revision(engine)
    latest = latest_revision()
    if current == latest:
        return None
    return (
        f"The database schema is at migration {current or '(none)'}, but this code needs "
        f"{latest}. Run `make migrate` first."
    )
