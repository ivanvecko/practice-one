"""The two routes, through FastAPI's test client, with a scripted turn runner."""

from collections.abc import Generator, Sequence
from dataclasses import dataclass, field

from fastapi import FastAPI
from fastapi.testclient import TestClient

from mcu_guide.agent.events import AgentEvent, AnswerDelta, Source, ToolStep, TurnDone
from mcu_guide.agent.model import ChatMessage
from mcu_guide.api.app import AppDependencies, create_app
from mcu_guide.api.schemas import MAX_QUESTION_CHARS, HealthCheck, HealthReport
from tests.fakes.http_api import not_called, sse_events

STEP = ToolStep(
    1, "get_title", {"title": "title:movie:1"}, "Copper Falcon (2008 movie, MCU)", True, 9
)
DONE = TurnDone(
    "In 2008.", (Source("title:movie:1", "Copper Falcon (2008 movie, MCU)"),), False, 1, 1, 812, 2.3
)
GOOD = HealthReport(
    ok=True,
    chat_model="qwen3:8b",
    checks=[HealthCheck(name="Database", ok=True, message="Connected. 6 titles.")],
)


@dataclass
class ScriptedRunner:
    """A TurnRunner that yields its script and records what each turn was given."""

    script: list[AgentEvent]
    calls: list[tuple[list[ChatMessage], str]] = field(default_factory=list)

    def __call__(self, history: Sequence[ChatMessage], question: str) -> Generator[AgentEvent]:
        self.calls.append((list(history), question))
        yield from self.script


def app(runner: ScriptedRunner | None = None, report: HealthReport = GOOD) -> FastAPI:
    deps = AppDependencies(
        run_turn=runner or ScriptedRunner([DONE]),
        check_health=lambda: report,
        open_session=not_called,  # these tests don't read the database
    )
    return create_app(deps)


def client(runner: ScriptedRunner | None = None, report: HealthReport = GOOD) -> TestClient:
    return TestClient(app(runner, report))


def test_chat_streams_the_turns_events_as_server_sent_events() -> None:
    runner = ScriptedRunner([STEP, AnswerDelta("In 2008."), DONE])
    response = client(runner).post("/api/chat", json={"question": "When?"})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = sse_events(response.text)
    assert [event["type"] for event in events] == ["step", "answer_delta", "done"]
    assert events[-1]["sources"] == [
        {"ref": "title:movie:1", "label": "Copper Falcon (2008 movie, MCU)", "url": None}
    ]


def test_chat_passes_the_history_as_question_and_answer_messages() -> None:
    runner = ScriptedRunner([DONE])
    client(runner).post(
        "/api/chat", json={"history": [{"question": "Q1", "answer": "A1"}], "question": " Q2 "}
    )
    assert runner.calls == [([ChatMessage("user", "Q1"), ChatMessage("assistant", "A1")], "Q2")]


def test_chat_refuses_an_empty_or_too_long_question() -> None:
    runner = ScriptedRunner([DONE])
    for question in ["  ", "x" * (MAX_QUESTION_CHARS + 1)]:
        assert client(runner).post("/api/chat", json={"question": question}).status_code == 422
    assert runner.calls == []


def test_health_answers_200_when_ok_and_503_with_the_same_report_when_not() -> None:
    bad = GOOD.model_copy(update={"ok": False})
    assert client(report=GOOD).get("/api/health").status_code == 200
    response = client(report=bad).get("/api/health")
    assert response.status_code == 503
    assert HealthReport.model_validate(response.json()) == bad


def test_the_openapi_schema_describes_the_chat_events_and_the_lists() -> None:
    schema = app(ScriptedRunner([])).openapi()
    assert {
        "StepEvent",
        "AnswerDeltaEvent",
        "DoneEvent",
        "ErrorEvent",
        "ChatRequest",
        "HealthReport",
        "TitlePage",
        "CharacterPage",
        "ActorPage",
        "ErrorDetail",
    } <= set(schema["components"]["schemas"])
    chat_responses = schema["paths"]["/api/chat"]["post"]["responses"]
    assert "text/event-stream" in chat_responses["200"]["content"]
    assert "503" in schema["paths"]["/api/health"]["get"]["responses"]
    for path in ["/api/titles", "/api/characters", "/api/actors"]:
        assert "503" in schema["paths"][path]["get"]["responses"]
