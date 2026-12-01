"""The tests empty every table of the test database, so they must refuse to run against
anything that could be the real one."""

import pytest

from tests.db_guard import unsafe_test_database_reason

MAIN = "postgresql+psycopg://localhost/mcu_guide"


@pytest.mark.parametrize(
    "test_url",
    [
        "postgresql+psycopg://localhost/mcu_guide_test",
        "postgresql+psycopg://postgres:postgres@localhost:5432/mcu_guide_test",  # CI
    ],
)
def test_separate_database_ending_in_test_is_safe(test_url: str) -> None:
    assert unsafe_test_database_reason(test_url, MAIN) is None


@pytest.mark.parametrize(
    "test_url",
    [
        "postgresql+psycopg://localhost:5432/mcu_guide",  # same database, URL written differently
        "postgresql+psycopg://localhost/mcu_guide",
        "postgresql+psycopg://localhost/scratch",  # name doesn't say it's for tests
    ],
)
def test_main_or_unmarked_database_is_refused(test_url: str) -> None:
    assert unsafe_test_database_reason(test_url, MAIN) is not None


def test_database_named_like_main_is_refused_even_with_test_suffix() -> None:
    main = "postgresql+psycopg://localhost/mcu_guide_test"
    assert unsafe_test_database_reason(main, main) is not None
