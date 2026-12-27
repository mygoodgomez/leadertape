// A track's two edges, where it starts and where it ends: going through them all in order, and how much of the
// recording each one's close-up shows and plays.

import type { PlanTrack } from "./api";
import type { Edge, EdgeRef, View } from "./Waveform";

export const CLOSE_UP_S = 10;          // seconds across a close-up, its edge in the middle
const HEAR_S = 2;                      // heard either side of an edge

export function edgeAt(t: Pick<PlanTrack, "starts_at" | "ends_at">, edge: Edge): number {
  return edge === "start" ? t.starts_at : t.ends_at;
}

/** Every edge in order: the first track's start, its end, the second's start… */
export function edgesOf(tracks: PlanTrack[]): EdgeRef[] {
  return tracks.flatMap((t) => [{ track: t.index, edge: "start" as Edge }, { track: t.index, edge: "end" as Edge }]);
}

/** The next edge (`by` 1) or the one before (−1), stopping at either end. With none selected, the first. */
export function step(selected: EdgeRef | null, tracks: number, by: 1 | -1): EdgeRef | null {
  if (!tracks) return null;
  const at = selected ? selected.track * 2 + (selected.edge === "end" ? 1 : 0) : -1;
  const to = Math.min(tracks * 2 - 1, Math.max(0, at + by));
  return { track: Math.floor(to / 2), edge: to % 2 ? "end" : "start" };
}

/** What a close-up shows: `CLOSE_UP_S` with the edge in the middle, even where that's past the recording's end. */
export function closeUp(at: number): View {
  return { t0: at - CLOSE_UP_S / 2, t1: at + CLOSE_UP_S / 2 };
}

/** What's played to hear an edge: a couple of seconds either side of it, within the recording. */
export function hearing(at: number, duration: number): [number, number] {
  return [Math.max(0, at - HEAR_S), Math.min(duration, at + HEAR_S)];
}

/** The view that shows how a track ends against where the release has it end: both, with some room either side. */
export function endingView(ends: number, release: number, duration: number): View {
  const lo = Math.min(ends, release), hi = Math.max(ends, release);
  const room = Math.max(5, (hi - lo) * 0.25);
  return { t0: Math.max(0, lo - room), t1: Math.min(duration, hi + room) };
}
