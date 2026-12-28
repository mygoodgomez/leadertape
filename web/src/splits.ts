// The splits set while recording ("Set track split"): what's said of them there, and in the review.

import { duration } from "./format";

const count = (n: number) => (n === 1 ? "split" : `${n} splits`);

/** Under the recording's waveform: how many there are and when the last was set, or that there needn't be any. */
export function splitsSaid(splits: number[]): string {
  if (!splits.length) return "To help ID tracks, set a split as each track starts.";
  return `${splits.length === 1 ? "1 split" : count(splits.length)} set, ${splits.length === 1 ? "" : "the last "}at ${duration(splits.at(-1)!)}`;
}

/** How the tracks of a record that isn't released were found, on its heading in the review: from the gaps, and the splits
 * that led to a track's start. */
export function foundFrom(tracks: { split: number | null }[]): string {
  const n = tracks.filter((t) => t.split !== null).length;
  return `Found from the gaps${n ? ` and your ${count(n)}` : ""}`;
}
