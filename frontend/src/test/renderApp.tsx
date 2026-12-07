/** Renders the whole app at a path, the way the page tests use it. */
import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
import { MemoryRouter, useLocation } from "react-router";
import { App } from "../App";
import { makeQueryClient } from "../api/queryClient";

/** The App at `path`, with a fresh cache, so no test sees another test's answers. */
export function renderApp(path = "/"): void {
  render(
    <QueryClientProvider client={makeQueryClient()}>
      <MemoryRouter initialEntries={[path]}>
        <App />
        <CurrentUrl />
      </MemoryRouter>
    </QueryClientProvider>,
  );
}

/** The address the app is at now: its path and query, for example "/titles?page=2". */
export function currentUrl(): string {
  return screen.getByTestId("url").textContent;
}

function CurrentUrl() {
  const location = useLocation();
  return (
    <output data-testid="url" hidden>
      {location.pathname + location.search}
    </output>
  );
}
