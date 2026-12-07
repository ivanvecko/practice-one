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

from typing import Annotated, Any, Literal

from pydantic import BaseModel, Field, StringConstraints, TypeAdapter

from mcu_guide.agent.events import AgentEvent, event_payload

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
