/**
 * The chat as plain data, and the one function that changes it. No React here, so the
 * tests can check every change without rendering anything.
 */
import type { ChatEvent, ChatSource, ChatTurn, DoneEvent, StepEvent } from "../api/types";

export type TurnStatus = "pending" | "done" | "failed" | "stopped";

/** One question and everything that came back for it. */
export interface Turn {
  id: number;
  question: string;
  steps: StepEvent[];
  answer: string;
  sources: ChatSource[];
  status: TurnStatus;
  error: string | null;
  done: DoneEvent | null;
}

export interface ChatState {
  turns: Turn[];
  nextId: number;
}

export const initialChatState: ChatState = { turns: [], nextId: 1 };

/** Everything that can happen to the chat. */
export type ChatAction =
  | { type: "asked"; question: string }
  | { type: "received"; event: ChatEvent }
  | { type: "ended" } // the stream closed
  | { type: "failed"; message: string }
  | { type: "stopped" }
  | { type: "reset" };

export const CONNECTION_LOST =
  "The connection to the backend broke before the answer was finished.";

/**
 * Returns the chat after `action`, without changing `state`: like a Swift struct's
 * `mutating func apply(_ action:)`, except that it hands back a new value.
 */
export function chatReducer(state: ChatState, action: ChatAction): ChatState {
  switch (action.type) {
    case "asked":
      return {
        turns: [...state.turns, newTurn(state.nextId, action.question)],
        nextId: state.nextId + 1,
      };
    case "reset":
      return initialChatState;
    default:
      return changePendingTurn(state, action);
  }
}

/** The conversation the backend gets with a new question: only the finished turns. */
export function historyOf(turns: Turn[]): ChatTurn[] {
  return turns
    .filter((turn) => turn.status === "done")
    .map((turn) => ({ question: turn.question, answer: turn.answer }));
}

function newTurn(id: number, question: string): Turn {
  return {
    id,
    question,
    steps: [],
    answer: "",
    sources: [],
    status: "pending",
    error: null,
    done: null,
  };
}

type TurnAction = Exclude<ChatAction, { type: "asked" } | { type: "reset" }>;

/** Applies `action` to the last turn while it's pending. Once a turn has ended (done,
 * failed or stopped), anything that still arrives for it is ignored. */
function changePendingTurn(state: ChatState, action: TurnAction): ChatState {
  const last = state.turns.at(-1);
  if (last?.status !== "pending") return state;
  return { ...state, turns: [...state.turns.slice(0, -1), changeTurn(last, action)] };
}

function changeTurn(turn: Turn, action: TurnAction): Turn {
  switch (action.type) {
    case "received":
      return receive(turn, action.event);
    case "ended":
      return { ...turn, status: "failed", error: CONNECTION_LOST };
    case "failed":
      return { ...turn, status: "failed", error: action.message };
    case "stopped":
      return { ...turn, status: "stopped" };
  }
}

function receive(turn: Turn, event: ChatEvent): Turn {
  switch (event.type) {
    case "step":
      return { ...turn, steps: [...turn.steps, event] };
    case "answer_delta":
      return { ...turn, answer: turn.answer + event.text };
    case "done":
      return { ...turn, answer: event.answer, sources: event.sources, done: event, status: "done" };
    case "error":
      return { ...turn, status: "failed", error: event.message };
    default:
      return unknownEvent(event, turn);
  }
}

/**
 * An event type this page has no case for: the turn stays as it was, instead of the page
 * breaking. The `never` parameter is the compile-time half: once every known event type
 * has a case above, only `never` is left here, so TypeScript refuses to compile while a
 * type from the generated schema is missing one (like a Swift `switch` that must be
 * exhaustive). The runtime half covers types that are newer than this page's copy of the
 * schema.
 */
function unknownEvent(_event: never, turn: Turn): Turn {
  return turn;
}
