// What the review says of its tracks: each one's number; and about them all, which columns their table needs, how many
// there are, and what the main button makes.

import type { Plan, PlanTrack, ReleaseTrack } from "./api";
import type { MenuItem } from "./Menu";

/** As the release numbers it (A1, B2…), else its place in the recording. */
export function trackNumber(t: Pick<PlanTrack, "position" | "number" | "called">) {
  return t.position || t.number || t.called;
}

/** The menu of which of its release's tracks a track is: each of them, and none of them, with a tick on the one it is now
 * (`now`: its place among them, or null). Picking that one changes nothing. */
export function whichItems(tracks: ReleaseTrack[], now: number | null, pick: (track: number | null) => void): MenuItem[] {
  const item = (label: string, track: number | null): MenuItem => ({
    label, now: track === now, run: () => { if (track !== now) pick(track); },
  });
  return [...tracks.map((t, n) => item([t.position || t.number || "", t.title].filter(Boolean).join(" "), n)), { ...item("Not on the release", null), apart: true }];
}

const OFF_S = 6;              // a track this much longer or shorter than the release says is well off it (pipeline.py's OFF_S)

/** Whether a track is well off the length the release gives it, by the seconds between the two (null: it gives none). */
export function wellOff(difference: number | null): boolean {
  return difference !== null && Math.abs(difference) > OFF_S;
}

/** Where a track would end if it were as long as the release says (s, recording); null when the release doesn't say. */
export function releaseEnd(t: Pick<PlanTrack, "vs_release" | "starts_at" | "ends_at" | "length">): number | null {
  if (t.vs_release === null) return null;
  return t.starts_at + (t.length - t.vs_release) * ((t.ends_at - t.starts_at) / t.length);     // (its speed may be corrected)
}

/** Whether some track's artist isn't its release's: only then is there anything for an Artist column to say. */
export function artistsDiffer(plan: Pick<Plan, "tracks" | "releases">): boolean {
  return plan.tracks.some((t) => t.artist !== plan.releases.find((r) => r.id === t.release)?.artist);
}

/** What's over track `i` in the list: its release's heading, that release's name again when its tracks go on after another's
 * (a compilation typed out, which has a release for each artist), or nothing. */
export function headingOver(tracks: Pick<PlanTrack, "release">[], i: number): "heading" | "again" | null {
  const { release } = tracks[i];
  if (i > 0 && tracks[i - 1].release === release) return null;
  return tracks.findIndex((t) => t.release === release) === i ? "heading" : "again";
}

const some = (n: number, one: string) => `${n} ${one}${n === 1 ? "" : "s"}`;

/** "4 tracks", "2 releases · 7 tracks", "4 tracks · 1 left out". */
export function countsText(plan: Pick<Plan, "tracks" | "releases">): string {
  const out = plan.tracks.filter((t) => !t.make).length;
  return [plan.releases.length > 1 && some(plan.releases.length, "release"), some(plan.tracks.length, "track"),
    out > 0 && `${out} left out`].filter(Boolean).join(" · ");
}

/** What the main button makes: "4 MP3s", "1 MP3", and with several formats each of their files, "8 files". The whole rip as
 * one file is one more in each (`more`: how many that comes to). */
export function filesText(tracks: Pick<PlanTrack, "make">[], formats: number, word: string, more = 0): string {
  const n = tracks.filter((t) => t.make).length * formats + more;
  return `${n} ${n === 1 ? word.replace(/s$/, "") : word}`;        // "MP3s": "MP3"; "ALAC files": "ALAC file"
}
