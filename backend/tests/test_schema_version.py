"""The schema check the CLI runs before every command."""

from sqlalchemy import Engine

from mcu_guide.db.schema_version import database_revision, latest_revision, schema_problem


def test_test_database_is_at_the_latest_migration(engine: Engine) -> None:
    assert latest_revision() == "0004"
    assert database_revision(engine) == "0004"
    assert schema_problem(engine) is None
