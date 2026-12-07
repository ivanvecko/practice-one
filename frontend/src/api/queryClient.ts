import { QueryClient } from "@tanstack/react-query";

/**
 * The cache behind the list pages. TanStack Query keeps each answer under its query key
 * (the endpoint and its parameters), so a page seen a minute ago shows at once, much like a
 * SwiftUI view whose `.task(id:)` result is kept in a small cache keyed by that id.
 */
export function makeQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        // The backend runs on this computer: when it doesn't answer, asking again in a
        // second won't help. The page says what's wrong and offers "Try again" instead.
        retry: false,
        // Ask even when the browser says it's offline. By default TanStack Query holds every
        // request back until the network returns, but this backend runs on the same computer:
        // without Wi-Fi the lists would stay on "Loading…" while the backend works fine.
        networkMode: "always",
        // The lists change only when `make import` runs, so an answer stays fresh for
        // 5 minutes; within that, going back to a page asks the backend nothing.
        staleTime: 5 * 60_000,
      },
    },
  });
}
