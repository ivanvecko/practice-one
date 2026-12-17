"""The list endpoints behind the three list pages: `GET /api/titles`, `/api/characters` and
`/api/actors`.

Each route opens a database session, asks `services/lists.py` for one page, and turns the
rows into the models in `schemas.py`. The routes are plain `def` functions, not `async`:
FastAPI runs those on a worker thread, so a database query never holds up the event loop
that streams the chat's answers.
"""

from collections.abc import Callable
from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query
from sqlalchemy.orm import Session

from mcu_guide.api.schemas import (
    ActorItem,
    ActorPage,
    ActorRole,
    CharacterItem,
    CharacterPage,
    ErrorDetail,
    TitleItem,
    TitlePage,
)
from mcu_guide.db.models import TitleKind
from mcu_guide.services.lists import (
    ActorRow,
    CharacterRow,
    TitleRow,
    list_actors,
    list_characters,
    list_titles,
)
from mcu_guide.services.refs import format_ref

DEFAULT_LIMIT = 50
MAX_LIMIT = 100
# Far past any list, and inside Postgres's 64-bit OFFSET, which a bigger number would
# overflow (an HTTP 500 instead of a 422 that says what's wrong).
MAX_OFFSET = 1_000_000_000
# A name or alias is at most about 30 characters; this only keeps a pasted page out.
MAX_SEARCH_CHARS = 100

# The paging and search parameters every list takes. `Annotated` adds FastAPI's checks to
# a plain type; a value outside them is refused with HTTP 422.
Offset = Annotated[int, Query(ge=0, le=MAX_OFFSET, description="How many matches to skip.")]
Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT, description="The most matches to return.")]
Search = Annotated[
    str,
    Query(
        max_length=MAX_SEARCH_CHARS,
        description="Keep only names containing this text, in any case.",
    ),
]
McuOnly = Annotated[bool, Query(description="Only the MCU's own titles or characters.")]

_DATABASE_DOWN: dict[int | str, dict[str, Any]] = {
    503: {"model": ErrorDetail, "description": "The database isn't reachable."}
}


def list_router(open_session: Callable[[], Session]) -> APIRouter:
    """The three list routes. `open_session` gives a new database session; each request
    uses its own and closes it."""
    router = APIRouter()

    @router.get("/api/titles", responses=_DATABASE_DOWN)
    def titles(
        mcu_only: McuOnly = True,
        kind: TitleKind | None = None,
        offset: Offset = 0,
        limit: Limit = DEFAULT_LIMIT,
    ) -> TitlePage:
        """Movies and show seasons by release date, with undated titles last."""
        today = date.today()
        with open_session() as session:
            page = list_titles(session, mcu_only=mcu_only, kind=kind, offset=offset, limit=limit)
        return TitlePage(
            items=[title_item(row, today) for row in page.items],
            total=page.total,
            offset=offset,
            limit=limit,
        )

    @router.get("/api/characters", responses=_DATABASE_DOWN)
    def characters(
        q: Search = "",
        mcu_only: McuOnly = True,
        offset: Offset = 0,
        limit: Limit = DEFAULT_LIMIT,
    ) -> CharacterPage:
        """Characters by name, searched by name or alias."""
        with open_session() as session:
            page = list_characters(session, search=q, mcu_only=mcu_only, offset=offset, limit=limit)
        return CharacterPage(
            items=[character_item(row) for row in page.items],
            total=page.total,
            offset=offset,
            limit=limit,
        )

    @router.get("/api/actors", responses=_DATABASE_DOWN)
    def actors(q: Search = "", offset: Offset = 0, limit: Limit = DEFAULT_LIMIT) -> ActorPage:
        """Everyone who played a character, by name, with their characters and how many
        titles those appear in."""
        with open_session() as session:
            page = list_actors(session, search=q, offset=offset, limit=limit)
        return ActorPage(
            items=[actor_item(row) for row in page.items],
            total=page.total,
            offset=offset,
            limit=limit,
        )

    return router


def title_item(row: TitleRow, today: date) -> TitleItem:
    title = row.summary
    return TitleItem(
        ref=format_ref(title.ref),
        kind=title.ref.kind,
        name=title.name,
        season=title.season,
        release_date=title.release_date,
        # The agent's tools use the same rule (`Toolbox._upcoming`): MCUAPI leaves the
        # date out only for titles that are announced but not out.
        upcoming=title.release_date is None or title.release_date > today,
        phase=row.phase,
        continuity=title.continuity,
        is_mcu=title.is_mcu,
        cover_url=row.cover_url,
        lead_image_url=row.lead_image_url,
    )


def character_item(row: CharacterRow) -> CharacterItem:
    character = row.summary
    return CharacterItem(
        ref=format_ref(character.ref),
        name=character.name,
        alias=character.alias,
        continuity=character.continuity,
        is_mcu=character.is_mcu,
        image_url=row.image_url,
        actors=list(character.actors),
        variant=row.variant,
    )


def actor_item(row: ActorRow) -> ActorItem:
    return ActorItem(
        name=row.name,
        characters=[
            ActorRole(
                ref=format_ref(role.summary.ref),
                name=role.summary.name,
                continuity=role.summary.continuity,
                is_mcu=role.summary.is_mcu,
                recast=role.summary.recast,
                variant=role.variant,
            )
            for role in row.characters
        ],
        title_count=row.title_count,
    )
