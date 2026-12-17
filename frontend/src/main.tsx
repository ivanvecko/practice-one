import { QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import { App } from "./App";
import { makeQueryClient } from "./api/queryClient";
import "./styles.css";

const root = document.getElementById("root");
if (root === null) throw new Error("index.html has no element with the id root.");

// One cache for the whole app, made once, outside any component's render.
const queryClient = makeQueryClient();

// StrictMode runs extra checks while developing (for example, it mounts every component
// twice to show effects that don't clean up after themselves).
createRoot(root).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <BrowserRouter>
        <App />
      </BrowserRouter>
    </QueryClientProvider>
  </StrictMode>,
);
