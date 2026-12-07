import { onlineManager } from "@tanstack/react-query";
import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, type Mock, test, vi } from "vitest";
import { BACKEND_DOWN } from "../api/chat";
import { type FakeBackend, installFakeBackend, listPage } from "../test/fakeBackend";
import { titleItem } from "../test/listItems";
import { currentUrl, renderApp } from "../test/renderApp";

let backend: FakeBackend;
let scrollIntoView: Mock<Element["scrollIntoView"]>;

beforeEach(() => {
  backend = installFakeBackend();
  // jsdom doesn't lay out pages, so it has no scrollIntoView.
  scrollIntoView = vi.fn<Element["scrollIntoView"]>();
  Element.prototype.scrollIntoView = scrollIntoView;
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  // TanStack Query keeps the browser's online state in one global, shared by every test.
  onlineManager.setOnline(true);
});

function lastRequest(): URL {
  const url = backend.listRequests.at(-1);
  if (url === undefined) throw new Error("No list request was made.");
  return url;
}

/** The rows of the titles list, once it shows. */
async function findRows(): Promise<HTMLElement[]> {
  const list = await screen.findByRole("list", { name: "Titles" });
  return within(list).getAllByRole("listitem");
}

function button(name: string): HTMLButtonElement {
  return screen.getByRole<HTMLButtonElement>("button", { name });
}

/** 86 titles, 50 a page, named after their position. */
function eightySixTitles(url: URL) {
  const offset = Number(url.searchParams.get("offset"));
  const count = Math.max(0, Math.min(50, 86 - offset));
  const items = Array.from({ length: count }, (_, index) =>
    titleItem({ ref: `title:movie:${offset + index + 1}`, name: `Title ${offset + index + 1}` }),
  );
  return listPage(items, { total: 86, offset });
}

test("shows Loading…, then each title's poster, name and details", async () => {
  backend.answerList = () =>
    listPage([
      titleItem(),
      titleItem({
        ref: "title:show:2",
        kind: "show",
        name: "Quiet Town",
        season: 2,
        release_date: "2023-10-06",
        phase: 4,
        cover_url: null,
      }),
    ]);
  renderApp("/titles");
  expect(screen.getByRole("heading", { name: "Movies & shows" })).toBeTruthy();
  expect(screen.getByText("Loading…")).toBeTruthy();

  const [falcon, town] = await findRows();
  expect(within(falcon!).getByText("Copper Falcon")).toBeTruthy();
  expect(within(falcon!).getByText("Movie · May 2, 2008 · Phase 1 · MCU")).toBeTruthy();
  const poster = falcon!.querySelector("img");
  expect(poster?.getAttribute("src")).toBe("https://images.test/copper-falcon.jpg");
  expect(poster?.getAttribute("loading")).toBe("lazy");
  expect(poster?.getAttribute("referrerpolicy")).toBe("no-referrer");
  expect(within(town!).getByText("Show, season 2 · Oct 6, 2023 · Phase 4 · MCU")).toBeTruthy();
  expect(screen.getByText("1–2 of 2")).toBeTruthy();
  expect(screen.queryByText("Loading…")).toBeNull();
});

test("asks for MCU titles of both kinds, 50 at a time, by default", async () => {
  renderApp("/titles");
  await waitFor(() => expect(backend.listRequests).toHaveLength(1));
  const request = lastRequest();
  expect(request.pathname).toBe("/api/titles");
  expect(request.searchParams.get("mcu_only")).toBe("true");
  expect(request.searchParams.has("kind")).toBe(false);
  expect(request.searchParams.get("offset")).toBe("0");
  expect(request.searchParams.get("limit")).toBe("50");
});

test("unticking MCU only asks for every continuity, from page 1", async () => {
  backend.answerList = eightySixTitles;
  renderApp("/titles?page=2");
  await findRows();
  expect(lastRequest().searchParams.get("offset")).toBe("50");

  fireEvent.click(screen.getByRole("checkbox", { name: "MCU only" }));
  await waitFor(() => expect(lastRequest().searchParams.get("mcu_only")).toBe("false"));
  expect(lastRequest().searchParams.get("offset")).toBe("0");
  expect(currentUrl()).toBe("/titles?mcu=all");
  expect(screen.getByRole<HTMLInputElement>("checkbox", { name: "MCU only" }).checked).toBe(false);
});

test("the Movies and Shows choices ask for that kind", async () => {
  renderApp("/titles");
  await screen.findByText("No titles match these filters.");

  fireEvent.click(screen.getByRole("radio", { name: "Shows" }));
  await waitFor(() => expect(lastRequest().searchParams.get("kind")).toBe("show"));
  expect(currentUrl()).toBe("/titles?kind=show");

  fireEvent.click(screen.getByRole("radio", { name: "All" }));
  await waitFor(() => expect(currentUrl()).toBe("/titles"));
  expect(screen.getByRole<HTMLInputElement>("radio", { name: "All" }).checked).toBe(true);
  // Both kinds were asked for first, and that answer is still fresh in the cache.
  expect(backend.listRequests).toHaveLength(2);
  expect(backend.listRequests[0]?.searchParams.has("kind")).toBe(false);
});

test("an upcoming title and an undated one say so", async () => {
  backend.answerList = () =>
    listPage([
      titleItem({ ref: "title:movie:7", name: "Next Year", release_date: "2026-12-18", upcoming: true }),
      titleItem({ ref: "title:movie:8", name: "Someday", release_date: null, upcoming: true }),
      titleItem({ ref: "title:movie:9", name: "Old Times", continuity: "Old Falcon Trilogy", phase: null }),
    ]);
  renderApp("/titles");
  const [next, someday, old] = await findRows();
  expect(within(next!).getByText("Upcoming")).toBeTruthy();
  expect(within(next!).getByText("Movie · Dec 18, 2026 · Phase 1 · MCU")).toBeTruthy();
  expect(within(someday!).getByText("Upcoming")).toBeTruthy();
  expect(within(someday!).getByText("Movie · Date not announced · Phase 1 · MCU")).toBeTruthy();
  expect(within(old!).queryByText("Upcoming")).toBeNull();
  expect(within(old!).getByText("Movie · May 2, 2008 · Old Falcon Trilogy")).toBeTruthy();
});

test("a missing or broken poster shows the placeholder", async () => {
  backend.answerList = () =>
    listPage([titleItem({ ref: "title:movie:1", cover_url: null }), titleItem({ ref: "title:movie:2" })]);
  renderApp("/titles");
  const [missing, broken] = await findRows();
  expect(missing!.querySelector("img")).toBeNull();
  expect(missing!.querySelector(".thumb.placeholder")).toBeTruthy();

  fireEvent.error(broken!.querySelector("img")!);
  expect(broken!.querySelector("img")).toBeNull();
  expect(broken!.querySelector(".thumb.placeholder")).toBeTruthy();
});

test("a poster that's missing or doesn't load gives way to the Wikipedia image", async () => {
  const wikipedia = "https://upload.wikimedia.test/thumb/Copper_Falcon_poster.jpg";
  backend.answerList = () =>
    listPage([
      titleItem({ ref: "title:movie:1", cover_url: null, lead_image_url: wikipedia }),
      titleItem({ ref: "title:movie:2", lead_image_url: wikipedia }),
    ]);
  renderApp("/titles");
  const [noCover, broken] = await findRows();
  expect(noCover!.querySelector("img")?.getAttribute("src")).toBe(wikipedia);

  const cover = broken!.querySelector("img")!;
  expect(cover.getAttribute("src")).toBe("https://images.test/copper-falcon.jpg");
  fireEvent.error(cover);
  expect(broken!.querySelector("img")?.getAttribute("src")).toBe(wikipedia);
  fireEvent.error(broken!.querySelector("img")!); // the Wikipedia image doesn't load either
  expect(broken!.querySelector("img")).toBeNull();
  expect(broken!.querySelector(".thumb.placeholder")).toBeTruthy();
});

test("Next and Previous move through the pages", async () => {
  backend.answerList = eightySixTitles;
  renderApp("/titles");
  await findRows();
  expect(screen.getByText("1–50 of 86")).toBeTruthy();
  expect(screen.getByText("Page 1 of 2")).toBeTruthy();
  expect(button("Previous").disabled).toBe(true);

  fireEvent.click(button("Next"));
  expect(scrollIntoView).toHaveBeenCalledWith({ block: "start" });
  expect(await screen.findByText("51–86 of 86")).toBeTruthy();
  expect(lastRequest().searchParams.get("offset")).toBe("50");
  expect(button("Next").disabled).toBe(true);
  expect(currentUrl()).toBe("/titles?page=2");

  fireEvent.click(button("Previous"));
  expect(await screen.findByText("1–50 of 86")).toBeTruthy();
  expect(currentUrl()).toBe("/titles");
});

test("a page past the end offers the first page, and a page that isn't a number is page 1", async () => {
  backend.answerList = eightySixTitles;
  renderApp("/titles?page=9");
  expect(await screen.findByText("Nothing on page 9.")).toBeTruthy();
  expect(lastRequest().searchParams.get("offset")).toBe("400");

  fireEvent.click(button("Go to the first page"));
  expect(await screen.findByText("1–50 of 86")).toBeTruthy();
  expect(lastRequest().searchParams.get("offset")).toBe("0");
  cleanup();

  backend.listRequests = [];
  renderApp("/titles?page=abc");
  expect(await screen.findByText("1–50 of 86")).toBeTruthy();
  expect(lastRequest().searchParams.get("offset")).toBe("0");
});

test("says when no titles match", async () => {
  renderApp("/titles");
  expect(await screen.findByText("No titles match these filters.")).toBeTruthy();
});

test("says the backend is down, and Try again asks again", async () => {
  backend.answerList = () => "down";
  renderApp("/titles");
  const alert = await screen.findByRole("alert");
  expect(within(alert).getByText(BACKEND_DOWN)).toBeTruthy();

  backend.answerList = () => listPage([titleItem()]);
  fireEvent.click(within(alert).getByRole("button", { name: "Try again" }));
  expect(await findRows()).toHaveLength(1);
  expect(screen.queryByText(BACKEND_DOWN)).toBeNull();
});

test("shows the database's message when Postgres is down", async () => {
  const detail =
    "Can't connect (connection refused). Is Postgres running? Start it with `brew services start postgresql@18`.";
  backend.answerList = () => ({ status: 503, body: { detail } });
  renderApp("/titles");
  expect(await screen.findByText(detail)).toBeTruthy();
});

test("the list still asks the backend while the browser says it's offline", async () => {
  // The backend runs on this computer, so a lost Wi-Fi connection doesn't matter to it.
  backend.answerList = () => listPage([titleItem()]);
  renderApp("/");
  window.dispatchEvent(new Event("offline"));
  fireEvent.click(screen.getByRole("link", { name: "Movies & shows" }));
  expect(await findRows()).toHaveLength(1);
});
