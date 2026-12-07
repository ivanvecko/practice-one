import { afterEach, expect, test, vi } from "vitest";
import { BACKEND_DOWN, ChatRequestError, streamChat } from "./chat";
import { fetchHealth } from "./health";
import type { ChatEvent, HealthReport } from "./types";

afterEach(() => {
  vi.unstubAllGlobals();
});

/** Replaces `fetch` with one that answers every request with `answer()`. */
function stubFetch(answer: () => Response | Promise<Response>) {
  const fetch = vi.fn<typeof globalThis.fetch>(() => Promise.resolve(answer()));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

/** A 200 event stream whose body arrives in exactly these pieces. */
function streamOf(chunks: Uint8Array[]): Response {
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) controller.enqueue(chunk);
      controller.close();
    },
  });
  return new Response(body, { headers: { "content-type": "text/event-stream" } });
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

async function collect(events: AsyncGenerator<ChatEvent>): Promise<ChatEvent[]> {
  const all: ChatEvent[] = [];
  for await (const event of events) all.push(event);
  return all;
}

function ask(question = "Who?", signal = new AbortController().signal) {
  return collect(streamChat({ history: [], question }, signal));
}

test("posts the request and yields each event, even when chunks split an event or a character", async () => {
  const bytes = new TextEncoder().encode(
    'data: {"type":"answer_delta","text":"Mira — é"}\n\n: ping\n\ndata: {"type":"answer_delta","text":"!"}\n\n',
  );
  const insideDash = bytes.indexOf(0xe2) + 1; // after the first of the three bytes of "—"
  const fetch = stubFetch(() =>
    streamOf([bytes.slice(0, 20), bytes.slice(20, insideDash), bytes.slice(insideDash)]),
  );

  expect(await ask()).toEqual([
    { type: "answer_delta", text: "Mira — é" },
    { type: "answer_delta", text: "!" },
  ]);
  const [url, init] = fetch.mock.calls[0] ?? [];
  expect(url).toBe("/api/chat");
  expect(init?.method).toBe("POST");
  expect(init?.headers).toEqual({ "content-type": "application/json" });
  expect(init?.body).toBe(JSON.stringify({ history: [], question: "Who?" }));
});

test("says the backend is down when fetch fails or the proxy answers 502 or 504", async () => {
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));
  await expect(ask()).rejects.toEqual(new ChatRequestError(BACKEND_DOWN));
  for (const status of [502, 504]) {
    stubFetch(() => new Response("", { status }));
    await expect(ask()).rejects.toEqual(new ChatRequestError(BACKEND_DOWN));
  }
});

test("passes an abort on instead of saying the backend is down", async () => {
  const controller = new AbortController();
  controller.abort();
  vi.stubGlobal("fetch", () => Promise.reject(new DOMException("Aborted", "AbortError")));
  await expect(ask("Who?", controller.signal)).rejects.toHaveProperty("name", "AbortError");
});

test("explains a refused question", async () => {
  stubFetch(() => json(422, { detail: [{ msg: "String should have at most 2000 characters" }] }));
  await expect(ask()).rejects.toEqual(
    new ChatRequestError("The question wasn't accepted: String should have at most 2000 characters."),
  );
});

test("names any other status and points at the backend's terminal", async () => {
  stubFetch(() => new Response("Internal Server Error", { status: 500 }));
  await expect(ask()).rejects.toEqual(
    new ChatRequestError("The backend answered with HTTP 500. Its terminal shows the details."),
  );
});

test("fetchHealth reads the report for 200 and 503, and says unreachable otherwise", async () => {
  const report: HealthReport = {
    ok: false,
    chat_model: "qwen3:8b",
    checks: [{ name: "Ollama", ok: false, message: "Not reachable." }],
  };
  for (const status of [200, 503]) {
    stubFetch(() => json(status, report));
    expect(await fetchHealth()).toEqual({ kind: "report", report });
  }
  stubFetch(() => new Response("", { status: 502 }));
  expect(await fetchHealth()).toEqual({ kind: "unreachable", message: BACKEND_DOWN });
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));
  expect(await fetchHealth()).toEqual({ kind: "unreachable", message: BACKEND_DOWN });
});
