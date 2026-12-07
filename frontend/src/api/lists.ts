import { BACKEND_DOWN } from "./chat";
import type {
  ActorPage,
  ActorParams,
  CharacterPage,
  CharacterParams,
  ErrorDetail,
  TitlePage,
  TitleParams,
} from "./types";

/** A list request that failed. Its message is written for people. */
export class ListRequestError extends Error {
  name = "ListRequestError";
}

/** One page of movies and shows. `signal` cancels the request (TanStack Query passes one). */
export function fetchTitles(params: TitleParams, signal?: AbortSignal): Promise<TitlePage> {
  return getJson<TitlePage>("/api/titles", params, signal);
}

/** One page of characters. */
export function fetchCharacters(
  params: CharacterParams,
  signal?: AbortSignal,
): Promise<CharacterPage> {
  return getJson<CharacterPage>("/api/characters", params, signal);
}

/** One page of actors. */
export function fetchActors(params: ActorParams, signal?: AbortSignal): Promise<ActorPage> {
  return getJson<ActorPage>("/api/actors", params, signal);
}

type QueryValue = string | number | boolean | null | undefined;

/**
 * GETs `path` with `params` as its query, and returns the JSON body. A parameter with no
 * value (`undefined`, `null` or `""`) is left out, so the backend uses its default.
 */
async function getJson<Body>(
  path: string,
  params: Record<string, QueryValue>,
  signal?: AbortSignal,
): Promise<Body> {
  const query = new URLSearchParams();
  for (const [name, value] of Object.entries(params)) {
    if (value !== undefined && value !== null && value !== "") query.set(name, String(value));
  }
  const url = query.size > 0 ? `${path}?${query.toString()}` : path;

  let response: Response;
  try {
    response = await fetch(url, { signal });
  } catch (error) {
    if (signal?.aborted) throw error; // cancelled on purpose: not a problem to report
    throw new ListRequestError(BACKEND_DOWN); // nothing answered at all
  }
  if (!response.ok) throw await requestError(response);
  return (await response.json()) as Body;
}

async function requestError(response: Response): Promise<ListRequestError> {
  // Vite's dev server answers 502 or 504 for the backend when the backend isn't running.
  if (response.status === 502 || response.status === 504) {
    return new ListRequestError(BACKEND_DOWN);
  }
  // 503: the backend runs, but the database doesn't. Its message says how to start it.
  if (response.status === 503) {
    const body = (await response.json().catch(() => null)) as ErrorDetail | null;
    if (typeof body?.detail === "string") return new ListRequestError(body.detail);
  }
  return new ListRequestError(
    `The backend answered with HTTP ${response.status}. Its terminal shows the details.`,
  );
}
