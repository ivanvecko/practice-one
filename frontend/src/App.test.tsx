import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { BACKEND_DOWN } from "./api/chat";
import type { DoneEvent } from "./api/types";
import { type FakeBackend, installFakeBackend, listPage, PASSING_REPORT } from "./test/fakeBackend";
import { titleItem } from "./test/listItems";
import { renderApp } from "./test/renderApp";

let backend: FakeBackend;

beforeEach(() => {
  Element.prototype.scrollIntoView = vi.fn();
  backend = installFakeBackend();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function questionBox(): HTMLTextAreaElement {
  return screen.getByRole<HTMLTextAreaElement>("textbox", { name: "Question" });
}

function ask(text: string) {
  fireEvent.change(questionBox(), { target: { value: text } });
  fireEvent.keyDown(questionBox(), { key: "Enter" });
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

function link(name: RegExp): HTMLElement {
  return screen.getByRole("link", { name });
}

test("an answer keeps streaming while a list page is open, and the chat is still there when you come back", async () => {
  renderApp("/");
  ask("When did Copper Falcon come out?");
  backend.send({ type: "answer_delta", text: "Copper Falcon came out" });
  await screen.findByText("Copper Falcon came out");

  fireEvent.click(link(/Characters/));
  await screen.findByRole("heading", { name: "Characters" });
  backend.send({ type: "answer_delta", text: " in 2008." });
  backend.send(done({ answer: "Copper Falcon came out in 2008." }));

  fireEvent.click(link(/Chat/));
  expect(await screen.findByText("Copper Falcon came out in 2008.")).toBeTruthy();
  expect(screen.getByText("When did Copper Falcon come out?")).toBeTruthy();
  expect(backend.lastSignal?.aborted).toBe(false);
});

test("the Chat link shows that an answer is being written", async () => {
  renderApp("/");
  expect(within(link(/Chat/)).queryByTitle("An answer is being written")).toBeNull();

  ask("When did Copper Falcon come out?");
  expect(within(link(/Chat/)).getByTitle("An answer is being written")).toBeTruthy();

  backend.send(done());
  await waitFor(() =>
    expect(within(link(/Chat/)).queryByTitle("An answer is being written")).toBeNull(),
  );
});

test("a question being typed is still there after visiting a list page", async () => {
  renderApp("/");
  fireEvent.change(questionBox(), { target: { value: "Who plays Loki" } });

  fireEvent.click(link(/Actors/));
  await screen.findByRole("heading", { name: "Actors" });
  fireEvent.click(link(/Chat/));

  expect(questionBox().value).toBe("Who plays Loki");
  expect(backend.chatRequests).toHaveLength(0);
});

test("the health banner shows on the list pages too", async () => {
  const checks = PASSING_REPORT.checks.map((check) =>
    check.name === "Ollama" ? { ...check, ok: false, message: "Not reachable." } : check,
  );
  backend = installFakeBackend({ health: { ...PASSING_REPORT, ok: false, checks } });
  renderApp("/titles");
  const banner = await screen.findByRole("alert");
  expect(within(banner).getByText("Something the MCU Guide needs isn't working:")).toBeTruthy();
  expect(within(banner).getByText("Ollama: Not reachable.")).toBeTruthy();
});

test("when a list gets an answer again, the banner checks again and clears", async () => {
  backend = installFakeBackend({ health: "down" });
  backend.answerList = () => "down";
  renderApp("/titles");
  const listError = await screen.findByRole("button", { name: "Try again" });
  expect(screen.getByText("Something the MCU Guide needs isn't working:")).toBeTruthy();
  expect(screen.getAllByText(BACKEND_DOWN)).toHaveLength(2); // the banner and the list
  expect(backend.healthCalls).toBe(1);

  // The backend is started again, and the person presses Try again.
  backend.health = PASSING_REPORT;
  backend.answerList = () => listPage([titleItem()]);
  fireEvent.click(listError);
  await screen.findByRole("list", { name: "Titles" });
  await waitFor(() =>
    expect(screen.queryByText("Something the MCU Guide needs isn't working:")).toBeNull(),
  );
  expect(backend.healthCalls).toBe(2);
});

test("while nothing is wrong, a list's answer doesn't check the health again", async () => {
  backend.answerList = () => listPage([titleItem()]);
  renderApp("/titles");
  await screen.findByRole("list", { name: "Titles" });
  fireEvent.click(screen.getByRole("radio", { name: "Movies" }));
  await waitFor(() => expect(backend.listRequests).toHaveLength(2));
  await screen.findByRole("list", { name: "Titles" });
  expect(backend.healthCalls).toBe(1);
});
