import { SseParser } from "./sse";
import type { ChatEvent, ChatRequest, ValidationErrors } from "./types";

export const BACKEND_DOWN =
  "Can't reach the MCU Guide backend. Start it with `make serve`, then ask again.";

/** A request that failed before the stream began. Its message is written for people. */
export class ChatRequestError extends Error {
  name = "ChatRequestError";
}

/**
 * Asks the backend a question, and yields the events of the answer as they arrive.
 * Aborting `signal` stops the request; the backend then stops the turn.
 *
 * An async generator, like a Swift `AsyncThrowingStream`: the caller reads it with
 * `for await (const event of streamChat(...))`.
 */
export async function* streamChat(
  request: ChatRequest,
  signal: AbortSignal,
): AsyncGenerator<ChatEvent> {
  const response = await post(request, signal);
  if (!response.ok) throw await requestError(response);
  if (response.body === null) return; // no body: the caller sees a stream that ended early

  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  const parser = new SseParser();
  // Like Swift's `for try await line in bytes.lines`: each read waits for the next piece
  // the server sends, and `done` comes when it closes the stream. The decoder joins a
  // character whose bytes were split between two pieces.
  for (;;) {
    const { done, value } = await reader.read();
    if (done) return;
    for (const data of parser.push(value)) {
      yield JSON.parse(data) as ChatEvent;
    }
  }
}

async function post(request: ChatRequest, signal: AbortSignal): Promise<Response> {
  try {
    return await fetch("/api/chat", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(request),
      signal,
    });
  } catch (error) {
    if (signal.aborted) throw error; // stopped on purpose: not a problem to report
    throw new ChatRequestError(BACKEND_DOWN); // nothing answered at all
  }
}

async function requestError(response: Response): Promise<ChatRequestError> {
  // Vite's dev server answers 502 or 504 for the backend when the backend isn't running.
  if (response.status === 502 || response.status === 504) {
    return new ChatRequestError(BACKEND_DOWN);
  }
  if (response.status === 422) {
    const body = (await response.json()) as ValidationErrors;
    const reason = body.detail?.[0]?.msg ?? "it isn't valid";
    return new ChatRequestError(`The question wasn't accepted: ${reason}.`);
  }
  return new ChatRequestError(
    `The backend answered with HTTP ${response.status}. Its terminal shows the details.`,
  );
}
