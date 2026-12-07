import { cleanup, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { type FakeBackend, installFakeBackend, listPage } from "../test/fakeBackend";
import { actorItem, actorRole } from "../test/listItems";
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

/** The rows of the actors list, once it shows. */
async function findRows(): Promise<HTMLElement[]> {
  const list = await screen.findByRole("list", { name: "Actors" });
  return within(list).getAllByRole("listitem");
}

const RECAST_HINT =
  "A role was recast. The data doesn't say which actor played it in which title, so this counts every title of the role.";

test("shows each actor's characters and how many titles they're in", async () => {
  backend.answerList = () =>
    listPage([
      actorItem(),
      actorItem({
        name: "Sam Unlisted",
        characters: [actorRole({ ref: "character:3", name: "Town Mayor" })],
        title_count: 0,
      }),
    ]);
  renderApp("/actors");
  expect(screen.getByRole("heading", { name: "Actors" })).toBeTruthy();

  const [jordan, sam] = await findRows();
  expect(within(jordan!).getByText("Jordan Vance")).toBeTruthy();
  expect(within(jordan!).getByText("Old Rival")).toBeTruthy();
  expect(within(jordan!).getByText("in 1 title")).toBeTruthy();
  expect(within(jordan!).queryByText("(recast)")).toBeNull();
  expect(within(sam!).getByText("no titles listed")).toBeTruthy();
});

test("a recast role is marked, and makes the count an upper bound", async () => {
  backend.answerList = () =>
    listPage([
      actorItem({
        name: "Casey Morrow",
        characters: [
          actorRole({ ref: "character:3", name: "Town Mayor", recast: true }),
          actorRole({ ref: "character:1", name: "Mira Vale" }),
        ],
        title_count: 3,
      }),
    ]);
  renderApp("/actors");
  const [casey] = await findRows();
  expect(within(casey!).getAllByText("(recast)")).toHaveLength(1);
  const count = within(casey!).getByText("in up to 3 titles");
  expect(count.getAttribute("title")).toBe(RECAST_HINT);
});

test("a role outside the MCU names its continuity", async () => {
  backend.answerList = () =>
    listPage([
      actorItem({
        characters: [
          actorRole(),
          actorRole({ ref: "character:2", name: "Mira Vale", continuity: "Old Falcon Trilogy", is_mcu: false }),
        ],
      }),
    ]);
  renderApp("/actors");
  const [jordan] = await findRows();
  expect(within(jordan!).getByText("Old Rival")).toBeTruthy();
  expect(within(jordan!).getByText("Mira Vale (Old Falcon Trilogy)")).toBeTruthy();
});

test("searches by name, and says when nobody matches", async () => {
  renderApp("/actors");
  expect(await screen.findByText("No actors yet.")).toBeTruthy();

  const box = screen.getByRole("searchbox", { name: "Search actors" });
  fireEvent.change(box, { target: { value: "zzz" } });
  expect(await screen.findByText("No actors match “zzz”.")).toBeTruthy();
  expect(lastRequest().searchParams.get("q")).toBe("zzz");
  await waitFor(() => expect(currentUrl()).toBe("/actors?q=zzz"));
});

test("a variant role names its universe", async () => {
  backend.answerList = () =>
    listPage([
      actorItem({
        characters: [
          actorRole({ ref: "character:1", name: "Mira Vale" }),
          actorRole({ ref: "character:5", name: "Mira Vale", variant: "Earth-838" }),
          actorRole({
            ref: "character:6",
            name: "Mira Vale",
            continuity: "Old Falcon Trilogy",
            is_mcu: false,
            variant: "Unknown",
          }),
        ],
      }),
    ]);
  renderApp("/actors");
  const [jordan] = await findRows();
  expect(within(jordan!).getByText("Mira Vale")).toBeTruthy();
  expect(within(jordan!).getByText("Mira Vale (Earth-838 variant)")).toBeTruthy();
  expect(within(jordan!).getByText("Mira Vale (Old Falcon Trilogy, Variant)")).toBeTruthy();
});
