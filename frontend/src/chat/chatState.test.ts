import { expect, test } from "vitest";
import type { ChatEvent, DoneEvent } from "../api/types";
import {
  type ChatAction,
  CONNECTION_LOST,
  chatReducer,
  historyOf,
  initialChatState,
} from "./chatState";

function apply(...actions: ChatAction[]) {
  return actions.reduce(chatReducer, initialChatState);
}

const done: DoneEvent = {
  type: "done",
  answer: "In 2008.",
  sources: [],
  incomplete: false,
  tool_rounds: 1,
  tool_calls: 1,
  prompt_tokens: 812,
  duration_s: 2.3,
};

test("a turn collects its events, and done gives it the final answer", () => {
  const state = apply(
    { type: "asked", question: "When?" },
    { type: "received", event: { type: "answer_delta", text: "In " } },
    { type: "received", event: { type: "answer_delta", text: "2008" } },
    { type: "received", event: done },
    { type: "ended" },
  );
  const [turn] = state.turns;
  expect(turn?.status).toBe("done");
  expect(turn?.answer).toBe("In 2008.");
  expect(historyOf(state.turns)).toEqual([{ question: "When?", answer: "In 2008." }]);
});

test("a stream that ends without done fails the turn, and only done turns are history", () => {
  const state = apply(
    { type: "asked", question: "When?" },
    { type: "received", event: { type: "answer_delta", text: "Half" } },
    { type: "ended" },
  );
  expect(state.turns[0]).toMatchObject({ status: "failed", error: CONNECTION_LOST, answer: "Half" });
  expect(historyOf(state.turns)).toEqual([]);
});

test("an event the page doesn't know leaves the turn as it was", () => {
  const asked = apply({ type: "asked", question: "When?" });
  // As if a newer backend sent an event type this page has no case for.
  const unknown = { type: "checking" } as unknown as ChatEvent;
  expect(chatReducer(asked, { type: "received", event: unknown })).toEqual(asked);
});

test("nothing changes a turn after it stopped", () => {
  const stopped = apply({ type: "asked", question: "When?" }, { type: "stopped" });
  const after = apply(
    { type: "asked", question: "When?" },
    { type: "stopped" },
    { type: "received", event: { type: "answer_delta", text: "late" } },
    { type: "failed", message: "late" },
  );
  expect(after).toEqual(stopped);
});
