// A rip's recordings: one, or a record's sides recorded one at a time, or brought in as a file each. In order, they're on
// one timeline (rip/sources.py).

import type { Job, PlanRecording } from "./api";
import { duration } from "./format";

export const AUDIO = /\.(aiff?|wav|flac|mp3)$/i;

/** What the box says beside its heading, with more than one: "2 recordings // 46:12". */
export function recordingsSaid(job: Pick<Job, "recordings" | "length">): string {
  return [`${job.recordings.length} recordings`, job.length ? duration(job.length) : null].filter(Boolean).join(" // ");
}

/** Where each recording but the first starts, on the rip's timeline (s): where the one before it ends, and no track goes past. */
export function joins(recordings: Pick<PlanRecording, "at">[]): number[] {
  return recordings.slice(1).map((r) => r.at);
}

/** Where each starts (s) before their tracks are ID'd, going by how long they are: null while one's isn't known. */
export function startsOf(recordings: Pick<Job["recordings"][number], "length">[]): number[] | null {
  if (recordings.some((r) => r.length === null)) return null;
  let at = 0;
  return recordings.map((r) => { const start = at; at += r.length!; return start; });
}

/** How many of the record's sides are recorded already, while its next is: those of the recordings before this one. */
export function sidesBefore(job: Pick<Job, "recordings" | "next_side">): number {
  return job.next_side ? job.recordings.slice(0, -1).reduce((n, r) => n + r.sides, 0) : 0;
}

/** The recordings with number `n` before the one that was before it, and without number `n`. */
export function movedUp<T>(all: T[], n: number): T[] {
  return n > 0 ? [...all.slice(0, n - 1), all[n], all[n - 1], ...all.slice(n + 1)] : all;
}
export function without<T>(all: T[], n: number): T[] {
  return all.filter((_, i) => i !== n);
}

/** Files dropped together, as one record's sides: by their names ("side 2" before "side 10"), as a drop is in no order. */
export function bySide<T extends { name: string }>(files: T[]): T[] {
  return [...files].sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: "base" }));
}

/** The recordings that aren't where they were, by their paths. */
export const goneOf = (recordings: readonly { path: string; missing: boolean }[]): string[] =>
  recordings.filter((r) => r.missing).map((r) => r.path);

/** The recordings, with those at `gone` missing and the others there. */
export const withGone = <R extends { path: string; missing: boolean }>(recordings: readonly R[], gone: readonly string[]): R[] =>
  recordings.map((r) => ({ ...r, missing: gone.includes(r.path) }));
