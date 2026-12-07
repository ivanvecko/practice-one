import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { fetchTitles } from "../api/lists";
import type { TitleItem, TitleKind, TitleParams } from "../api/types";
import { formatDate, kindLabel } from "./format";
import { ListResults } from "./ListResults";
import { offsetOf, PAGE_SIZE, pageFrom, withChanges } from "./params";
import { Thumbnail } from "./Thumbnail";

/** Movies and show seasons in release order, with filters for MCU only and the kind. */
export function TitlesPage() {
  // The page's state lives in the address, like `@SceneStorage` but in `?mcu=all&page=2`:
  // Back, reload and a pasted link all bring back the same filters and page.
  const [searchParams, setSearchParams] = useSearchParams();
  const mcuOnly = searchParams.get("mcu") !== "all";
  const kind = kindFrom(searchParams.get("kind"));
  const page = pageFrom(searchParams);
  const params: TitleParams = { mcu_only: mcuOnly, kind, offset: offsetOf(page), limit: PAGE_SIZE };

  // The key is the cache's key: each set of filters and page is fetched and kept on its own,
  // so Back shows the previous page at once. `keepPreviousData` keeps the old rows on screen
  // while the next ones load. Like SwiftUI's `.task(id:)`, a new key cancels the old request
  // (through `signal`).
  const query = useQuery({
    queryKey: ["titles", params],
    queryFn: ({ signal }) => fetchTitles(params, signal),
    placeholderData: keepPreviousData,
  });

  function change(changes: Record<string, string | null>) {
    setSearchParams(withChanges(searchParams, changes));
  }

  return (
    <div className="list-page">
      <h1>Movies &amp; shows</h1>
      <div className="filters">
        <label>
          <input
            type="checkbox"
            checked={mcuOnly}
            onChange={(event) => change({ mcu: event.target.checked ? null : "all" })}
          />{" "}
          MCU only
        </label>
        <fieldset>
          <legend>Kind</legend>
          {KIND_CHOICES.map(([value, name]) => (
            <label key={name}>
              <input
                type="radio"
                name="kind"
                checked={kind === value}
                onChange={() => change({ kind: value })}
              />{" "}
              {name}
            </label>
          ))}
        </fieldset>
      </div>
      <ListResults
        query={query}
        label="Titles"
        page={page}
        emptyText="No titles match these filters."
        itemKey={(title) => title.ref}
        renderItem={(title) => <TitleRow title={title} />}
        onPage={(next) => change({ page: String(next) })}
      />
    </div>
  );
}

const KIND_CHOICES: [TitleKind | null, string][] = [
  [null, "All"],
  ["movie", "Movies"],
  ["show", "Shows"],
];

/** `movie` or `show`; anything else in the address means both. */
function kindFrom(value: string | null): TitleKind | null {
  return value === "movie" || value === "show" ? value : null;
}

function TitleRow({ title }: { title: TitleItem }) {
  const details = [
    kindLabel(title),
    title.release_date === null ? "Date not announced" : formatDate(title.release_date),
    title.phase === null ? null : `Phase ${title.phase}`,
    title.continuity,
  ];
  return (
    <>
      {/* MCUAPI's poster, or else the Wikipedia article's lead image (usually the same poster). */}
      <Thumbnail src={title.cover_url} fallback={title.lead_image_url} />
      <div className="row-text">
        <span className="row-name">
          {title.name}
          {title.upcoming && <span className="tag">Upcoming</span>}
        </span>
        <span className="row-details">{details.filter((part) => part !== null).join(" · ")}</span>
      </div>
    </>
  );
}
