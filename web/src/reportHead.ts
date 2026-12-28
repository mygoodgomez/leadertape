// What the report on a rip's files says at its head.

import type { Report } from "./api";

/** What the report's about: the record, by its artist and album, and with several releases, how many more. */
export function reportTitle(r: Pick<Report, "releases" | "recording">): string {
  const [first, ...more] = r.releases;
  if (!first) return r.recording;
  return `${first.artist} – ${first.album}${more.length ? ` and ${more.length} more` : ""}`;
}

/** What it was made from, and as what: "From “Side A.aif” // MP3 · 320 kbps". */
export function reportMade(r: Pick<Report, "recording" | "making" | "subfolders" | "as_recorded">): string {
  const as = r.making.replace(/ \(([^)]*)\)/g, (_, how: string) => ` · ${how.split(", ").join(" · ")}`);
  return [`From “${r.recording}”`, as, r.subfolders && "each format in its own folder", r.as_recorded && "volume as recorded, with no gain"]
    .filter(Boolean).join(" // ");
}
