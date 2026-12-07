import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import { MemoryRouter } from "react-router";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { App } from "../App";
import { BACKEND_DOWN } from "../api/chat";
import type { ChatSource, DoneEvent, HealthReport, StepEvent } from "../api/types";
import { type FakeBackend, installFakeBackend, PASSING_REPORT } from "../test/fakeBackend";
import { CONNECTION_LOST } from "./chatState";

const EXAMPLES = [
  "What should I watch before Endgame, in story order?",
  "What happens to Wanda across her appearances?",
  "Who plays Loki, and what else is he in?",
];
const RETRY_HINT = "This call didn't work. The agent read why and carried on.";

const titleSource: ChatSource = {
  ref: "title:movie:1",
  label: "Copper Falcon (2008 movie, MCU)",
  url: null,
};
const wikiSource: ChatSource = {
  ref: "wiki:7",
  label: "Wikipedia: Copper Falcon — Plot",
  url: "https://en.wikipedia.org/wiki/Copper_Falcon",
};

let backend: FakeBackend;

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  backend = installFakeBackend();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function renderApp() {
  render(
    <MemoryRouter>
      <App />
    </MemoryRouter>,
  );
}

function questionBox(): HTMLElement {
  return screen.getByRole("textbox", { name: "Question" });
}

function ask(text: string) {
  fireEvent.change(questionBox(), { target: { value: text } });
  fireEvent.keyDown(questionBox(), { key: "Enter" });
}

/** A health report where Ollama is running or not. */
function report({ ollama }: { ollama: boolean }): HealthReport {
  const checks = PASSING_REPORT.checks.map((check) =>
    check.name === "Ollama" && !ollama
      ? {
          ...check,
          ok: false,
          message: "Not reachable at http://localhost:11434. Start it with `brew services start ollama`.",
        }
      : check,
  );
  return { ...PASSING_REPORT, ok: checks.every((check) => check.ok), checks };
}

function step(overrides: Partial<StepEvent> = {}): StepEvent {
  return {
    type: "step",
    round: 1,
    tool: "search",
    arguments: { query: "Copper Falcon" },
    summary: "2 matches",
    ok: true,
    duration_ms: 9,
    ...overrides,
  };
}

function done(overrides: Partial<DoneEvent> = {}): DoneEvent {
  return {
    type: "done",
    answer: "In 2008.",
    sources: [],
    incomplete: false,
    tool_rounds: 1,
    tool_calls: 1,
    prompt_tokens: 812,
    duration_s: 2.345,
    ...overrides,
  };
}

test("shows the example questions on an empty chat", () => {
  renderApp();
  expect(screen.getByText("Ask anything about the MCU, or try one of these:")).toBeTruthy();
  for (const example of EXAMPLES) {
    expect(screen.getByRole("button", { name: example })).toBeTruthy();
  }
  fireEvent.click(screen.getByRole("button", { name: EXAMPLES[1] }));
  expect(backend.chatRequests[0]?.question).toBe(EXAMPLES[1]);
});

test("shows Thinking… until the first event arrives", async () => {
  renderApp();
  ask("When did Copper Falcon come out?");
  expect(await screen.findByText("Thinking…")).toBeTruthy();
  backend.send(step({ tool: "search" }));
  expect(await screen.findByText("Looking things up…")).toBeTruthy();
  expect(screen.queryByText("Thinking…")).toBeNull();
});

test("streams the answer as deltas arrive", async () => {
  renderApp();
  ask("When?");
  backend.send({ type: "answer_delta", text: "Copper Falcon came" });
  expect(await screen.findByText("Copper Falcon came")).toBeTruthy();
  backend.send({ type: "answer_delta", text: " out in **2008**." });
  expect(await screen.findByText("2008", { selector: "strong" })).toBeTruthy();
  expect(screen.queryByText("Looking things up…")).toBeNull();
});

test("lists the steps in a collapsible list and shows a failed step as a retry", async () => {
  renderApp();
  ask("When?");
  backend.send(
    step({
      tool: "get_title",
      ok: false,
      summary: "error: Not run: title:movie:3 didn't come from a tool result for this question.",
    }),
  );
  backend.send(step({ tool: "search", ok: true, summary: "2 matches" }));
  const details = (await screen.findByText("Steps (2)")).closest("details");
  expect(details?.open).toBe(false);
  const steps = within(details as HTMLElement);
  expect(steps.getByTitle(RETRY_HINT).textContent).toBe("↻");
  expect(steps.getByText(/^Not run: title:movie:3/)).toBeTruthy();
  expect(steps.getAllByText("9 ms")).toHaveLength(2);
});

test("shows the sources with the Wikipedia credit after the answer", async () => {
  renderApp();
  ask("When?");
  backend.send(done({ sources: [titleSource, wikiSource] }));
  const link = await screen.findByRole("link", { name: wikiSource.label });
  expect(link.getAttribute("href")).toBe(wikiSource.url);
  expect(screen.getByText(titleSource.label)).toBeTruthy();
  expect(screen.getByText("title:movie:1", { selector: "code" })).toBeTruthy();
  expect(screen.getByRole("link", { name: "Plot text from Wikipedia, CC BY-SA 4.0" })).toBeTruthy();
  expect(screen.getByText("1 tool round · 2.3 s · prompt 812 tokens")).toBeTruthy();
});

test("leaves out the Wikipedia credit when no passage is a source", async () => {
  renderApp();
  ask("When?");
  backend.send(
    done({ sources: [titleSource], tool_rounds: 2, tool_calls: 3, prompt_tokens: 1301 }),
  );
  expect(await screen.findByText("2 tool rounds · 2.3 s · prompt 1,301 tokens")).toBeTruthy();
  expect(screen.queryByRole("link", { name: /Plot text from Wikipedia/ })).toBeNull();
});

test("sends the earlier questions and answers with a follow-up", async () => {
  renderApp();
  ask("When did Copper Falcon come out?");
  backend.send(done({ answer: "In 2008." }));
  await screen.findByText("In 2008.");
  ask("Who directed it?");
  expect(backend.chatRequests[1]).toEqual({
    history: [{ question: "When did Copper Falcon come out?", answer: "In 2008." }],
    question: "Who directed it?",
  });
});

test("Enter sends, Shift+Enter adds a line, and a blank or second question isn't sent", async () => {
  renderApp();
  fireEvent.change(questionBox(), { target: { value: "When?" } });
  fireEvent.keyDown(questionBox(), { key: "Enter", shiftKey: true });
  expect(backend.chatRequests).toHaveLength(0);

  fireEvent.change(questionBox(), { target: { value: "   " } });
  fireEvent.keyDown(questionBox(), { key: "Enter" });
  expect(backend.chatRequests).toHaveLength(0);

  ask("When?");
  expect(await screen.findByRole("button", { name: "Stop" })).toBeTruthy();
  ask("And then?");
  expect(backend.chatRequests).toEqual([{ history: [], question: "When?" }]);
});

test("shows the chat model in the top bar", async () => {
  renderApp();
  expect(await screen.findByText("qwen3:8b")).toBeTruthy();
  expect(screen.queryByText("Something the chat needs isn't working:")).toBeNull();
});

test("shows the health problems with a Check again button", async () => {
  backend = installFakeBackend({ health: report({ ollama: false }) });
  renderApp();
  expect(await screen.findByText(/Ollama: Not reachable at http:\/\/localhost:11434/)).toBeTruthy();
  expect(screen.getByText("Something the chat needs isn't working:")).toBeTruthy();
  backend.health = report({ ollama: true });
  fireEvent.click(screen.getByRole("button", { name: "Check again" }));
  await waitFor(() => expect(screen.queryByText(/Ollama: Not reachable/)).toBeNull());
});

test("a finished answer checks again while the banner shows a problem", async () => {
  backend = installFakeBackend({ health: report({ ollama: false }) });
  renderApp();
  await screen.findByText(/Ollama: Not reachable/);
  backend.health = report({ ollama: true }); // Ollama was started; nobody pressed Check again
  ask("When?");
  backend.send(done());
  await waitFor(() => expect(screen.queryByText(/Ollama: Not reachable/)).toBeNull());
});

test("a finished answer doesn't check again when nothing was wrong", async () => {
  renderApp();
  await screen.findByText("qwen3:8b"); // the check on load has answered
  ask("When?");
  backend.send(done());
  await screen.findByText("In 2008.");
  expect(backend.healthCalls).toBe(1);
});

test("says the backend is down when it can't be reached", async () => {
  backend = installFakeBackend({ health: "down", chat: "down" });
  renderApp();
  ask("When?");
  // Once under the turn, and once in the banner.
  await waitFor(() => expect(screen.getAllByText(BACKEND_DOWN)).toHaveLength(2));
});

test("an error event keeps the partial answer, shows the message, and leaves the turn out of the history", async () => {
  renderApp();
  ask("When?");
  backend.send({ type: "answer_delta", text: "Copper Falcon" });
  backend.send({
    type: "error",
    message:
      "Ollama is not reachable at http://localhost:11434. Start it with `brew services start ollama`.",
  });
  expect(await screen.findByText(/brew services start ollama/)).toBeTruthy();
  expect(screen.getByText("Copper Falcon")).toBeTruthy();
  await waitFor(() => expect(backend.healthCalls).toBe(2)); // on load, and after the failure
  ask("Again?");
  expect(backend.chatRequests[1]?.history).toEqual([]);
});

test("a stream that ends without done says the connection broke", async () => {
  renderApp();
  ask("When?");
  backend.send({ type: "answer_delta", text: "Half" });
  backend.end();
  expect(await screen.findByText(CONNECTION_LOST)).toBeTruthy();
  expect(screen.getByText("Half")).toBeTruthy();
});

test("Stop ends the answer and keeps it out of the history", async () => {
  renderApp();
  ask("When?");
  fireEvent.click(await screen.findByRole("button", { name: "Stop" }));
  expect(backend.lastSignal?.aborted).toBe(true);
  expect(await screen.findByText("Stopped.")).toBeTruthy();
  expect(screen.queryByText("Thinking…")).toBeNull();
  ask("Again?");
  expect(backend.chatRequests[1]?.history).toEqual([]);
});

test("New chat in the middle of an answer stops the request and clears the page", async () => {
  renderApp();
  ask("When?");
  backend.send({ type: "answer_delta", text: "Copper" });
  await screen.findByText("Copper");
  fireEvent.click(screen.getByRole("button", { name: "New chat" }));
  expect(backend.lastSignal?.aborted).toBe(true);
  expect(screen.queryByText("Copper")).toBeNull();
  expect(screen.getByRole("button", { name: EXAMPLES[0] })).toBeTruthy();
});

test("a refused question shows why", async () => {
  backend = installFakeBackend({
    chat: { status: 422, body: { detail: [{ msg: "String should have at most 2000 characters" }] } },
  });
  renderApp();
  ask("When?");
  expect(
    await screen.findByText(
      "The question wasn't accepted: String should have at most 2000 characters.",
    ),
  ).toBeTruthy();
});
