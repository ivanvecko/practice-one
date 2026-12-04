import { expect, test, vi } from "vitest";
import { closeBrokenResponses, type ProxyEvents, type UpstreamResponse } from "./devProxy";

/** A stand-in for Vite's proxy: it hands `closeBrokenResponses` one response, then closes it. */
function proxyAnswering(complete: boolean) {
  const proxyResListeners: Parameters<ProxyEvents["on"]>[1][] = [];
  const closeListeners: (() => void)[] = [];
  const upstream: UpstreamResponse = {
    complete,
    on: (_event, listener) => closeListeners.push(listener),
  };
  const browser = { destroy: vi.fn() };

  closeBrokenResponses({ on: (_event, listener) => proxyResListeners.push(listener) });
  for (const listener of proxyResListeners) listener(upstream, {}, browser);
  for (const listener of closeListeners) listener();
  return browser;
}

test("breaks the browser's connection when the backend's response stops before its end", () => {
  expect(proxyAnswering(false).destroy).toHaveBeenCalledOnce();
});

test("leaves a response that arrived whole alone", () => {
  expect(proxyAnswering(true).destroy).not.toHaveBeenCalled();
});
