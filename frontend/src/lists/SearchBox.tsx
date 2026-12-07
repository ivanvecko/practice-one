import { useEffect, useEffectEvent, useState } from "react";
import { useLocation } from "react-router";

/** How long typing must pause before the search goes out. */
export const SEARCH_DELAY_MS = 300;

interface SearchBoxProps {
  /** The box's name for screen readers, such as "Search characters". */
  label: string;
  /** The search in the address. */
  value: string;
  /** Called with the trimmed text once typing pauses. */
  onSearch: (text: string) => void;
}

/** A search field that waits for typing to pause before it searches, like Combine's
 * `.debounce(for:)` on a text field's publisher: typing "mira" sends one request, not four. */
export function SearchBox({ label, value, onSearch }: SearchBoxProps) {
  // What's typed is the box's own state; the address only changes once typing pauses.
  const [text, setText] = useState(value);

  // The box follows the address when it changes from outside. React's pattern for this is to
  // compare with what was last seen, during render, rather than in an effect:
  // - The search changed (Back, or the header link clearing it): the box shows it. The box's
  //   own search coming back (`mira` for `mira `) leaves the text alone, so a trailing space
  //   isn't eaten while typing.
  // - The same address was visited again (the header link, clicked while already on
  //   `/characters`): the box starts fresh, dropping a search that hasn't gone out yet. A link
  //   to the address you're on still makes a new visit, with a new `key`.
  // Any other change, such as ticking "MCU only" while typing, keeps what's typed.
  const { key, search: queryString } = useLocation();
  const [seen, setSeen] = useState({ value, key, queryString });
  if (key !== seen.key || value !== seen.value) {
    setSeen({ value, key, queryString });
    const visitedAgain = queryString === seen.queryString;
    if (visitedAgain || (value !== seen.value && value !== text.trim())) setText(value);
  }

  // `useEffectEvent` reads the latest `onSearch` without making it a reason to restart the
  // timer: the page re-renders often (an answer streaming in the chat), and each re-render
  // makes a new `onSearch`.
  const search = useEffectEvent(onSearch);

  useEffect(() => {
    const query = text.trim();
    if (query === value) return;
    // `window.setTimeout` returns a number in the browser; with Node's types in the project,
    // a bare `setTimeout` would claim to return Node's `Timeout` object.
    const timer = window.setTimeout(() => search(query), SEARCH_DELAY_MS);
    // A new keystroke, or leaving the page, cancels the search that hasn't gone out yet.
    return () => window.clearTimeout(timer);
  }, [text, value]);

  return (
    <input
      type="search"
      className="search"
      aria-label={label}
      placeholder={label}
      maxLength={100}
      value={text}
      onChange={(event) => setText(event.target.value)}
    />
  );
}
