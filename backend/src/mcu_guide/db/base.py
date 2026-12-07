"""The shared model base class, and helpers to connect to the database."""

from sqlalchemy import Engine, MetaData, create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

# Fixed names for indexes and constraints (for example "uq_titles_kind_source_id"), so every
# migration names them the same way instead of leaving it to the database.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_N_name)s",
    "uq": "uq_%(table_name)s_%(column_0_N_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Every table model inherits from this, the way SwiftData models adopt `@Model`."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def make_engine(url: str) -> Engine:
    """An Engine is a pool of database connections. Create one per process."""
    return create_engine(url)


def make_session_factory(engine: Engine) -> sessionmaker[Session]:
    """A Session is one unit of work: it collects changes and commits them together.

    Typical use: `with session_factory.begin() as session: ...` commits at the end of
    the block, or rolls everything back if the block raises.
    """
    return sessionmaker(engine)


def connection_problem(error: OperationalError) -> str:
    """What to say when the database can't be reached: what failed, and how to start
    Postgres. The health check and every command's schema check say the same."""
    # psycopg's message runs over several lines; the first says what failed.
    reason = str(error.orig or error).splitlines()[0]
    return (
        f"Can't connect ({reason}). Is Postgres running? "
        "Start it with `brew services start postgresql@18`."
    )
