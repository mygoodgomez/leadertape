// Splitting a track in two and joining it with the next: what can be done to a track, where, and what it's called, on its
// row and in the menu a right-click on the waveform opens. The two never say how: a track is its start and its end, and
// these are things done to one.

import type { JoinedTrack, PlanTrack } from "./api";
import { clock } from "./format";
import { trackNumber } from "./tracks";

const SHORTEST_S = 1;        // each half of a track split in two is at least this long (plan.py's MIN_TRACK)

/** Something done to a track. */
export type TrackCommand =
  | { does: "split"; track: number; at: number }
  | { does: "join"; track: number }
  | { does: "separate"; id: string }
  | { does: "run on"; track: number; on: boolean }
  | { does: "make"; track: number; make: boolean };

export interface NamedCommand { command: TrackCommand; words: string; icon: "split" | "join" | "cross" | "check" }

/** Whether a track can be split in two at t (s, recording): in it, with room for both halves. */
export function splitsAt(track: Pick<PlanTrack, "starts_at" | "ends_at">, t: number): boolean {
  return t >= track.starts_at + SHORTEST_S && t <= track.ends_at - SHORTEST_S;
}

/** What puts track i together with the next, or takes it apart: Join, or on one that's joined, Separate for each track
 * in it. One that was split off it can always be joined to it again. */
export function joining(tracks: PlanTrack[], i: number): NamedCommand[] {
  const track = tracks[i], next = tracks[i + 1];
  const apart = track.joined.map((p): NamedCommand => (
    { command: { does: "separate", id: p.id }, words: `Separate ${partNumber(p)} again`, icon: "split" }));
  const join = next && track.can_join && (!apart.length || next.split_off);
  return [...(join ? [{ command: { does: "join", track: i }, words: `Join with ${trackNumber(next)}`, icon: "join" } as NamedCommand] : []),
    ...apart];
}

/** What can be done to the track at t (s, recording), as the waveform's menu has it: the track by its name, and the place
 * by its time. None between two tracks. */
export function commandsAt(tracks: PlanTrack[], t: number): NamedCommand[] {
  const track = trackAt(tracks, t);
  if (!track) return [];
  const i = track.index, name = trackNumber(track);
  return [
    ...(splitsAt(track, t) ? [{ command: { does: "split", track: i, at: t }, words: `Split ${name} at ${clock(t)}`, icon: "split" } as NamedCommand] : []),
    ...joining(tracks, i).map((c) => ({ ...c, words: c.words.replace(/^Join with/, `Join ${name} with`) })),
    { command: { does: "make", track: i, make: !track.make }, words: `${track.make ? "Don't make" : "Make"} ${name}`,
      icon: track.make ? "cross" : "check" },
  ];
}

export function trackAt(tracks: PlanTrack[], t: number): PlanTrack | undefined {
  return tracks.find((x) => t >= x.starts_at && t < x.ends_at);
}

/** What a track that's joined to another is called, as `trackNumber` has the others. */
export const partNumber: (p: JoinedTrack) => string | number = trackNumber;

/** Where a track of the list as it was is now that some were split, joined or separated: its place, or that of the one
 * it's joined to; null when it's in neither. */
export function follow(was: PlanTrack[], now: PlanTrack[], i: number): number | null {
  const id = was[i]?.id;
  const at = now.findIndex((t) => t.id === id || t.joined.some((p) => p.id === id));
  return at < 0 ? null : at;
}
