"""The API's contract: the request model, and the wire events pinned to the agent's own."""

import json
from dataclasses import fields, replace
from typing import get_args

import pytest
from pydantic import BaseModel, ValidationError

from mcu_guide.agent.events import (
    AgentEvent,
    AnswerDelta,
    Source,
    ToolStep,
    TurnDone,
    event_payload,
)
from mcu_guide.api.schemas import (
    MAX_QUESTION_CHARS,
    AnswerDeltaEvent,
    ChatRequest,
    ChatSource,
    DoneEvent,
    StepEvent,
    to_chat_event,
)

TITLE_SOURCE = Source("title:movie:1", "Copper Falcon (2008 movie, MCU)")
WIKI_SOURCE = Source(
    "wiki:2",
    "Wikipedia: Copper Falcon (2008 film) — Plot",
    "https://wikipedia.test/wiki/Copper_Falcon_(2008_film)",
)
STEP = ToolStep(
    1, "get_title", {"title": "title:movie:1"}, "Copper Falcon (2008 movie, MCU)", True, 9
)
DONE = TurnDone("In 2008.", (TITLE_SOURCE,), False, 1, 1, 812, 2.345)

# Each agent event and the wire model that describes it.
WIRE_MODELS: list[tuple[type[BaseModel], type]] = [
    (StepEvent, ToolStep),
    (AnswerDeltaEvent, AnswerDelta),
    (DoneEvent, TurnDone),
]


def test_every_agent_event_has_a_wire_model() -> None:
    # An event added to agent/events.py fails here until schemas.py describes it (and
    # WIRE_MODELS lists the pair), instead of breaking the stream when it is first sent.
    assert {event_class for _, event_class in WIRE_MODELS} == set(get_args(AgentEvent))


def test_wire_events_have_the_agent_events_fields() -> None:
    for model, event_class in WIRE_MODELS:
        assert set(model.model_fields) == {"type"} | {f.name for f in fields(event_class)}
    assert set(ChatSource.model_fields) == {f.name for f in fields(Source)}


def test_to_chat_event_keeps_every_value() -> None:
    done = replace(DONE, sources=(TITLE_SOURCE, WIKI_SOURCE))
    events: list[AgentEvent] = [STEP, AnswerDelta("In 2008."), done]
    for event in events:
        wire = json.loads(to_chat_event(event).model_dump_json())
        assert wire == json.loads(json.dumps(event_payload(event)))


def test_chat_request_trims_and_limits_the_question() -> None:
    assert ChatRequest(question="  When?  ").question == "When?"
    assert ChatRequest(question="When?").history == []
    for bad in ["", "   ", "x" * (MAX_QUESTION_CHARS + 1)]:
        with pytest.raises(ValidationError):
            ChatRequest(question=bad)
