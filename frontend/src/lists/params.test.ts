import { expect, test } from "vitest";
import { offsetOf, PAGE_SIZE, pageFrom, withChanges } from "./params";

test("pageFrom reads a whole page number from 1 to 999,999, and anything else as page 1", () => {
  const cases: [string | null, number][] = [
    ["3", 3],
    [null, 1],
    ["abc", 1],
    ["0", 1],
    ["-2", 1],
    ["2.5", 1],
    ["", 1],
    ["3abc", 1],
    ["999999", 999_999],
    // Longer numbers would ask the backend for an offset past what it accepts.
    ["1000000", 1],
    ["99999999999999999999", 1],
  ];
  for (const [value, page] of cases) {
    const params = new URLSearchParams(value === null ? "" : `page=${value}`);
    expect(pageFrom(params), String(value)).toBe(page);
  }
});

test("offsetOf turns a page number into how many rows come before it", () => {
  expect(PAGE_SIZE).toBe(50);
  expect(offsetOf(1)).toBe(0);
  expect(offsetOf(3)).toBe(100);
});

test("withChanges applies the changes and starts again from page 1", () => {
  const params = new URLSearchParams("q=mira&page=3");
  expect(withChanges(params, { mcu: "all" }).toString()).toBe("q=mira&mcu=all");
  expect(withChanges(params, { q: null }).toString()).toBe("");
  expect(withChanges(params, { page: "4" }).toString()).toBe("q=mira&page=4");
  expect(withChanges(params, { page: "1" }).toString()).toBe("q=mira");
  expect(params.toString()).toBe("q=mira&page=3"); // the original is left as it was
});
