// What the review's table of tracks says about them all: which columns it needs, how many there are, and what the
// main button makes.

import type { Plan, PlanTrack } from "./api";

/** Whether some track's artist isn't its release's: only then is there anything for an Artist column to say. */
export function artistsDiffer(plan: Pick<Plan, "tracks" | "releases">): boolean {
  return plan.tracks.some((t) => t.artist !== plan.releases.find((r) => r.id === t.release)?.artist);
}

const some = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** "4 tracks", "2 releases · 7 tracks", "4 tracks · 1 left out". */
export function countsText(plan: Pick<Plan, "tracks" | "releases">): string {
  const out = plan.tracks.filter((t) => !t.make).length;
  return [plan.releases.length > 1 && some(plan.releases.length, "release"), some(plan.tracks.length, "track"),
    out > 0 && `${out} left out`].filter(Boolean).join(" · ");
}

/** What the main button makes: "4 MP3s", "1 MP3", and with several formats each of their files, "8 files". */
export function filesText(tracks: Pick<PlanTrack, "make">[], formats: number, word: string): string {
  const n = tracks.filter((t) => t.make).length * formats;
  return `${n} ${n === 1 ? word.replace(/s$/, "") : word}`;        // "MP3s": "MP3"; "ALAC files": "ALAC file"
}
