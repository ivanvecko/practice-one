"""Loading backend/data/wikipedia_overrides.yaml."""

from pathlib import Path

import pytest

from mcu_guide.db.models import TitleKind
from mcu_guide.importer.records import TitleKey
from mcu_guide.wiki.overrides import OVERRIDES_PATH, load_overrides


def write(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "overrides.yaml"
    path.write_text(text, encoding="utf-8")
    return path


def test_load_overrides_reads_kinds_ids_and_nulls(tmp_path: Path) -> None:
    path = write(
        tmp_path,
        "movie:\n  3: Night Market (heist film)\nshow:\n  9: null\n  10: 'Town: The Return'\n",
    )
    assert load_overrides(path) == {
        TitleKey(TitleKind.MOVIE, 3): "Night Market (heist film)",
        TitleKey(TitleKind.SHOW, 9): None,
        TitleKey(TitleKind.SHOW, 10): "Town: The Return",
    }


def test_load_overrides_rejects_unknown_kind(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="comic"):
        load_overrides(write(tmp_path, "comic:\n  1: Something\n"))


def test_load_overrides_rejects_non_integer_id(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="'three'"):
        load_overrides(write(tmp_path, "movie:\n  three: Something\n"))


def test_load_overrides_rejects_non_string_article(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="42"):
        load_overrides(write(tmp_path, "movie:\n  3: 42\n"))


def test_empty_overrides_file_means_no_overrides(tmp_path: Path) -> None:
    assert load_overrides(write(tmp_path, "# nothing yet\n")) == {}
    assert load_overrides(write(tmp_path, "movie: {}\nshow:\n")) == {}


def test_committed_overrides_file_is_valid() -> None:
    load_overrides(OVERRIDES_PATH)  # doesn't raise
