// What a rip is called: in the sidebar, in the bar across its pages, in a list and in a question.

import type { Job } from "./api";
import { when } from "./format";

/** A rip's name: "Artist – Album" once known, else when it was recorded: "Today, 6:40 PM". (A recording brought in
 * says when it was made; a take made here, when its rip was started.) As `rip_name` in the server's notices.py. */
export function ripName(job: Pick<Job, "title" | "created" | "recorded">): string {
  return job.title ?? when(job.recorded ?? job.created, true);
}

/** A rip in two lines, as the sidebar has it: the album over its artist, so neither is cut short by the other. With no
 * album known, its name over how much was recorded; while it's recording, that isn't known yet, so its name alone. */
export function ripLines(rip: Pick<Job, "title" | "album" | "artist" | "length" | "created" | "recorded">): [string, string | null] {
  if (rip.album) return [rip.album, rip.artist];
  return [ripName(rip), rip.length ? minutesRecorded(rip.length) : null];
}

/** "26 min recorded", or under a minute, "22 s recorded". */
function minutesRecorded(seconds: number): string {
  return seconds < 59.5 ? `${Math.round(seconds)} s recorded` : `${Math.round(seconds / 60)} min recorded`;
}
