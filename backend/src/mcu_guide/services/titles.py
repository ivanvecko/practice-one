"""Queries about titles: one title's details, its cast, and a continuity's watch order."""

from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from mcu_guide.db.models import Appearance, Character, PostCreditScene, TimelineEntry, Title
from mcu_guide.services.lookup import QueryError
from mcu_guide.services.summaries import CharacterSummary, TitleSummary

# How many titles one watch-order answer holds. The MCU alone has 86, which would crowd
# an 8B model's context; the agent asks for the next part with `after`.
WATCH_LIMIT = 30


@dataclass(frozen=True)
class SceneInfo:
    """A post-credit scene. A stinger is the short, usually comic, scene at the very end."""

    description: str
    is_stinger: bool
    teases: TitleSummary | None


@dataclass(frozen=True)
class TitleDetails:
    summary: TitleSummary
    number_episodes: int | None
    last_aired_date: date | None
    phase: int | None
    saga: str | None
    directed_by: str | None
    box_office_usd: int | None
    duration_minutes: int | None
    overview: str | None
    scenes: list[SceneInfo]


@dataclass(frozen=True)
class CastMember:
    character: CharacterSummary
    role_type: str | None  # "main", "supporting", "cameo", or unknown


class WatchOrder(StrEnum):
    RELEASE = "release"  # by release date
    STORY = "story"  # by when the story happens (MCUAPI's timeline)


@dataclass(frozen=True)
class WatchList:
    """One window of a continuity's titles in some order."""

    continuity: str
    order: WatchOrder
    total: int  # how many titles the whole ordered list has
    first: int  # the position (from 1) of items[0] in the whole list
    items: list[TitleSummary]
    # Story order only: titles the timeline doesn't place yet (order 0, or no entry).
    not_placed: list[TitleSummary]
    # How many titles of the part asked for (after/before) come before items[0] and after
    # items[-1]: what paging can still show. Titles outside that part don't count.
    earlier: int = 0
    later: int = 0


def title_details(session: Session, title_id: int) -> TitleDetails:
    title = session.get_one(Title, title_id)
    scenes = session.scalars(
        select(PostCreditScene)
        .where(PostCreditScene.title_id == title_id)
        .order_by(PostCreditScene.id)
    )
    return TitleDetails(
        summary=TitleSummary.from_row(title),
        number_episodes=title.number_episodes,
        last_aired_date=title.last_aired_date,
        phase=title.phase,
        saga=title.saga,
        directed_by=title.directed_by,
        box_office_usd=title.box_office_usd,
        duration_minutes=title.duration_minutes,
        overview=title.overview,
        scenes=[
            SceneInfo(
                description=scene.description,
                is_stinger=scene.is_stinger,
                teases=_summary(session, scene.teases_title_id),
            )
            for scene in scenes
        ],
    )


def title_cast(session: Session, title_id: int) -> list[CastMember]:
    """Everyone who appears in the title: main roles first, then supporting, then cameos,
    then unknown roles, each group by name."""
    role_rank = case({"main": 0, "supporting": 1, "cameo": 2}, value=Appearance.role_type, else_=3)
    rows = session.execute(
        select(Character, Appearance.role_type)
        .join(Appearance, Appearance.character_id == Character.id)
        .where(Appearance.title_id == title_id)
        .order_by(role_rank, Character.name, Character.id)
    )
    return [CastMember(CharacterSummary.from_row(row.Character), row.role_type) for row in rows]


def continuity_names(session: Session) -> list[str]:
    """Every continuity a title belongs to, for example "MCU" or "X-Men Universe"."""
    return list(session.scalars(select(Title.continuity).distinct().order_by(Title.continuity)))


def find_continuity(session: Session, text: str) -> str:
    """The stored name of the continuity `text` names, compared without case."""
    names = continuity_names(session)
    for name in names:
        if name.casefold() == text.strip().casefold():
            return name
    raise QueryError(
        f"There is no continuity named '{text}'. Known continuities: {', '.join(names)}."
    )


def watch_order(
    session: Session,
    continuity: str,
    order: WatchOrder,
    after_id: int | None = None,
    before_id: int | None = None,
    limit: int = WATCH_LIMIT,
) -> WatchList:
    """A window of the continuity's titles in release or story order.

    - Release order: by release date, undated titles last.
    - Story order: by MCUAPI's timeline. A title placed twice counts at its first place.
      Titles the timeline doesn't place come back separately as `not_placed`.
    - `after_id` keeps the titles after that one, `before_id` those before it, and both
      those in between. Then the first `limit` are kept, or the last `limit` when only
      `before_id` is given (the titles just before it).
    """
    if order == WatchOrder.RELEASE:
        ordered = _release_order(session, continuity)
        not_placed: list[TitleSummary] = []
    else:
        ordered = _story_order(session, continuity)
        placed = {title.id for title in ordered}
        not_placed = [
            title for title in _release_order(session, continuity) if title.id not in placed
        ]

    positions = {title.id: index for index, title in enumerate(ordered)}

    def position_of(title_id: int) -> int:
        if title_id not in positions:
            label = TitleSummary.from_row(session.get_one(Title, title_id)).label
            raise QueryError(f"{label} is not in the {continuity} {order} order list.")
        return positions[title_id]

    start = position_of(after_id) + 1 if after_id is not None else 0
    end = position_of(before_id) if before_id is not None else len(ordered)
    part_start = start
    window = ordered[start:end]
    if before_id is not None and after_id is None:
        window = window[-limit:]
        start = end - len(window)
    else:
        window = window[:limit]

    return WatchList(
        continuity=continuity,
        order=order,
        total=len(ordered),
        first=start + 1,
        items=window,
        not_placed=not_placed,
        earlier=start - part_start,
        later=max(0, end - (start + len(window))),
    )


def _release_order(session: Session, continuity: str) -> list[TitleSummary]:
    titles = session.scalars(
        select(Title)
        .where(Title.continuity == continuity)
        .order_by(Title.release_date.nulls_last(), Title.kind, Title.season, Title.id)
    )
    return [TitleSummary.from_row(title) for title in titles]


def _story_order(session: Session, continuity: str) -> list[TitleSummary]:
    # Order 0 means "not placed yet" in MCUAPI's timeline.
    first_place = (
        select(
            TimelineEntry.title_id,
            func.min(TimelineEntry.chronology_order).label("place"),
        )
        .where(TimelineEntry.continuity == continuity, TimelineEntry.chronology_order > 0)
        .group_by(TimelineEntry.title_id)
        .subquery()
    )
    titles = session.scalars(
        select(Title)
        .join(first_place, first_place.c.title_id == Title.id)
        .order_by(first_place.c.place, Title.release_date.nulls_last(), Title.id)
    )
    return [TitleSummary.from_row(title) for title in titles]


def _summary(session: Session, title_id: int | None) -> TitleSummary | None:
    if title_id is None:
        return None
    return TitleSummary.from_row(session.get_one(Title, title_id))
