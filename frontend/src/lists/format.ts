/** How the list pages write dates, kinds, counts and ranges. */
import type { ListPage, TitleItem } from "../api/types";

/** `"2008-05-02"` → `"May 2, 2008"`. The date is read and written in UTC: read as local time,
 * midnight on May 2 would be May 1 west of Greenwich. */
export function formatDate(isoDate: string): string {
  return new Date(`${isoDate}T00:00:00Z`).toLocaleDateString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    timeZone: "UTC",
  });
}

/** `"Movie"`, `"Show, season 2"`, or `"Show"` when the season isn't known. */
export function kindLabel(title: TitleItem): string {
  if (title.kind === "movie") return "Movie";
  return title.season === null ? "Show" : `Show, season ${title.season}`;
}

/** `"1 title"`, `"3 titles"`, `"1,234 titles"`. */
export function countOf(count: number, one: string, many: string): string {
  return `${count.toLocaleString("en-US")} ${count === 1 ? one : many}`;
}

/** Which rows the page shows, `"51–86 of 86"`. */
export function rangeLabel(page: ListPage<unknown>): string {
  const first = page.offset + 1;
  const last = page.offset + page.items.length;
  return `${first.toLocaleString("en-US")}–${last.toLocaleString("en-US")} of ${page.total.toLocaleString("en-US")}`;
}

/** `"Earth-838 variant"`, or `"Variant"` when MCUAPI doesn't say which universe. MCUAPI
 * keeps a character's variants as characters of their own, with the same name, so this is
 * what tells two "Yelena Belova" rows apart. */
export function variantLabel(variant: string): string {
  return variant === "Unknown" ? "Variant" : `${variant} variant`;
}
