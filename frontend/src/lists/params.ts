/** The list pages keep their filters and page number in the address (`?q=mira&page=2`), so
 * Back, Forward, reload and a pasted link all show the same page. These helpers read and
 * change that part of the address. */

/** How many rows one page shows. */
export const PAGE_SIZE = 50;

/** The `page` value when it's a whole number from 1 to 999,999, otherwise 1: a typo in the
 * address shows the first page rather than an error. (Six digits are far more pages than
 * any list has, and keep the offset well inside what the backend accepts.) */
export function pageFrom(params: URLSearchParams): number {
  const text = params.get("page") ?? "";
  return /^[1-9][0-9]{0,5}$/.test(text) ? Number(text) : 1;
}

/** How many rows come before this page. */
export function offsetOf(page: number): number {
  return (page - 1) * PAGE_SIZE;
}

/** A copy of `params` with each change applied (`null` removes the key). Any change other
 * than the page starts again from page 1, since page 3 of the old filters means nothing for
 * the new ones. Page 1 is left out of the address, keeping it short. */
export function withChanges(
  params: URLSearchParams,
  changes: Record<string, string | null>,
): URLSearchParams {
  const next = new URLSearchParams(params);
  next.delete("page");
  for (const [key, value] of Object.entries(changes)) {
    if (value === null || (key === "page" && value === "1")) {
      next.delete(key);
    } else {
      next.set(key, value);
    }
  }
  return next;
}
