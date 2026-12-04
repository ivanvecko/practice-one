/**
 * A fix for Vite's dev-server proxy, which forwards the page's /api requests to the backend.
 *
 * When the backend dies in the middle of an answer (a crash, or Ctrl-C on `make serve`), its
 * response stops before its end. Vite's proxy (http-proxy-3) passes the response on with a
 * plain pipe, which never closes the browser's side, so the page would wait forever. This
 * hook breaks the browser's connection too, as a direct connection would: the page then
 * says the connection broke.
 *
 * The types below name only what this file uses of Node's HTTP streams, because the
 * project doesn't install Node's own types.
 */

/** The backend's response, as the proxy receives it. */
export interface UpstreamResponse {
  /** True once the whole response has arrived. */
  readonly complete: boolean;
  on(event: "close", listener: () => void): unknown;
}

/** The response the proxy sends to the browser. */
export interface BrowserResponse {
  destroy(): void;
}

export interface ProxyEvents {
  on(
    event: "proxyRes",
    listener: (upstream: UpstreamResponse, request: unknown, browser: BrowserResponse) => void,
  ): unknown;
}

/** For the proxy's `configure` option in vite.config.ts. */
export function closeBrokenResponses(proxy: ProxyEvents): void {
  proxy.on("proxyRes", (upstream, _request, browser) => {
    upstream.on("close", () => {
      if (!upstream.complete) browser.destroy();
    });
  });
}
