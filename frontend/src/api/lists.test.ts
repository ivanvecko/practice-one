import { afterEach, expect, test, vi } from "vitest";
import { BACKEND_DOWN } from "./chat";
import { fetchActors, fetchCharacters, fetchTitles, ListRequestError } from "./lists";
import type { CharacterPage } from "./types";

afterEach(() => {
  vi.unstubAllGlobals();
});

/** Replaces `fetch` with one that answers every request with `answer()`. */
function stubFetch(answer: () => Response | Promise<Response>) {
  const fetch = vi.fn<typeof globalThis.fetch>(() => Promise.resolve(answer()));
  vi.stubGlobal("fetch", fetch);
  return fetch;
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

const page: CharacterPage = { items: [], total: 0, offset: 50, limit: 50 };

/** What the call threw, so a test can check its type and message. (An abort throws a
 * DOMException, which in the test environment isn't an `Error`, hence the cast.) */
async function failure(call: Promise<unknown>): Promise<Error> {
  try {
    await call;
  } catch (error) {
    return error as Error;
  }
  throw new Error("The call didn't fail.");
}

test("asks for a page with its parameters and returns the body", async () => {
  const fetch = stubFetch(() => json(200, page));
  const params = { q: "Mira & co", mcu_only: false, offset: 50, limit: 50 };
  expect(await fetchCharacters(params)).toEqual(page);
  expect(fetch.mock.calls[0]?.[0]).toBe(
    "/api/characters?q=Mira+%26+co&mcu_only=false&offset=50&limit=50",
  );
});

test("leaves out parameters with no value", async () => {
  const fetch = stubFetch(() => json(200, page));
  await fetchTitles({ mcu_only: true, kind: null, offset: 0, limit: 50 });
  await fetchActors({ q: "", offset: 0, limit: 50 });
  expect(fetch.mock.calls.map((call) => call[0])).toEqual([
    "/api/titles?mcu_only=true&offset=0&limit=50",
    "/api/actors?offset=0&limit=50",
  ]);
});

test("says the backend is down when fetch fails or the proxy answers 502", async () => {
  vi.stubGlobal("fetch", () => Promise.reject(new TypeError("Failed to fetch")));
  const refused = await failure(fetchActors({}));
  expect(refused).toBeInstanceOf(ListRequestError);
  expect(refused.message).toBe(BACKEND_DOWN);

  stubFetch(() => new Response("", { status: 502 }));
  expect((await failure(fetchActors({}))).message).toBe(BACKEND_DOWN);
});

test("shows the database's message for a 503", async () => {
  const detail =
    "Can't connect (connection refused). Is Postgres running? Start it with `brew services start postgresql@18`.";
  stubFetch(() => json(503, { detail }));
  expect((await failure(fetchTitles({}))).message).toBe(detail);
});

test("points at the backend's terminal for any other status", async () => {
  stubFetch(() => new Response("Internal Server Error", { status: 500 }));
  expect((await failure(fetchTitles({}))).message).toBe(
    "The backend answered with HTTP 500. Its terminal shows the details.",
  );
});

test("an abort passes through as it is", async () => {
  const controller = new AbortController();
  vi.stubGlobal("fetch", (_url: string, init: RequestInit) => {
    expect(init.signal).toBe(controller.signal);
    return Promise.reject(new DOMException("The operation was aborted.", "AbortError"));
  });
  controller.abort();
  const error = await failure(fetchTitles({}, controller.signal));
  expect(error.name).toBe("AbortError");
});
