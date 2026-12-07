import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { fetchActors } from "../api/lists";
import type { ActorItem, ActorParams, ActorRole } from "../api/types";
import { countOf, variantLabel } from "./format";
import { ListResults } from "./ListResults";
import { offsetOf, PAGE_SIZE, pageFrom, withChanges } from "./params";
import { SearchBox } from "./SearchBox";

const RECAST_HINT =
  "A role was recast. The data doesn't say which actor played it in which title, so this counts every title of the role.";

/** Everyone who played a character, by name, with their characters and how many titles
 * those appear in. The state lives in the address, as on the other list pages. */
export function ActorsPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const q = searchParams.get("q") ?? "";
  const page = pageFrom(searchParams);
  const params: ActorParams = { q, offset: offsetOf(page), limit: PAGE_SIZE };

  const query = useQuery({
    queryKey: ["actors", params],
    queryFn: ({ signal }) => fetchActors(params, signal),
    placeholderData: keepPreviousData,
  });

  function search(text: string) {
    // `replace`, as on the Characters page: Back leaves the page rather than stepping
    // through each search.
    setSearchParams(withChanges(searchParams, { q: text === "" ? null : text }), { replace: true });
  }

  return (
    <div className="list-page">
      <h1>Actors</h1>
      <div className="filters">
        <SearchBox label="Search actors" value={q} onSearch={search} />
      </div>
      <ListResults
        query={query}
        label="Actors"
        page={page}
        emptyText={q === "" ? "No actors yet." : `No actors match “${q}”.`}
        itemKey={(actor) => actor.name}
        renderItem={(actor) => <ActorRow actor={actor} />}
        onPage={(next) => setSearchParams(withChanges(searchParams, { page: String(next) }))}
      />
    </div>
  );
}

function ActorRow({ actor }: { actor: ActorItem }) {
  return (
    <div className="row-text">
      <span className="row-name">{actor.name}</span>
      <span className="row-roles">
        {actor.characters.map((role, index) => (
          <span key={role.ref}>
            {index > 0 && ", "}
            <span>{roleName(role)}</span>
            {role.recast && <span className="muted"> (recast)</span>}
          </span>
        ))}
      </span>
      <TitleCount actor={actor} />
    </div>
  );
}

/** "Mira Vale", or with what sets the role apart: "Mira Vale (Old Falcon Trilogy, Earth-838
 * variant)". */
function roleName(role: ActorRole): string {
  const notes = [
    role.is_mcu ? null : role.continuity,
    role.variant === null ? null : variantLabel(role.variant),
  ].filter((note) => note !== null);
  return notes.length === 0 ? role.name : `${role.name} (${notes.join(", ")})`;
}

/** "in 12 titles". When a role was recast, the backend counts every title of that role,
 * so the number is an upper bound and says so. */
function TitleCount({ actor }: { actor: ActorItem }) {
  if (actor.title_count === 0) {
    return <span className="row-details">no titles listed</span>;
  }
  const titles = countOf(actor.title_count, "title", "titles");
  if (actor.characters.some((role) => role.recast)) {
    return (
      <span className="row-details" title={RECAST_HINT}>
        {`in up to ${titles}`}
      </span>
    );
  }
  return <span className="row-details">{`in ${titles}`}</span>;
}
