import { useState } from "react";

/** A small poster or portrait, loaded straight from the site that hosts it (TMDB, Cloudinary,
 * Marvel's CDN or Wikimedia); nothing is downloaded into the repo. `fallback` is a second
 * choice, shown when there's no `src` or it fails to load. A grey box stands in when neither
 * gives an image.
 *
 * - `alt=""`: the name next to it already says what it shows, so a screen reader skips it.
 * - `loading="lazy"`: the browser fetches it only when the row scrolls near the screen.
 * - `referrerPolicy="no-referrer"`: the image host isn't told which page asked for it. */
export function Thumbnail({ src, fallback = null }: { src: string | null; fallback?: string | null }) {
  // The addresses that failed, rather than a plain flag: when the row shows a different item,
  // its new images get a fresh try.
  const [failed, setFailed] = useState<string[]>([]);
  const shown = [src, fallback].find(
    (url): url is string => url !== null && !failed.includes(url),
  );
  if (shown === undefined) {
    return <div className="thumb placeholder" aria-hidden="true" />;
  }
  return (
    <img
      className="thumb"
      src={shown}
      alt=""
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed((urls) => [...urls, shown])}
    />
  );
}
