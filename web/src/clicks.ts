// Counting the clicks there are to repair in a track.

import type { PlanMark } from "./api";

const LOOK_S = 120;              // the most the server looks through for clicks at a time
const SAME_S = 0.002;            // a click marked by hand this near one declick finds is that one

/** Even stretches, of at most `most` seconds, that make up `a` to `b`. */
export function stretches(a: number, b: number, most = LOOK_S): [number, number][] {
  const n = Math.max(1, Math.ceil((b - a) / most));
  return Array.from({ length: n }, (_, i) => [a + ((b - a) * i) / n, a + ((b - a) * (i + 1)) / n]);
}

/** Where the clicks marked by hand are that declick doesn't find too. */
export function extraMarks(found: number[], marks: Pick<PlanMark, "found">[]): number[] {
  return marks.flatMap((m) => (m.found !== null && !found.some((t) => Math.abs(t - m.found!) < SAME_S) ? [m.found] : []));
}

/** How many clicks there are to repair: the ones found, and those marked by hand that aren't among them. */
export function clickCount(found: number[], marks: Pick<PlanMark, "found">[]): number {
  return found.length + extraMarks(found, marks).length;
}
