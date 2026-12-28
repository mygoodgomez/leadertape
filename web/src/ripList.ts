// The Rips page's list: which rips each tab has, finding one by its name, and what each says under its cover: what it is,
// what's known of it, and what to do next.

import type { Job } from "./api";
import { YOUR_TURN } from "./api";
import { daysAgo, when } from "./format";
import { ripName } from "./names";
import type { RipsTab } from "./nav";

/** The rips on a tab, newest first, as they come: every one, those waiting on you (as the sidebar counts them), or those
 * whose files are made. */
export function onTab(jobs: Job[], tab: RipsTab): Job[] {
  return tab === "all" ? jobs : jobs.filter((j) => (tab === "made" ? j.status === "done" : YOUR_TURN.includes(j.status)));
}

/** Letters as they're looked for: without their accents, in small letters. */
const plain = (s: string) => s.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

/** Those with every word of `text` somewhere in their artist, album or label (or, with none known yet, their name). */
export function finding(jobs: Job[], text: string): Job[] {
  const words = plain(text).split(/\s+/).filter(Boolean);
  if (!words.length) return jobs;
  return jobs.filter((j) => {
    const said = plain([ripName(j), j.artist, j.album, j.labels].filter(Boolean).join(" "));
    return words.every((w) => said.includes(w));
  });
}

/** What to do next with a rip, as its button says it, and what pressing it does: opens the rip (null); starts ID'ing its
 * tracks, as the rip's own “ID tracks” does; or tries it again. Null: nothing, it's done or working by itself. */
export function step(j: Job): { label: string; does: "id" | "again" | null } | null {
  switch (j.status) {
    case "review": return { label: "Review", does: null };
    case "recorded":
      return j.take_problem ? { label: "Check the recording", does: null }
        : j.tracklist ? { label: "ID tracks", does: "id" } : { label: "Add release info", does: null };
    case "failed": return { label: "Try again", does: "again" };
    case "interrupted": return { label: "Carry on", does: "again" };
    case "cancelled":
      // (Stopped before the first track was made: there's nothing for it to be the rest of.)
      return { label: j.stage !== "render" ? "Try again" : (j.track ?? 0) > 1 ? "Make the rest" : `Make ${j.files_word}`, does: "again" };
    default: return null;
  }
}

/** The day, without its time: "Today", "Yesterday", "Dec 19". */
function day(iso: string): string {
  return daysAgo(new Date(iso)) <= 1 ? when(iso).split(",")[0] : when(iso);
}

/** The line under a rip's name and artist: how many tracks, then what's to check of one ready to review ("2 to check", which stands out), or
 * when a finished one is from ("Yesterday"). One whose take went wrong says how. */
export function facts(j: Job): { text: string; strong?: boolean }[] {
  const tracks = { text: `${j.tracks} track${j.tracks === 1 ? "" : "s"}` };
  if (j.status === "review") return j.to_check ? [tracks, { text: `${j.to_check} to check`, strong: true }] : [tracks];
  if (j.status === "done") return [tracks, { text: day(j.created) }];
  if (j.status === "recorded" && j.take_problem) return [{ text: j.take_problem, strong: true }];
  return [];
}
