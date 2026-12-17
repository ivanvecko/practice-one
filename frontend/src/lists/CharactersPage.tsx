import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router";
import { fetchCharacters } from "../api/lists";
import type { CharacterItem, CharacterParams } from "../api/types";
import { variantLabel } from "./format";
import { ListResults } from "./ListResults";
import { offsetOf, PAGE_SIZE, pageFrom, withChanges } from "./params";
import { SearchBox } from "./SearchBox";
import { Thumbnail } from "./Thumbnail";

/** Characters by name, with a search by name or alias and a filter for MCU only. The state
 * lives in the address, as on the Movies & shows page. */
export function CharactersPage() {
  const [searchParams, setSearchParams] = useSearchParams();
  const q = searchParams.get("q") ?? "";
  const mcuOnly = searchParams.get("mcu") !== "all";
  const page = pageFrom(searchParams);
  const params: CharacterParams = { q, mcu_only: mcuOnly, offset: offsetOf(page), limit: PAGE_SIZE };

  const query = useQuery({
    queryKey: ["characters", params],
    queryFn: ({ signal }) => fetchCharacters(params, signal),
    placeholderData: keepPreviousData,
  });

  function change(changes: Record<string, string | null>) {
    setSearchParams(withChanges(searchParams, changes));
  }

  function search(text: string) {
    // `replace`: a search replaces the address in the history rather than adding to it, so
    // Back leaves the page instead of stepping through "m", "mi", "mira".
    setSearchParams(withChanges(searchParams, { q: text === "" ? null : text }), { replace: true });
  }

  return (
    <div className="list-page">
      <h1>Characters</h1>
      <div className="filters">
        <SearchBox label="Search characters" value={q} onSearch={search} />
        <label>
          <input
            type="checkbox"
            checked={mcuOnly}
            onChange={(event) => change({ mcu: event.target.checked ? null : "all" })}
          />{" "}
          MCU only
        </label>
      </div>
      <ListResults
        query={query}
        label="Characters"
        page={page}
        emptyText={q === "" ? "No characters match these filters." : `No characters match “${q}”.`}
        itemKey={(character) => character.ref}
        renderItem={(character) => <CharacterRow character={character} />}
        onPage={(next) => change({ page: String(next) })}
      />
    </div>
  );
}

function CharacterRow({ character }: { character: CharacterItem }) {
  return (
    <>
      <Thumbnail src={character.image_url} />
      <div className="row-text">
        <span className="row-name">
          {character.name}
          {character.alias !== null && <span className="alias">{character.alias}</span>}
          {character.variant !== null && (
            <span className="tag">{variantLabel(character.variant)}</span>
          )}
        </span>
        {!character.is_mcu && <span className="row-details">{character.continuity}</span>}
        {character.actors.length > 0 && (
          <span className="row-details">{`Played by ${character.actors.join(", ")}`}</span>
        )}
      </div>
    </>
  );
}
