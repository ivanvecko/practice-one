import { useState } from "react";

/** A small poster or portrait, loaded straight from the site that hosts it (TMDB, Cloudinary
 * or Marvel's CDN); nothing is downloaded into the repo. A grey box stands in when there's
 * no image or it fails to load.
 *
 * - `alt=""`: the name next to it already says what it shows, so a screen reader skips it.
 * - `loading="lazy"`: the browser fetches it only when the row scrolls near the screen.
 * - `referrerPolicy="no-referrer"`: the image host isn't told which page asked for it. */
export function Thumbnail({ src }: { src: string | null }) {
  // The `src` that failed, rather than a plain flag: when the row shows a different item,
  // its new image gets a fresh try.
  const [failed, setFailed] = useState<string | null>(null);
  if (src === null || failed === src) {
    return <div className="thumb placeholder" aria-hidden="true" />;
  }
  return (
    <img
      className="thumb"
      src={src}
      alt=""
      loading="lazy"
      referrerPolicy="no-referrer"
      onError={() => setFailed(src)}
    />
  );
}
