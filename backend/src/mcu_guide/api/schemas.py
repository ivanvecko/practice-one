"""The API's contract: what the browser sends, and what it gets back.

FastAPI turns these pydantic models into its OpenAPI schema, and the frontend's TypeScript
types are generated from that schema (`make types`), so the two sides can't drift apart.

The chat events are not a second set of events. The stream sends the agent's own events
(`agent/events.py`) as `event_payload` makes them; the models here only describe those
payloads, so OpenAPI (and so TypeScript) knows their shape. A test checks that each model
has exactly its dataclass's fields: a field added to an agent event fails that test until
it is added here too. The one event of the API's own is `error`, because the loop raises
errors instead of yielding them.
"""

from datetime import date
from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, TypeAdapter

from mcu_guide.agent.events import AgentEvent, event_payload
from mcu_guide.db.models import TitleKind

# A question longer than this is refused (HTTP 422). The page's text box stops at the same
# length. Real questions are a sentence or two; this only keeps a pasted page of text out
# of the model's context.
MAX_QUESTION_CHARS = 2_000


class ChatTurn(BaseModel):
    """One finished turn of the conversation: the question and the answer it got."""

    question: str
    answer: str


class ChatRequest(BaseModel):
    """The conversation so far and the new question. The browser keeps the conversation
    (nothing is saved on the server); the loop keeps only its last few turns."""

    history: list[ChatTurn] = []
    question: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_QUESTION_CHARS),
    ]


class ChatSource(BaseModel):
    """A `Source`: where a fact in the answer comes from."""

    ref: str
    label: str
    url: str | None = None


class StepEvent(BaseModel):
    """A `ToolStep`: one tool call the agent made."""

    type: Literal["step"]
    round: int
    tool: str
    arguments: dict[str, Any]
    summary: str
    ok: bool
    duration_ms: int


class AnswerDeltaEvent(BaseModel):
    """An `AnswerDelta`: the next piece of the answer's text."""

    type: Literal["answer_delta"]
    text: str


class DoneEvent(BaseModel):
    """A `TurnDone`: the last event of a turn that finished."""

    type: Literal["done"]
    answer: str
    sources: list[ChatSource]
    incomplete: bool
    tool_rounds: int
    tool_calls: int
    prompt_tokens: int | None
    duration_s: float


class ErrorEvent(BaseModel):
    """The turn failed (for example, Ollama isn't running). The last event of that turn."""

    type: Literal["error"]
    message: str  # for people: what went wrong, and what to do about it


# One of the four, told apart by "type". Like a Swift enum with associated values.
ChatEvent = Annotated[
    StepEvent | AnswerDeltaEvent | DoneEvent | ErrorEvent, Field(discriminator="type")
]
_CHAT_EVENT: TypeAdapter[ChatEvent] = TypeAdapter(ChatEvent)


def to_chat_event(event: AgentEvent) -> ChatEvent:
    """The agent's event as the wire model, built from `event_payload`, the one place that
    turns an event into JSON-ready data."""
    return _CHAT_EVENT.validate_python(event_payload(event))


class HealthCheck(BaseModel):
    name: str  # "Database", "Ollama", "Chat model" or "Embedding model"
    ok: bool
    message: str  # what was found, or what is wrong and how to fix it


class HealthReport(BaseModel):
    ok: bool  # every check passed
    chat_model: str  # the configured chat model, for the page's header
    checks: list[HealthCheck]


# The list pages (stage 7). Each list endpoint answers one page: the items, how many match
# over all pages (`total`), and the `offset` and `limit` it was asked for.


class Page[ItemT](BaseModel):
    """One page of a list. Each list has its own named subclass (`TitlePage`, ...), so the
    OpenAPI schema, and so TypeScript, gets a readable name for it."""

    items: list[ItemT]
    total: int  # how many match the filters, over all pages
    offset: int  # how many were skipped before items[0]
    limit: int  # the most items a page holds


class TitleItem(BaseModel):
    """A movie, or one season of a show."""

    ref: str  # for example "title:movie:1"
    kind: TitleKind
    name: str
    season: int | None
    release_date: date | None
    upcoming: bool  # not out yet: dated after today, or not dated at all
    phase: int | None
    continuity: str
    is_mcu: bool
    cover_url: str | None  # MCUAPI's poster on its image host, for the browser to load
    # The lead image of the title's Wikipedia article, usually its poster: what the page
    # shows when there's no cover, or the cover doesn't load.
    lead_image_url: str | None


class TitlePage(Page[TitleItem]):
    pass


class CharacterItem(BaseModel):
    ref: str  # for example "character:1"
    name: str
    alias: str | None
    continuity: str
    is_mcu: bool
    image_url: str | None
    actors: list[str]  # everyone MCUAPI says played the role
    # For a variant of another character, the universe it comes from ("Earth-838"), or
    # "Unknown"; null for a character that isn't a variant.
    variant: str | None


class CharacterPage(Page[CharacterItem]):
    pass


class ActorRole(BaseModel):
    """A character an actor played."""

    ref: str
    name: str
    continuity: str
    is_mcu: bool
    recast: bool  # several actors played it; the data doesn't say who played it where
    variant: str | None  # as in `CharacterItem`


class ActorItem(BaseModel):
    name: str
    characters: list[ActorRole]
    # Titles any of these characters appear in. For a recast role that is every title of
    # the role, so the actor may be in fewer.
    title_count: int


class ActorPage(Page[ActorItem]):
    pass


class ErrorDetail(BaseModel):
    """What went wrong, for people. FastAPI's own errors have the same shape."""

    detail: str
