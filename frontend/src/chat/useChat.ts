import { useEffect, useReducer, useRef, useState } from "react";
import { ChatRequestError, streamChat } from "../api/chat";
import {
  CONNECTION_LOST,
  chatReducer,
  historyOf,
  initialChatState,
  type Turn,
  type TurnStatus,
} from "./chatState";

export interface Chat {
  turns: Turn[];
  /** An answer is on its way. */
  pending: boolean;
  /** Asks a question. Resolves with how its turn ended. */
  ask: (question: string) => Promise<TurnStatus>;
  /** Stops the answer on its way. */
  stop: () => void;
  /** Stops any answer on its way and clears the chat. */
  newChat: () => void;
  /** The question being typed, kept here so it survives a visit to another page. */
  draft: string;
  setDraft: (text: string) => void;
}

/** The chat's state, and the requests that change it. */
export function useChat(): Chat {
  // `useReducer` keeps the state between renders; `dispatch(action)` runs `chatReducer`
  // and re-renders. Like a Swift struct with one `mutating func`: every change to the chat
  // is a named action, and only the reducer applies it.
  const [state, dispatch] = useReducer(chatReducer, initialChatState);
  // The request on its way. A ref holds a value across renders without causing one.
  const request = useRef<AbortController | null>(null);
  const [draft, setDraft] = useState("");

  // The cleanup runs when the app goes away and stops the request, as SwiftUI cancels a
  // view's `.task` when the view disappears. (The App owns the chat, so moving between
  // pages doesn't run it.)
  useEffect(() => () => request.current?.abort(), []);

  async function ask(question: string): Promise<TurnStatus> {
    const body = { history: historyOf(state.turns), question };
    const controller = new AbortController();
    request.current = controller;
    dispatch({ type: "asked", question });
    try {
      for await (const event of streamChat(body, controller.signal)) {
        if (controller.signal.aborted) return "stopped";
        dispatch({ type: "received", event });
        // `done` and `error` are a turn's last events: no need to wait for the stream to close.
        if (event.type === "done") return "done";
        if (event.type === "error") return "failed";
      }
      dispatch({ type: "ended" }); // the stream closed before the turn's last event
      return "failed";
    } catch (error) {
      if (controller.signal.aborted) return "stopped"; // Stop or New chat already said so
      const message = error instanceof ChatRequestError ? error.message : CONNECTION_LOST;
      dispatch({ type: "failed", message });
      return "failed";
    }
  }

  function stop(): void {
    request.current?.abort();
    dispatch({ type: "stopped" });
  }

  function newChat(): void {
    request.current?.abort();
    dispatch({ type: "reset" });
  }

  const pending = state.turns.at(-1)?.status === "pending";
  return { turns: state.turns, pending, ask, stop, newChat, draft, setDraft };
}
