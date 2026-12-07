"""A small invented catalog for the service, tool and agent tests.

Every name, date and sentence here is made up (the names reuse the stage 2 fakes). The
rows are chosen to exercise the cases the agent must handle:

- The same title name in two continuities ("Copper Falcon", 2008 MCU and 1998 "Old Falcon
  Trilogy"), and a show with two seasons ("Quiet Town").
- A recast character ("Mira Vale", played by two actors), the same character name and
  alias in two continuities, and an actor named in `played_by` without a `people` row.
- An undated title ("Night Market") that has no place in the timeline yet.
- Wikipedia chunks with 3-number embeddings, one made by another embedding model, an
  article shared by two seasons, and a title without an article.

Ids are fixed, so tests can name the rows they expect.
"""

from datetime import UTC, date, datetime

from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from mcu_guide.db.models import (
    Appearance,
    Character,
    CharacterActor,
    Person,
    PostCreditScene,
    TimelineEntry,
    Title,
    TitleKind,
    WikiArticle,
    WikiChunk,
    WikiMatch,
)

# Title ids
FALCON_2008 = 1
FALCON_RETURNS = 2
FALCON_1998 = 3
NIGHT_MARKET = 4
QUIET_TOWN_S1 = 5
QUIET_TOWN_S2 = 6

# Character ids
MIRA_MCU = 1
MIRA_OLD = 2
MAYOR = 3
RIVAL = 4

# Person ids
ROWAN_PIKE = 1
ELLIS_THORNE = 2
CASEY_MORROW = 3
JORDAN_VANCE = 4

# Wiki ids
FALCON_ARTICLE = 1
QUIET_TOWN_ARTICLE = 2

# The articles' lead images
FALCON_POSTER = "https://upload.wikimedia.test/thumb/Copper_Falcon_poster.jpg"
QUIET_TOWN_POSTER = "https://upload.wikimedia.test/thumb/Quiet_Town_poster.jpg"
INTRO_CHUNK = 1
PLOT_CHUNK = 2
PREMISE_CHUNK = 3
OLD_MODEL_CHUNK = 4

FAKE_EMBED_MODEL = "fake-embed"
FALCON_ARTICLE_URL = "https://wikipedia.test/wiki/Copper_Falcon_(2008_film)"


def seed_catalog(session_factory: sessionmaker[Session]) -> None:
    """Inserts the whole invented catalog in one transaction."""
    with session_factory.begin() as session:
        _add_titles(session)
        _add_characters_and_people(session)
        _add_scenes_and_timeline(session)
        _add_wiki(session)
        # The rows above set their ids by hand, so move each id sequence past them. Without
        # this, a test that inserts one more row would get id 1 again.
        for table in (
            "titles",
            "characters",
            "people",
            "post_credit_scenes",
            "timeline_entries",
            "wiki_articles",
            "wiki_chunks",
        ):
            session.execute(
                text(
                    f"SELECT setval(pg_get_serial_sequence('{table}', 'id'), max(id)) FROM {table}"
                )
            )


def _add_titles(session: Session) -> None:
    mcu = {"continuity": "MCU", "is_mcu": True}
    session.add_all(
        [
            Title(
                id=FALCON_2008,
                kind=TitleKind.MOVIE,
                source_id=1,
                title="Copper Falcon",
                release_date=date(2008, 5, 2),
                phase=1,
                saga="Infinity Saga",
                directed_by="Dana Example",
                box_office_usd=585000000,
                duration_minutes=126,
                overview="Mira Vale builds a flying suit.",
                cover_url="https://images.test/copper-falcon.jpg",
                **mcu,
            ),
            Title(
                id=FALCON_RETURNS,
                kind=TitleKind.MOVIE,
                source_id=2,
                title="Copper Falcon Returns",
                release_date=date(2010, 5, 7),
                phase=1,
                **mcu,
            ),
            Title(
                id=FALCON_1998,
                kind=TitleKind.MOVIE,
                source_id=3,
                title="Copper Falcon",
                release_date=date(1998, 8, 21),
                continuity="Old Falcon Trilogy",
                is_mcu=False,
            ),
            Title(id=NIGHT_MARKET, kind=TitleKind.MOVIE, source_id=4, title="Night Market", **mcu),
            Title(
                id=QUIET_TOWN_S1,
                kind=TitleKind.SHOW,
                source_id=1,
                title="Quiet Town",
                season=1,
                release_date=date(2021, 1, 15),
                last_aired_date=date(2021, 3, 5),
                number_episodes=9,
                phase=4,
                **mcu,
            ),
            Title(
                id=QUIET_TOWN_S2,
                kind=TitleKind.SHOW,
                source_id=2,
                title="Quiet Town",
                season=2,
                release_date=date(2023, 10, 6),
                **mcu,
            ),
        ]
    )
    session.flush()


def _add_characters_and_people(session: Session) -> None:
    session.add_all(
        [
            Character(
                id=MIRA_MCU,
                source_id=1,
                name="Mira Vale",
                alias="Copper Falcon",
                continuity="MCU",
                is_mcu=True,
                played_by_raw="Rowan Pike, Ellis Thorne",
                image_url="https://images.test/mira-vale.jpg",
            ),
            Character(
                id=MIRA_OLD,
                source_id=2,
                name="Mira Vale",
                alias="Copper Falcon",
                continuity="Old Falcon Trilogy",
                is_mcu=False,
                played_by_raw="Casey Morrow",
            ),
            Character(
                id=MAYOR,
                source_id=3,
                name="Town Mayor",
                continuity="MCU",
                is_mcu=True,
                # "Sam Unlisted" has no `people` row, like the real gaps in MCUAPI.
                played_by_raw="Casey Morrow, Sam Unlisted",
            ),
            Character(
                id=RIVAL,
                source_id=4,
                name="Old Rival",
                continuity="MCU",
                is_mcu=True,
                played_by_raw="Jordan Vance",
            ),
            Person(id=ROWAN_PIKE, source_id=1, name="Rowan Pike"),
            Person(id=ELLIS_THORNE, source_id=2, name="Ellis Thorne"),
            Person(id=CASEY_MORROW, source_id=3, name="Casey Morrow"),
            Person(id=JORDAN_VANCE, source_id=4, name="Jordan Vance"),
        ]
    )
    session.flush()
    session.add_all(
        [
            CharacterActor(character_id=MIRA_MCU, person_id=ROWAN_PIKE),
            CharacterActor(character_id=MIRA_MCU, person_id=ELLIS_THORNE),
            CharacterActor(character_id=MIRA_OLD, person_id=CASEY_MORROW),
            CharacterActor(character_id=MAYOR, person_id=CASEY_MORROW),
            CharacterActor(character_id=RIVAL, person_id=JORDAN_VANCE),
            Appearance(character_id=MIRA_MCU, title_id=FALCON_2008, role_type="main"),
            Appearance(character_id=MIRA_MCU, title_id=FALCON_RETURNS, role_type="main"),
            Appearance(character_id=MIRA_MCU, title_id=QUIET_TOWN_S1, role_type="cameo"),
            Appearance(character_id=MIRA_OLD, title_id=FALCON_1998, role_type="main"),
            Appearance(character_id=MAYOR, title_id=QUIET_TOWN_S1, role_type="supporting"),
            Appearance(character_id=MAYOR, title_id=QUIET_TOWN_S2, role_type="main"),
            Appearance(character_id=RIVAL, title_id=FALCON_2008, role_type="supporting"),
        ]
    )
    session.flush()


def _add_scenes_and_timeline(session: Session) -> None:
    session.add_all(
        [
            PostCreditScene(
                id=1,
                source_id=1,
                title_id=FALCON_2008,
                description="A stranger waits in the hangar.",
                is_stinger=False,
                teases_title_id=FALCON_RETURNS,
            ),
            PostCreditScene(
                id=2,
                source_id=2,
                title_id=FALCON_2008,
                description="Mira eats a sandwich.",
                is_stinger=True,
            ),
        ]
    )
    # MCU story order: Returns is a prequel. Night Market (order 0) isn't placed yet.
    story = [
        ("MCU", FALCON_RETURNS, 1),
        ("MCU", FALCON_2008, 2),
        ("MCU", QUIET_TOWN_S1, 3),
        ("MCU", QUIET_TOWN_S2, 4),
        ("MCU", NIGHT_MARKET, 0),
        ("Old Falcon Trilogy", FALCON_1998, 1),
    ]
    session.add_all(
        TimelineEntry(id=n, continuity=continuity, title_id=title_id, chronology_order=order)
        for n, (continuity, title_id, order) in enumerate(story, start=1)
    )
    session.flush()


def _add_wiki(session: Session) -> None:
    fetched_at = datetime(2026, 12, 1, tzinfo=UTC)
    session.add_all(
        [
            WikiArticle(
                id=FALCON_ARTICLE,
                page_id=101,
                title="Copper Falcon (2008 film)",
                url=FALCON_ARTICLE_URL,
                revision_id=1001,
                fetched_at=fetched_at,
                lead_image_url=FALCON_POSTER,
            ),
            WikiArticle(
                id=QUIET_TOWN_ARTICLE,
                page_id=105,
                title="Quiet Town (TV series)",
                url="https://wikipedia.test/wiki/Quiet_Town_(TV_series)",
                revision_id=1005,
                fetched_at=fetched_at,
                lead_image_url=QUIET_TOWN_POSTER,
            ),
        ]
    )
    session.flush()
    chunks = [
        (
            INTRO_CHUNK,
            FALCON_ARTICLE,
            "Introduction",
            "Copper Falcon is an invented 2008 film.",
            [1.0, 0.0, 0.0],
            FAKE_EMBED_MODEL,
        ),
        (
            PLOT_CHUNK,
            FALCON_ARTICLE,
            "Plot",
            "Mira Vale escapes the cave in a copper suit.",
            [0.0, 1.0, 0.0],
            FAKE_EMBED_MODEL,
        ),
        (
            PREMISE_CHUNK,
            QUIET_TOWN_ARTICLE,
            "Premise",
            "The mayor of Quiet Town hides the flood maps.",
            [0.0, 0.0, 1.0],
            FAKE_EMBED_MODEL,
        ),
        # Same direction as the introduction, but made by another model: a search with
        # "fake-embed" must never compare against it.
        (OLD_MODEL_CHUNK, FALCON_ARTICLE, "Plot", "An old chunk.", [1.0, 0.0, 0.0], "old-embed"),
    ]
    session.add_all(
        WikiChunk(
            id=chunk_id,
            article_id=article_id,
            position=position,
            section=section,
            text=chunk_text,
            content_hash=f"hash-{chunk_id}",
            embedding=embedding,
            embedding_model=model,
        )
        for position, (chunk_id, article_id, section, chunk_text, embedding, model) in enumerate(
            chunks
        )
    )
    session.flush()
    # Both seasons share the series article. Copper Falcon Returns has no article.
    links = [
        (FALCON_2008, FALCON_ARTICLE),
        (QUIET_TOWN_S1, QUIET_TOWN_ARTICLE),
        (QUIET_TOWN_S2, QUIET_TOWN_ARTICLE),
    ]
    for title_id, article_id in links:
        title = session.get_one(Title, title_id)
        title.wiki_article_id = article_id
        title.wiki_match = WikiMatch.WIKIDATA
