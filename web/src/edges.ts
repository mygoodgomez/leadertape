// A track's two edges, where it starts and where it ends: going through them all in order, how far each can be moved and
// what it pushes along, and how much of the recording its close-up shows and plays.

import type { PlanTrack } from "./api";

/** A stretch of the recording, as a waveform shows it (s). */
export interface View {
  t0: number;
  t1: number;
}

export type Edge = "start" | "end";
export interface EdgeRef { track: number; edge: Edge }
export interface EdgeAt extends EdgeRef { t: number }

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

/** Where one track ends and the next starts: halfway between the two, which is where the eye looks. */
export function changeAt(tracks: PlanTrack[], i: number) {
  return (tracks[i].ends_at + tracks[i + 1].starts_at) / 2;
}

/** Where a track's start or end can be dragged to: 1 s from its other edge, and up to the split beside it or
 * past it, pushing the split and the next track's start (or the one before's end) along, as far as they can go. */
export function edgeRange(tracks: PlanTrack[], i: number, edge: Edge): [number, number] {
  const t = tracks[i];
  if (edge === "start") {
    const prev = tracks[i - 1];
    return [prev?.split_after ? Math.max(prev.music_start, prev.starts_at) + 1.05 : t.min_start, t.ends_at - 1];
  }
  const next = tracks[i + 1];
  return [t.starts_at + 1, t.split_after && next ? Math.min(next.music_end, next.ends_at) - 1.05 : t.max_end];
}

/** A track's start or end put at t, past the split beside it: the split goes to t, and the track on the
 * other side starts (or ends) there too if it would otherwise overlap. Null when nothing is pushed. */
export function pushed(tracks: PlanTrack[], i: number, edge: Edge, t: number) {
  const tr = tracks[i];
  if (edge === "end" && tr.split_after && tracks[i + 1] && t > tr.max_end)
    return { split: tr.split_after.index, neighbour: i + 1, edge: "start" as Edge, moves: tracks[i + 1].starts_at < t };
  const prev = tracks[i - 1];
  if (edge === "start" && prev?.split_after && t < tr.min_start)
    return { split: prev.split_after.index, neighbour: i - 1, edge: "end" as Edge, moves: prev.ends_at > t };
  return null;
}
