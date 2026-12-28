// Release info that says there's nothing to look up, as its lines have it (catalogs/tracklist.py reads them): a record that
// isn't released, whose tracks ID tracks finds from the gaps, and a typed list that's used as it is.

const LOOKUP = /^\s*look ?up\s*:\s*(none|no|off)\s*$/i;
const COUNT = /^\s*count\s*:\s*([1-9]\d?)\s*$/i;

/** What a record that isn't released has for release info. */
export const NOT_RELEASED = "Lookup: none";
/** As many tracks as can be asked for. */
export const MOST_TRACKS = 99;

/** Whether the text says no more than that the record isn't released, and how many tracks to find (null: it doesn't say),
 * as the card has it; null for any other text. */
export function notReleased(text: string): { count: number | null } | null {
  const lines = text.split("\n").filter((l) => l.trim());
  if (!lines.some((l) => LOOKUP.test(l)) || !lines.every((l) => LOOKUP.test(l) || COUNT.test(l))) return null;
  const count = lines.map((l) => COUNT.exec(l)?.[1]).filter(Boolean).at(-1);
  return { count: count ? Number(count) : null };
}

/** The release info with another number of tracks to find, or none. */
export function withCount(text: string, count: number | null): string {
  const lines = text.trimEnd().split("\n").filter((l) => !COUNT.test(l));
  return [...lines, ...(count === null ? [] : [`Count: ${count}`])].join("\n");
}

/** A typed list, to be used as it is: its first line (the artist and album) stays first. */
export function asTyped(text: string): string {
  const [first, ...rest] = lookedUp(text).split("\n");
  return [first, NOT_RELEASED, ...rest].join("\n");
}

/** And to be looked up after all. */
export function lookedUp(text: string): string {
  return text.split("\n").filter((l) => !LOOKUP.test(l)).join("\n");
}

/** What ID tracks does with the count: "looks for 4 tracks", or with none, how it gets by. */
export function countSaid(count: number | null): string {
  return count === null ? "Left empty, ID tracks works out how many tracks there are from the gaps."
    : `ID tracks looks for ${tracks(count)}.`;
}

export const tracks = (n: number) => `${n} track${n === 1 ? "" : "s"}`;
