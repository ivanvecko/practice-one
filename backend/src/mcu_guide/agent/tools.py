"""The agent's six tools: what the model may call, and what each call gives back.

Each tool is a thin layer over the service layer (`mcu_guide.services`), which stage 7's
REST API reuses. A call goes through three steps:

1. The model's arguments are checked with the tool's argument model.
2. One or two service queries run.
3. A `ToolResult` comes back: compact JSON for the model, a one-line summary for people,
   and the sources the chat shows under the answer.

Why the JSON is compact: qwen3:8b runs with a 12,288-token context, and every tool result
stays in it until the turn ends. So the JSON has no spaces and no empty fields, and long
lists are cut to a few dozen items.

Why every item carries a ref, such as "title:movie:1": names can be ambiguous ("Copper
Falcon" is two movies), refs are not. The model passes refs from one tool to the next,
and the answer can cite them.

Expected problems (an unknown name, a bad argument, Ollama not running) come back as an
error result instead of an exception, so the model can read the message and try again.
"""

import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    field_validator,
    model_validator,
)
from sqlalchemy.orm import Session

from mcu_guide.agent.events import Source
from mcu_guide.embeddings import Embedder, EmbeddingError
from mcu_guide.services.appearances import (
    CharacterAppearances,
    actor_appearances,
    character_appearances,
)
from mcu_guide.services.lookup import (
    EntityType,
    QueryError,
    resolve_character_or_actor,
    resolve_title,
    search_names,
)
from mcu_guide.services.plots import embedded_chunk_count, search_plots, titles_without_article
from mcu_guide.services.refs import ChunkRef, continuity_ref, format_ref
from mcu_guide.services.summaries import ActorSummary, CharacterSummary, Summary, TitleSummary
from mcu_guide.services.titles import (
    WATCH_LIMIT,
    WatchList,
    WatchOrder,
    find_continuity,
    title_cast,
    title_details,
    watch_order,
)

# The most characters one get_cast result lists (the biggest real cast is 41).
CAST_LIMIT = 50
# The most titles one get_appearances result lists per character (the most now is 13).
TITLES_PER_CHARACTER_LIMIT = 40

# A search match this close is the name asked for, typed with a typo; a weaker one is
# someone or something else. On the real data, typos score 0.62 ('spiderman') to 0.85
# ('robert downy'), and names that aren't in the data get 0.44 to 0.53 for their best
# match ('galactus', 'michael rooker'). Only the first kind is a source of an answer.
SOURCE_MIN_SCORE = 0.6

RECAST_NOTE = (
    "Several actors played this character; the data doesn't say who played it in which title."
)


class ToolError(Exception):
    """An expected problem inside a tool. The message goes back to the model."""


@dataclass(frozen=True)
class ToolResult:
    content: str  # compact JSON for the model
    summary: str  # one line for people, for example "2 matches: ..."
    sources: tuple[Source, ...] = ()  # what the chat lists under the answer
    ok: bool = True  # False for an error result


# --- Arguments -------------------------------------------------------------------------


class ToolArgs(BaseModel):
    """The base of every tool's arguments.

    An argument model works like a Swift `Decodable` struct: it checks the JSON the model
    sent and fills in defaults. Its JSON schema, with the field descriptions, is also
    what the model reads to learn the tool's parameters.
    """

    # Unknown keys are ignored rather than refused: small models sometimes add one.
    model_config = ConfigDict(extra="ignore", frozen=True)

    @model_validator(mode="before")
    @classmethod
    def _drop_empty_values(cls, data: Any) -> Any:
        # Small models often send null or "" for an optional argument they don't need.
        # Dropping those lets the default apply instead of failing the call.
        if isinstance(data, Mapping):
            return {key: value for key, value in data.items() if value is not None and value != ""}
        return data


TITLE_PARAMETER = 'A title ref from search, such as "title:movie:1", or the exact title.'


class SearchArgs(ToolArgs):
    query: str = Field(description='A name or part of one, for example "spiderman" or "Wolverine".')
    kind: Literal["any", "title", "character", "actor"] = Field(
        default="any", description="Only this kind of match."
    )


class TitleArgs(ToolArgs):
    title: str = Field(description=TITLE_PARAMETER)


class AppearancesArgs(ToolArgs):
    who: str = Field(
        description='A character ref ("character:12"), an actor ref ("actor:3"), '
        "or an exact character or actor name."
    )


class WatchOrderArgs(ToolArgs):
    continuity: str = Field(
        default="MCU",
        description='For example "MCU", "X-Men Universe" or "Sony Spider-Man Universe".',
    )
    order: Literal["release", "story"] = Field(
        default="release", description='"release" or "story".'
    )
    after: str = Field(
        default="",
        description="Only titles after this one (a ref or exact title), "
        "starting with the very next title.",
    )
    before: str = Field(
        default="",
        description="Only titles before this one (a ref or exact title), "
        "ending with the title right before it.",
    )


class PlotArgs(ToolArgs):
    question: str = Field(description="The question, in your own words.")
    titles: list[str] = Field(
        default_factory=list,
        description="Only search the plots of these titles (refs or exact titles).",
    )

    @field_validator("titles", mode="before")
    @classmethod
    def _one_title_is_a_list(cls, value: Any) -> Any:
        # A model asked for a list sometimes sends a single string.
        return [value] if isinstance(value, str) else value


# --- Definitions (what the model sees) --------------------------------------------------

# Each tool's name, the description the model reads to decide when to call it, and its
# argument model.
_TOOLS: dict[str, tuple[str, type[ToolArgs]]] = {
    "search": (
        "Find movies, TV-show seasons, characters or actors by name. Tolerates typos. "
        "Returns up to 10 matches, each with a ref to pass to the other tools.",
        SearchArgs,
    ),
    "get_title": (
        "Details of one movie or TV-show season: release date, phase, director, "
        "box office, continuity, overview and post-credit scenes.",
        TitleArgs,
    ),
    "get_cast": (
        "The characters in one movie or TV-show season, and the actors who play them.",
        TitleArgs,
    ),
    "get_appearances": (
        "Every movie and TV-show season a character or an actor appears in, with release dates.",
        AppearancesArgs,
    ),
    "get_watch_order": (
        "The titles of one continuity in release order or in story (chronological) order, "
        '30 at a time. A result with "earlier" or "later" has more titles on that side: '
        "call again with its next_call to see them.",
        WatchOrderArgs,
    ),
    "search_plots": (
        "Search the Wikipedia plot text of movies and shows for the passages most "
        "relevant to a question about the story: what happens, who does what, how it "
        "ends. Returns up to 5 passages.",
        PlotArgs,
    ),
}


def tool_definition(name: str, description: str, args: type[ToolArgs]) -> dict[str, Any]:
    """One tool in the format Ollama's chat API expects (OpenAI's function format)."""
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": _model_facing(args.model_json_schema()),
        },
    }


# Schema keywords left out of what the model sees:
# - "title": pydantic's labels, such as "TitleArgs" or "Query". They cost tokens and say
#   nothing the names don't.
# - "default": Ollama's Python library drops them before sending anyway. Leaving them out
#   here keeps TOOL_DEFINITIONS exactly what the model gets. Defaults still apply on our
#   side when the model leaves an argument out.
_LEFT_OUT_KEYWORDS = {"title", "default"}


def _model_facing(schema: Any) -> Any:
    """The JSON schema without `_LEFT_OUT_KEYWORDS`. A parameter with one of those names
    (a key under "properties", such as get_title's "title") stays."""
    if isinstance(schema, list):
        return [_model_facing(item) for item in schema]
    if not isinstance(schema, dict):
        return schema
    cleaned = {
        key: _model_facing(value) for key, value in schema.items() if key not in _LEFT_OUT_KEYWORDS
    }
    if "properties" in schema:
        cleaned["properties"] = {
            name: _model_facing(parameter) for name, parameter in schema["properties"].items()
        }
    return cleaned


TOOL_DEFINITIONS: list[dict[str, Any]] = [
    tool_definition(name, description, args) for name, (description, args) in _TOOLS.items()
]


# --- Results ---------------------------------------------------------------------------


def to_json(payload: Mapping[str, Any]) -> str:
    """Compact JSON for the model: no spaces, and no None values at any depth.

    Empty lists stay, because `"passages":[]` tells the model a search found nothing.
    """
    return json.dumps(_without_none(payload), separators=(",", ":"), ensure_ascii=False)


def _without_none(value: Any) -> Any:
    if isinstance(value, Mapping):
        return {key: _without_none(item) for key, item in value.items() if item is not None}
    if isinstance(value, list | tuple):
        return [_without_none(item) for item in value]
    return value


def _error(message: str) -> ToolResult:
    return ToolResult(to_json({"error": message}), f"error: {message}", ok=False)


def _item(summary: Summary) -> dict[str, Any]:
    return {"ref": format_ref(summary.ref), "label": summary.label}


def _source(summary: Summary) -> Source:
    return Source(format_ref(summary.ref), summary.label)


def _count(number: int, one: str, many: str | None = None) -> str:
    """For example "1 title" or "3 titles"."""
    return f"{number} {one if number == 1 else many or one + 's'}"


def _iso(day: date | None) -> str | None:
    return day.isoformat() if day is not None else None


def _validation_problems(error: ValidationError) -> str:
    """For example "title: Field required; order: Input should be 'release' or 'story'"."""
    problems = []
    for problem in error.errors():
        where = ".".join(str(part) for part in problem["loc"])
        problems.append(f"{where}: {problem['msg']}" if where else problem["msg"])
    return "; ".join(problems)


# --- The toolbox -----------------------------------------------------------------------


class Toolbox:
    """The six tools, working on one database session and one embedder.

    `today` decides which titles are still to come ("upcoming"), the same day the system
    prompt states.
    """

    def __init__(self, session: Session, embedder: Embedder, today: date) -> None:
        self._session = session
        self._embedder = embedder
        self._today = today
        self._handlers: dict[str, Callable[[Any], ToolResult]] = {
            "search": self._search,
            "get_title": self._get_title,
            "get_cast": self._get_cast,
            "get_appearances": self._get_appearances,
            "get_watch_order": self._get_watch_order,
            "search_plots": self._search_plots,
        }

    @property
    def definitions(self) -> list[dict[str, Any]]:
        return TOOL_DEFINITIONS

    def run(self, name: str, arguments: Mapping[str, Any]) -> ToolResult:
        """Runs one tool call from the model. Expected problems become error results."""
        if name not in _TOOLS:
            return _error(f"Unknown tool '{name}'. The tools are: {', '.join(_TOOLS)}.")
        _, args_model = _TOOLS[name]
        try:
            args = args_model.model_validate(arguments)
        except ValidationError as error:
            return _error(f"Invalid arguments for {name}: {_validation_problems(error)}")
        try:
            return self._handlers[name](args)
        except (QueryError, ToolError, EmbeddingError) as error:
            return _error(str(error))

    def _upcoming(self, title: TitleSummary) -> bool | None:
        """True for a title that isn't out yet: dated after today, or not dated at all
        (MCUAPI leaves the date out only for announced titles). None otherwise, which
        leaves the key out of the JSON.

        Labels give only the year, so without this the model can't tell that a title
        coming later this year isn't out yet.
        """
        if title.release_date is None or title.release_date > self._today:
            return True
        return None

    def _title_item(self, title: TitleSummary) -> dict[str, Any]:
        return {**_item(title), "upcoming": self._upcoming(title)}

    def _titles(self, found: CharacterAppearances) -> dict[str, Any]:
        """A character's titles with their release dates, cut to TITLES_PER_CHARACTER_LIMIT,
        with how many were cut."""
        shown = found.titles[:TITLES_PER_CHARACTER_LIMIT]
        return {
            "titles": [
                {
                    **_item(each.title),
                    "role": each.role_type,
                    "release_date": _iso(each.title.release_date),
                    "upcoming": self._upcoming(each.title),
                }
                for each in shown
            ],
            "more_titles": len(found.titles) - len(shown) or None,
        }

    def _search(self, args: SearchArgs) -> ToolResult:
        types = tuple(EntityType) if args.kind == "any" else (EntityType(args.kind),)
        matches = search_names(self._session, args.query, types)
        items = []
        for match in matches:
            item = _item(match.item)
            if isinstance(match.item, CharacterSummary):
                item["played_by"] = list(match.item.actors)
                # The prompt's recast rule keys on this flag. Search alone can answer
                # "who played X?", so it carries the flag like get_cast does.
                item["recast"] = True if match.item.recast else None
            items.append(item)

        if matches:
            labels = ", ".join(match.item.label for match in matches[:3])
            more = ", …" if len(matches) > 3 else ""
            summary = f"{_count(len(matches), 'match', 'matches')}: {labels}{more}"
        else:
            summary = "no matches"

        # An answer can come from search alone ("Who played the Hulk?"), so the best
        # match is a source, or several when they score exactly the same (one name in two
        # continuities). Weaker matches are only candidates, so they are not sources, and
        # neither is a best match that is only a look-alike of another name.
        best = [
            match
            for match in matches
            if (match.score, match.similarity) == (matches[0].score, matches[0].similarity)
            and match.score >= SOURCE_MIN_SCORE
        ]
        sources = tuple(_source(match.item) for match in best)
        return ToolResult(to_json({"matches": items}), summary, sources)

    def _get_title(self, args: TitleArgs) -> ToolResult:
        title = resolve_title(self._session, args.title)
        details = title_details(self._session, title.id)
        payload = {
            **_item(title),
            "release_date": _iso(title.release_date),
            "upcoming": self._upcoming(title),
            "last_aired_date": _iso(details.last_aired_date),
            "season": title.season,
            "episodes": details.number_episodes,
            "phase": details.phase,
            "saga": details.saga,
            "directed_by": details.directed_by,
            "box_office_usd": details.box_office_usd,
            "duration_minutes": details.duration_minutes,
            "overview": details.overview,
            "post_credit_scenes": [
                {
                    "description": scene.description,
                    "stinger": True if scene.is_stinger else None,
                    "teases": _item(scene.teases) if scene.teases else None,
                }
                for scene in details.scenes
            ],
        }
        return ToolResult(to_json(payload), title.label, (_source(title),))

    def _get_cast(self, args: TitleArgs) -> ToolResult:
        title = resolve_title(self._session, args.title)
        cast = title_cast(self._session, title.id)
        shown = cast[:CAST_LIMIT]
        payload = {
            "title": _item(title),
            "cast": [
                {
                    "ref": format_ref(member.character.ref),
                    "name": member.character.name,
                    "alias": member.character.alias,
                    "role": member.role_type,
                    "played_by": list(member.character.actors),
                    "recast": True if member.character.recast else None,
                }
                for member in shown
            ],
            "more": len(cast) - len(shown) or None,
        }
        summary = f"{title.label}: {_count(len(cast), 'character')}"
        return ToolResult(to_json(payload), summary, (_source(title),))

    def _get_appearances(self, args: AppearancesArgs) -> ToolResult:
        who = resolve_character_or_actor(self._session, args.who)
        if isinstance(who, CharacterSummary):
            return self._character_appearances(who)
        return self._actor_appearances(who)

    def _character_appearances(self, character: CharacterSummary) -> ToolResult:
        found = character_appearances(self._session, character.id)
        payload = {
            "character": {
                **_item(character),
                "played_by": list(character.actors),
                "recast": True if character.recast else None,
            },
            **self._titles(found),
            "note": RECAST_NOTE if character.recast else None,
        }
        summary = f"{character.label}: {_count(len(found.titles), 'title')}"
        return ToolResult(to_json(payload), summary, (_source(character),))

    def _actor_appearances(self, actor: ActorSummary) -> ToolResult:
        found = actor_appearances(self._session, actor.id)
        characters = []
        shared_role = False
        for appearances in found.characters:
            character = appearances.character
            others = [name for name in character.actors if name.casefold() != actor.name.casefold()]
            shared_role = shared_role or bool(others)
            characters.append(
                {**_item(character), "also_played_by": others or None, **self._titles(appearances)}
            )
        payload = {
            "actor": _item(actor),
            "characters": characters,
            "note": RECAST_NOTE if shared_role else None,
        }
        title_ids = {each.title.id for entry in found.characters for each in entry.titles}
        summary = (
            f"{actor.label}: {_count(len(characters), 'character')}, "
            f"{_count(len(title_ids), 'title')}"
        )
        return ToolResult(to_json(payload), summary, (_source(actor),))

    def _get_watch_order(self, args: WatchOrderArgs) -> ToolResult:
        continuity = find_continuity(self._session, args.continuity)
        order = WatchOrder(args.order)
        after = resolve_title(self._session, args.after) if args.after else None
        before = resolve_title(self._session, args.before) if args.before else None
        found = watch_order(
            self._session,
            continuity,
            order,
            after.id if after else None,
            before.id if before else None,
            limit=WATCH_LIMIT,
        )

        last = found.first + len(found.items) - 1
        payload = {
            "continuity": continuity,
            "order": order.value,
            "total": found.total,
            "from": found.first if found.items else None,
            "to": last if found.items else None,
            "titles": [
                {"n": found.first + index, **self._title_item(title)}
                for index, title in enumerate(found.items)
            ],
            "not_placed": [self._title_item(title) for title in found.not_placed] or None,
            **self._paging(found, before),
        }
        if found.items:
            where = f"titles {found.first}–{last} of {found.total}"
        else:
            where = f"no titles in that part of the list ({found.total} in all)"
        source = Source(continuity_ref(continuity), f"{continuity} titles in {order} order")
        return ToolResult(to_json(payload), f"{continuity} in {order} order: {where}", (source,))

    @staticmethod
    def _paging(found: WatchList, before: TitleSummary | None) -> dict[str, Any]:
        """How many titles of the part asked for lie before and after the window, each with
        the exact call that shows them ("earlier", "later"). Nothing when the window holds
        that whole part. Titles outside after/before never get a hint: following one would
        list titles the question didn't ask about.

        In the stage 4 baseline, qwen3:8b read one 30-title window and stopped: asked what
        to watch before Endgame in story order, it never asked for the 10 titles before its
        window. A ready-made next call is easier for a small model than working out the
        arguments itself. It repeats the continuity and the order, because a call without
        them would fall back to the defaults (MCU, release order).

        Only a call with `before` alone can leave titles earlier than its window (it shows
        the titles just before that one), so "earlier" never needs an `after`. "later"
        keeps the `before` bound, so paging stops where the question's part ends.
        """
        if not found.items:
            return {}
        paging: dict[str, Any] = {}
        call = {"continuity": found.continuity, "order": found.order.value}
        if found.earlier:
            first = format_ref(found.items[0].ref)
            paging["earlier"] = {"titles": found.earlier, "next_call": {**call, "before": first}}
        if found.later:
            last = format_ref(found.items[-1].ref)
            bound = {"before": format_ref(before.ref)} if before else {}
            paging["later"] = {
                "titles": found.later,
                "next_call": {**call, "after": last, **bound},
            }
        return paging

    def _search_plots(self, args: PlotArgs) -> ToolResult:
        titles = [resolve_title(self._session, text) for text in args.titles]
        without_article = (
            set(titles_without_article(self._session, [title.id for title in titles]))
            if titles
            else set()
        )
        no_plot_text_for = [title.label for title in titles if title.id in without_article]
        searchable = [title.id for title in titles if title.id not in without_article]

        if titles and not searchable:
            passages = []  # none of the asked-for titles has plot text
        else:
            model = self._embedder.model
            vector = self._embedder.embed_query(args.question)
            passages = search_plots(self._session, vector, model, searchable if titles else None)
            if not passages and embedded_chunk_count(self._session, model) == 0:
                raise ToolError(
                    f"No plot text has been embedded with {model} yet. Run `make embed`."
                )

        payload = {
            "passages": [
                {
                    "ref": format_ref(ChunkRef(passage.chunk_id)),
                    "article": passage.article_title,
                    "section": passage.section,
                    "titles": [format_ref(ref) for ref in passage.titles],
                    "text": passage.text,
                }
                for passage in passages
            ],
            "no_plot_text_for": no_plot_text_for or None,
        }

        # One source per article section: two passages from the same Plot section are
        # one place to read, for a person.
        sources: dict[tuple[str, str], Source] = {}
        for passage in passages:
            sources.setdefault(
                (passage.article_title, passage.section),
                Source(
                    format_ref(ChunkRef(passage.chunk_id)),
                    f"Wikipedia: {passage.article_title} — {passage.section}",
                    passage.article_url,
                ),
            )

        if passages:
            best = passages[0]
            summary = (
                f"{_count(len(passages), 'passage')}, best: {best.article_title} — "
                f"{best.section} ({best.similarity:.2f})"
            )
        else:
            summary = "no passages"
        if no_plot_text_for:
            summary += f"; no plot text for {', '.join(no_plot_text_for)}"
        return ToolResult(to_json(payload), summary, tuple(sources.values()))
