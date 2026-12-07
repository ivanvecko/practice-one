import { expect, test } from "vitest";
import { titleItem } from "../test/listItems";
import { countOf, formatDate, kindLabel, rangeLabel, variantLabel } from "./format";

test("formatDate writes the day as it is, whatever the time zone", () => {
  expect(formatDate("2008-05-02")).toBe("May 2, 2008");
  // Read as a local time, midnight UTC would be December 31 west of Greenwich.
  expect(formatDate("2026-01-01")).toBe("Jan 1, 2026");
});

test("kindLabel names a show's season when it's known", () => {
  expect(kindLabel(titleItem())).toBe("Movie");
  expect(kindLabel(titleItem({ kind: "show", season: 2 }))).toBe("Show, season 2");
  expect(kindLabel(titleItem({ kind: "show", season: null }))).toBe("Show");
});

test("countOf picks the singular or the plural", () => {
  expect(countOf(1, "title", "titles")).toBe("1 title");
  expect(countOf(3, "title", "titles")).toBe("3 titles");
  expect(countOf(1_234, "title", "titles")).toBe("1,234 titles");
});

test("rangeLabel says which rows the page shows", () => {
  const items = Array.from({ length: 36 }, () => titleItem());
  expect(rangeLabel({ items, total: 86, offset: 50, limit: 50 })).toBe("51–86 of 86");
  expect(rangeLabel({ items: [titleItem()], total: 1, offset: 0, limit: 50 })).toBe("1–1 of 1");
});

test("variantLabel names the universe a variant comes from, when the data says", () => {
  expect(variantLabel("Earth-838")).toBe("Earth-838 variant");
  expect(variantLabel("Unknown")).toBe("Variant");
});
