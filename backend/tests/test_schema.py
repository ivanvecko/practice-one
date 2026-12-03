import pytest
from sqlalchemy import Engine, delete, func, inspect, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.models import Appearance, Character, Title, TitleKind


def test_all_tables_exist(engine: Engine) -> None:
    names = set(inspect(engine).get_table_names())
    assert {
        "titles",
        "characters",
        "people",
        "character_actors",
        "appearances",
        "post_credit_scenes",
        "timeline_entries",
    } <= names


def test_same_source_id_allowed_for_movie_and_show(
    session_factory: sessionmaker[Session],
) -> None:
    with session_factory.begin() as s:
        s.add_all(
            [
                Title(kind=TitleKind.MOVIE, source_id=1, title="A", continuity="MCU", is_mcu=True),
                Title(kind=TitleKind.SHOW, source_id=1, title="B", continuity="MCU", is_mcu=True),
            ]
        )
    with session_factory() as s:
        assert s.scalar(select(func.count()).select_from(Title)) == 2


def test_duplicate_kind_and_source_id_rejected(session_factory: sessionmaker[Session]) -> None:
    with pytest.raises(IntegrityError), session_factory.begin() as s:
        s.add_all(
            [
                Title(kind=TitleKind.MOVIE, source_id=1, title="A", continuity="MCU", is_mcu=True),
                Title(kind=TitleKind.MOVIE, source_id=1, title="B", continuity="MCU", is_mcu=True),
            ]
        )


def test_deleting_title_cascades_to_appearances(session_factory: sessionmaker[Session]) -> None:
    with session_factory.begin() as s:
        title = Title(kind=TitleKind.MOVIE, source_id=1, title="A", continuity="MCU", is_mcu=True)
        character = Character(source_id=1, name="Hero", continuity="MCU", is_mcu=True)
        s.add_all([title, character])
        s.flush()  # assigns the database ids
        s.add(Appearance(character_id=character.id, title_id=title.id, role_type="main"))

    with session_factory.begin() as s:
        s.execute(delete(Title).where(Title.source_id == 1))

    with session_factory() as s:
        assert s.scalar(select(func.count()).select_from(Appearance)) == 0
        assert s.scalar(select(func.count()).select_from(Character)) == 1


def test_trigram_similarity_is_available(engine: Engine) -> None:
    """pg_trgm (migration 0003) gives the `search` tool its typo-tolerant name matching."""
    with engine.connect() as connection:
        score = connection.scalar(text("SELECT similarity('Copper Falcon', 'Coper Falcon')"))
    assert score is not None and score > 0.5
