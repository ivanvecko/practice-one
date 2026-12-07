import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import {
  type FakeBackend,
  installFakeBackend,
  type ListAnswer,
  listPage,
} from "../test/fakeBackend";
import { characterItem } from "../test/listItems";
import { currentUrl, renderApp } from "../test/renderApp";

let backend: FakeBackend;

beforeEach(() => {
  backend = installFakeBackend();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
});

function lastRequest(): URL {
  const url = backend.listRequests.at(-1);
  if (url === undefined) throw new Error("No list request was made.");
  return url;
}

/** The rows of the characters list, once it shows. */
async function findRows(): Promise<HTMLElement[]> {
  const list = await screen.findByRole("list", { name: "Characters" });
  return within(list).getAllByRole("listitem");
}

function searchBox(): Promise<HTMLInputElement> {
  return screen.findByRole<HTMLInputElement>("searchbox", { name: "Search characters" });
}

function searches(): URL[] {
  return backend.listRequests.filter((url) => url.searchParams.has("q"));
}

test("shows each character's image, name, alias and who played them", async () => {
  backend.answerList = () =>
    listPage([
      characterItem(),
      characterItem({ ref: "character:9", name: "Nobody Yet", alias: null, actors: [] }),
    ]);
  renderApp("/characters");
  expect(screen.getByRole("heading", { name: "Characters" })).toBeTruthy();

  const [mira, nobody] = await findRows();
  expect(within(mira!).getByText("Mira Vale")).toBeTruthy();
  expect(within(mira!).getByText("Copper Falcon")).toBeTruthy();
  expect(within(mira!).getByText("Played by Rowan Pike, Ellis Thorne")).toBeTruthy();
  expect(within(mira!).queryByText("MCU")).toBeNull();
  expect(mira!.querySelector("img")?.getAttribute("src")).toBe("https://images.test/mira-vale.jpg");
  expect(within(nobody!).getByText("Nobody Yet")).toBeTruthy();
  expect(within(nobody!).queryByText(/Played by/)).toBeNull();
});

test("sends one search after typing stops, and starts again from page 1", async () => {
  renderApp("/characters?page=3");
  const box = await searchBox();
  fireEvent.change(box, { target: { value: "m" } });
  fireEvent.change(box, { target: { value: "mira " } });
  await waitFor(() => expect(lastRequest().searchParams.get("q")).toBe("mira"));
  expect(searches()).toHaveLength(1);
  expect(lastRequest().searchParams.get("offset")).toBe("0");
  expect(currentUrl()).toBe("/characters?q=mira");
  expect(box.value).toBe("mira ");
});

test("says when no character matches the search", async () => {
  renderApp("/characters?q=zzz");
  expect(await screen.findByText("No characters match “zzz”.")).toBeTruthy();
  expect(lastRequest().searchParams.get("q")).toBe("zzz");
});

test("unticking MCU only asks for every continuity, and a character outside the MCU names it", async () => {
  backend.answerList = (url) =>
    url.searchParams.get("mcu_only") === "false"
      ? listPage([characterItem({ ref: "character:2", continuity: "Old Falcon Trilogy", is_mcu: false })])
      : listPage([characterItem()]);
  renderApp("/characters");
  expect(lastRequest().searchParams.get("mcu_only")).toBe("true");
  await findRows();
  expect(screen.queryByText("Old Falcon Trilogy")).toBeNull();

  fireEvent.click(screen.getByRole("checkbox", { name: "MCU only" }));
  expect(await screen.findByText("Old Falcon Trilogy")).toBeTruthy();
  expect(lastRequest().searchParams.get("mcu_only")).toBe("false");
  expect(currentUrl()).toBe("/characters?mcu=all");
});

test("the box shows the URL's search, and the header link clears it", async () => {
  renderApp("/characters?q=mira");
  const box = await searchBox();
  expect(box.value).toBe("mira");
  await waitFor(() => expect(lastRequest().searchParams.get("q")).toBe("mira"));

  fireEvent.click(screen.getByRole("link", { name: "Characters" }));
  await waitFor(() => expect(box.value).toBe(""));
  expect(currentUrl()).toBe("/characters");
  await waitFor(() => expect(lastRequest().searchParams.has("q")).toBe(false));
});

test("leaving the page drops a search that wasn't sent yet", async () => {
  renderApp("/characters");
  fireEvent.change(await searchBox(), { target: { value: "mira" } });
  fireEvent.click(screen.getByRole("link", { name: "Movies & shows" }));
  await new Promise((resolve) => window.setTimeout(resolve, 400));
  expect(currentUrl()).toBe("/titles");
  expect(searches()).toHaveLength(0);
});

test("the header link drops a search that wasn't sent yet, also before any search", async () => {
  renderApp("/characters");
  const box = await searchBox();
  fireEvent.change(box, { target: { value: "mira" } });
  // The address is already /characters, so only the link's new visit can say "start fresh".
  fireEvent.click(screen.getByRole("link", { name: "Characters" }));
  await waitFor(() => expect(box.value).toBe(""));
  await new Promise((resolve) => window.setTimeout(resolve, 400));
  expect(currentUrl()).toBe("/characters");
  expect(searches()).toHaveLength(0);
});

test("ticking MCU only while typing keeps the text, and its search still goes out", async () => {
  renderApp("/characters");
  const box = await searchBox();
  fireEvent.change(box, { target: { value: "mira" } });
  fireEvent.click(screen.getByRole("checkbox", { name: "MCU only" }));
  await waitFor(() => expect(currentUrl()).toBe("/characters?mcu=all&q=mira"));
  expect(box.value).toBe("mira");
});

test("a variant from another universe says so, so two rows with one name differ", async () => {
  backend.answerList = () =>
    listPage([
      characterItem(),
      characterItem({ ref: "character:5", variant: "Earth-838" }),
      characterItem({ ref: "character:6", variant: "Unknown" }),
    ]);
  renderApp("/characters");
  const [original, fromEarth838, unknown] = await findRows();
  expect(within(original!).queryByText(/variant/i)).toBeNull();
  expect(within(fromEarth838!).getByText("Earth-838 variant")).toBeTruthy();
  expect(within(unknown!).getByText("Variant")).toBeTruthy();
});

test("while a new search loads, an earlier empty answer doesn't speak for it", async () => {
  renderApp("/characters?q=zzzz");
  expect(await screen.findByText("No characters match “zzzz”.")).toBeTruthy();

  let answer: (page: ListAnswer) => void = () => {};
  backend.answerList = () => new Promise((resolve) => (answer = resolve));
  fireEvent.change(await searchBox(), { target: { value: "mayor" } });
  await waitFor(() => expect(lastRequest().searchParams.get("q")).toBe("mayor"));
  expect(screen.getByText("Loading…")).toBeTruthy();
  expect(screen.queryByText(/No characters match/)).toBeNull();

  answer(listPage([characterItem({ ref: "character:3", name: "Town Mayor", alias: null })]));
  expect(await screen.findByText("Town Mayor")).toBeTruthy();
  expect(screen.queryByText("Loading…")).toBeNull();
});
