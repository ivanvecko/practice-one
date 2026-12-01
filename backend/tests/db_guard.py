"""A safety check used by conftest.py before the tests empty the test database."""

from sqlalchemy import make_url


def unsafe_test_database_reason(test_url: str, main_url: str) -> str | None:
    """Returns why `test_url` must not be emptied by the tests, or None if it's safe.

    The URLs are compared by database name, not as text: "localhost/mcu_guide" and
    "localhost:5432/mcu_guide" look different but are the same database.
    """
    test_database = make_url(test_url).database or ""
    main_database = make_url(main_url).database or ""
    if not test_database.endswith("_test"):
        return f"TEST_DATABASE_URL must name a database ending in '_test', not {test_database!r}"
    if test_database == main_database:
        return f"TEST_DATABASE_URL and DATABASE_URL both use the database {test_database!r}"
    return None
