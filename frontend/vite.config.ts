/// <reference types="vitest/config" />
import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";
import { closeBrokenResponses, type ProxyEvents } from "./devProxy.ts";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    strictPort: true,
    // The page asks its own origin for /api/...; Vite forwards those requests to the
    // backend (`make serve`). One origin for both, so the browser needs no CORS setup.
    proxy: {
      "/api": {
        target: "http://127.0.0.1:8000",
        // If the backend dies in the middle of an answer, the page hears of it (see devProxy.ts).
        // The cast: Vite's proxy gets `on` from Node's EventEmitter, whose types this project
        // doesn't install, so TypeScript can't see that method.
        configure: (proxy) => closeBrokenResponses(proxy as unknown as ProxyEvents),
      },
    },
  },
  test: { environment: "jsdom" },
});
