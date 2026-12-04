/**
 * A fix for Vite's dev-server proxy, which forwards the page's /api requests to the backend.
 *
 * When the backend dies in the middle of an answer (a crash, or Ctrl-C on `make serve`), its
 * response stops before its end. Vite's proxy (http-proxy-3) passes the response on with a
 * plain pipe, which never closes the browser's side, so the page would wait forever. This
 * hook breaks the browser's connection too, as a direct connection would: the page then
 * says the connection broke.
 */

import type { HttpProxy } from "vite";

/** For the proxy's `configure` option in vite.config.ts. */
export function closeBrokenResponses(proxy: HttpProxy.ProxyServer): void {
  // `upstream` is the backend's response as the proxy receives it; `browser` is the
  // response the proxy sends on. `complete` is true once the whole response has arrived.
  proxy.on("proxyRes", (upstream, _request, browser) => {
    upstream.on("close", () => {
      if (!upstream.complete) browser.destroy();
    });
  });
}
