/**
 * A fake backend for the page tests: it replaces `fetch`, so no server runs. Each chat
 * request gets a stream the test writes to with `send`, one event at a time. Each list
 * request gets what `answerList` returns for it.
 */
import { vi } from "vitest";
import type { ChatEvent, ChatRequest, HealthReport } from "../api/types";

export const PASSING_REPORT: HealthReport = {
  ok: true,
  chat_model: "qwen3:8b",
  checks: [
    { name: "Database", ok: true, message: "Connected. 6 titles." },
    { name: "Ollama", ok: true, message: "Running at http://localhost:11434." },
    { name: "Chat model", ok: true, message: "qwen3:8b is pulled." },
    { name: "Embedding model", ok: true, message: "nomic-embed-text:v1.5 is pulled." },
  ],
};

export interface FakeBackend {
  /** What `/api/health` answers next. A test may change it between checks. */
  health: HealthReport | "down";
  chatRequests: ChatRequest[];
  healthCalls: number;
  /** The latest chat request's abort signal. */
  lastSignal: AbortSignal | null;
  /** Sends one event on the latest chat stream. */
  send(event: ChatEvent): void;
  /** Sends raw text on the latest chat stream. */
  sendText(text: string): void;
  /** Closes the latest chat stream. */
  end(): void;
  /** Every list request (titles, characters, actors), in order, with its query. */
  listRequests: URL[];
  /** What a list request gets. A test may replace it; by default, an empty page. A promise
   * holds the answer back until the test resolves it. */
  answerList: (url: URL) => ListAnswer | Promise<ListAnswer>;
}

/** A list endpoint's answer: a status and JSON body, or "down" (Vite's 502). */
export type ListAnswer = { status: number; body: unknown } | "down";

/** A 200 answer with one page of `items`; `total` defaults to the number of items. */
export function listPage<Item>(
  items: Item[],
  options: { total?: number; offset?: number } = {},
): ListAnswer {
  const body = {
    items,
    total: options.total ?? items.length,
    offset: options.offset ?? 0,
    limit: 50,
  };
  return { status: 200, body };
}

const LIST_PATHS = ["/api/titles", "/api/characters", "/api/actors"];

export interface FakeBackendOptions {
  health?: HealthReport | "down";
  /** "down": every chat request gets a 502; otherwise this status and JSON body. */
  chat?: "down" | { status: number; body: unknown };
}

export function installFakeBackend(options: FakeBackendOptions = {}): FakeBackend {
  let stream: ReadableStreamDefaultController<Uint8Array> | null = null;
  const encoder = new TextEncoder();

  const backend: FakeBackend = {
    health: options.health ?? PASSING_REPORT,
    chatRequests: [],
    healthCalls: 0,
    lastSignal: null,
    send(event) {
      backend.sendText(`data: ${JSON.stringify(event)}\n\n`);
    },
    sendText(text) {
      if (stream === null) throw new Error("No chat request has been made yet.");
      stream.enqueue(encoder.encode(text));
    },
    end() {
      stream?.close();
    },
    listRequests: [],
    answerList: () => listPage([]),
  };

  function fakeFetch(url: string, init: RequestInit = {}): Promise<Response> {
    if (url === "/api/health") {
      backend.healthCalls += 1;
      if (backend.health === "down") return Promise.resolve(proxyDown());
      return Promise.resolve(json(backend.health.ok ? 200 : 503, backend.health));
    }
    if (url === "/api/chat") {
      backend.chatRequests.push(JSON.parse(init.body as string) as ChatRequest);
      backend.lastSignal = init.signal ?? null;
      if (options.chat === "down") return Promise.resolve(proxyDown());
      if (options.chat) return Promise.resolve(json(options.chat.status, options.chat.body));
      const body = new ReadableStream<Uint8Array>({
        start(controller) {
          stream = controller;
          // As with a real fetch, aborting the request breaks the stream being read.
          init.signal?.addEventListener("abort", () => {
            controller.error(new DOMException("The operation was aborted.", "AbortError"));
          });
        },
      });
      return Promise.resolve(
        new Response(body, { headers: { "content-type": "text/event-stream" } }),
      );
    }
    const parsed = new URL(url, "http://localhost:5173");
    if (LIST_PATHS.includes(parsed.pathname)) {
      backend.listRequests.push(parsed);
      return Promise.resolve(backend.answerList(parsed)).then((answer) =>
        answer === "down" ? proxyDown() : json(answer.status, answer.body),
      );
    }
    return Promise.reject(new Error(`The fake backend has no ${url}.`));
  }

  vi.stubGlobal("fetch", fakeFetch);
  return backend;
}

/** What Vite's dev server answers for /api when the backend isn't running. */
function proxyDown(): Response {
  return new Response("", { status: 502 });
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}
