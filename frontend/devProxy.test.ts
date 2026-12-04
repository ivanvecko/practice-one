// @vitest-environment node
// This test runs a real Vite dev server and a real backend stand-in, so it needs Node, not
// the browser stand-in the page's tests use.
import { createServer, get as httpGet, type Server } from "node:http";
import { afterEach, expect, test } from "vitest";
import { createServer as createViteServer, type ViteDevServer } from "vite";
import { closeBrokenResponses } from "./devProxy.ts";

const running: { close: () => Promise<void> }[] = [];

afterEach(async () => {
  await Promise.all(running.splice(0).map((server) => server.close()));
});

/** A stand-in for `make serve`: it sends the first event, then the last one, or it dies
 * in between (its connection drops). */
async function startBackend(dies: boolean): Promise<string> {
  const server = createServer((_request, response) => {
    response.writeHead(200, { "content-type": "text/event-stream" });
    response.write("data: first\n\n", () => {
      if (dies) response.socket?.destroy();
      else response.end("data: last\n\n");
    });
  });
  await new Promise<void>((resolve) => server.listen(0, "127.0.0.1", resolve));
  running.push({ close: () => closeServer(server) });
  return urlOf(server);
}

/** Vite's dev server, forwarding /api to `backend` with the hook, as vite.config.ts does. */
async function startVite(backend: string): Promise<string> {
  const vite: ViteDevServer = await createViteServer({
    configFile: false,
    logLevel: "silent",
    appType: "custom",
    optimizeDeps: { noDiscovery: true },
    server: {
      host: "127.0.0.1",
      port: 0,
      watch: null,
      ws: false,
      proxy: { "/api": { target: backend, configure: closeBrokenResponses } },
    },
  });
  await vite.listen();
  running.push({ close: () => vite.close() });
  if (vite.httpServer === null) throw new Error("Vite started without an HTTP server");
  return urlOf(vite.httpServer);
}

function urlOf(server: Pick<Server, "address">): string {
  const address = server.address();
  if (address === null || typeof address === "string") throw new Error("not a TCP server");
  return `http://127.0.0.1:${address.port}`;
}

function closeServer(server: Server): Promise<void> {
  server.closeAllConnections();
  return new Promise((resolve) => server.close(() => resolve()));
}

/** Asks Vite for an answer and reads it the way a browser does: it counts as whole only
 * when its end arrives, not when the connection closes. (Node's `fetch` would count the
 * broken answer as whole, because on a `connection: close` response it takes whatever
 * arrived as the full body. Browsers and curl don't.) */
function ask(url: string): Promise<{ body: string; whole: boolean }> {
  return new Promise((resolve, reject) => {
    const request = httpGet(url, (response) => {
      let body = "";
      response.setEncoding("utf8");
      response.on("data", (chunk: string) => {
        body += chunk;
      });
      response.on("close", () => {
        clearTimeout(timer);
        resolve({ body, whole: response.complete });
      });
    });
    // Without the hook the answer never ends; this turns the wait into a failure.
    const timer = setTimeout(() => {
      reject(new Error("The answer neither ended nor broke within 2 s"));
      request.destroy();
    }, 2_000);
    request.on("error", (error) => {
      clearTimeout(timer);
      reject(error);
    });
  });
}

test("breaks the browser's connection when the backend dies in the middle of an answer", async () => {
  const vite = await startVite(await startBackend(true));
  expect(await ask(`${vite}/api/chat`)).toEqual({ body: "data: first\n\n", whole: false });
});

test("passes a whole answer on unchanged", async () => {
  const vite = await startVite(await startBackend(false));
  expect(await ask(`${vite}/api/chat`)).toEqual({
    body: "data: first\n\ndata: last\n\n",
    whole: true,
  });
});
