import type { UseQueryResult } from "@tanstack/react-query";
import { type ReactNode, useRef } from "react";
import type { ListPage } from "../api/types";
import { rangeLabel } from "./format";

interface ListResultsProps<Item> {
  /** The page's query, from `useQuery`. */
  query: UseQueryResult<ListPage<Item>>;
  /** The list's name for screen readers, such as "Titles". */
  label: string;
  /** The page number in the address. */
  page: number;
  /** What to say when nothing matches the filters. */
  emptyText: string;
  itemKey: (item: Item) => string;
  /** The inside of one row. */
  renderItem: (item: Item) => ReactNode;
  /** Shows another page. */
  onPage: (page: number) => void;
}

/** The part every list page shares: loading, errors, no matches, the rows and the pager.
 * Generic over the item type, like a SwiftUI view with `<Item>`; each page passes the query
 * and says how to draw one row. */
export function ListResults<Item>({
  query,
  label,
  page,
  emptyText,
  itemKey,
  renderItem,
  onPage,
}: ListResultsProps<Item>) {
  const top = useRef<HTMLParagraphElement>(null);
  const { data } = query;

  function goTo(next: number) {
    onPage(next);
    // The pager is under the last row; the new page starts at the top.
    top.current?.scrollIntoView({ block: "start" });
  }

  let body: ReactNode = null;
  if (data === undefined) {
    // No rows yet. After an error there's nothing to wait for: the alert says why.
    if (query.isPending) body = <p className="list-status">Loading…</p>;
  } else if (data.items.length === 0 && query.isPlaceholderData) {
    // The empty answer on screen is the previous request's (`keepPreviousData`): saying
    // "No characters match “stark”." would speak for a search that hasn't answered yet.
    body = <p className="list-status">Loading…</p>;
  } else if (data.total === 0) {
    body = <p className="list-status">{emptyText}</p>;
  } else if (data.items.length === 0) {
    // An address like `?page=9` when there are only two pages.
    body = (
      <div className="list-status">
        <p>{`Nothing on page ${page}.`}</p>
        <button type="button" onClick={() => onPage(1)}>
          Go to the first page
        </button>
      </div>
    );
  } else {
    const shownPage = Math.floor(data.offset / data.limit) + 1;
    const pageCount = Math.ceil(data.total / data.limit);
    // `isPlaceholderData`: the rows are the previous page's, kept on screen (dimmed) while
    // the next page loads, so the page doesn't jump to "Loading…" and back.
    const loading = query.isPlaceholderData;
    body = (
      <>
        <p className="list-range" ref={top}>
          {rangeLabel(data)}
        </p>
        <ul className="rows" aria-label={label} aria-busy={loading}>
          {data.items.map((item) => (
            <li className="row" key={itemKey(item)}>
              {renderItem(item)}
            </li>
          ))}
        </ul>
        {pageCount > 1 && (
          <nav className="pager" aria-label="Pages">
            <button
              type="button"
              disabled={loading || shownPage <= 1}
              onClick={() => goTo(shownPage - 1)}
            >
              Previous
            </button>
            <span>{`Page ${shownPage} of ${pageCount}`}</span>
            <button
              type="button"
              disabled={loading || shownPage >= pageCount}
              onClick={() => goTo(shownPage + 1)}
            >
              Next
            </button>
          </nav>
        )}
      </>
    );
  }

  return (
    <section className="list-results">
      {query.isError && (
        <div className="list-error" role="alert">
          <p>{query.error.message}</p>
          <button type="button" disabled={query.isFetching} onClick={() => void query.refetch()}>
            Try again
          </button>
        </div>
      )}
      {body}
    </section>
  );
}
