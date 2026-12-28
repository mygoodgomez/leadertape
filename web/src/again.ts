// ID tracks run again on a rip whose tracks were ID'd, for another release: what it's picked from, what a run keeps, and
// why it can't start.

import type { FitCheck, IdAgain, Job, Plan, PlanRelease } from "./api";
import { misfitHint } from "./fit";
import { notReleased, tracks } from "./unreleased";

/** What "Change release…" (or "Add a release…", to a record that isn't released) opens with: a search for the artist and album
 * there are now. With release info of several lines (tracks typed out, or several links), that, to change: a search would
 * lose what was typed. */
export function toChangeFrom(info: string | null, release: Pick<PlanRelease, "artist" | "album" | "source">): string {
  const given = (info ?? "").trim();
  return given.includes("\n") && release.source !== "none" ? given : [release.artist, release.album].filter(Boolean).join(" ");
}

type Kept = Pick<IdAgain, "kept_edges" | "kept_left_out">;

/** What a run would keep of what's set by hand now. */
export function wouldKeep(plan: Pick<Plan, "tracks">): Kept {
  return {
    kept_edges: plan.tracks.some((t) => t.start_set || t.end_set || t.split_off || !!t.split_after?.moved),
    kept_left_out: plan.tracks.some((t) => !t.make),
  };
}

/** "the start/end points you set and the tracks you left out", with only what there is of the two; "" for neither. */
export function keptWords(kept: Kept): string {
  return [kept.kept_edges && "the start/end points you set", kept.kept_left_out && "the tracks you left out"]
    .filter(Boolean).join(" and ");
}

/** What the run will do with this release info, after "ID tracks": "will work the tracks out for this pressing. It will
 * keep …". */
export function willDo(kept: Kept, info: string): string {
  const words = keptWords(kept), unreleased = notReleased(info);
  const does = unreleased ? unreleased.count === null ? "work out how many tracks there are from the gaps" : `look for ${tracks(unreleased.count)}`
    : `work the tracks out for ${/^\S+:\/\/\S+$/.test(info.trim()) ? "this pressing" : "this release info"}`;
  return `will ${does}.${words && ` It will keep ${words}.`}`;
}

/** And what it will do with the recordings the rip has now, after "ID tracks": "will fit the release across the 2 recordings, in
 * order. It will keep …". */
export function willFit(kept: Kept, recordings: number, info: string | null): string {
  const on = recordings > 1 ? `the ${recordings} recordings` : "the recording";
  const does = notReleased(info ?? "") ? `look for the tracks on ${on}` : recordings > 1 ? `fit the release across ${on}` : `fit the release to ${on}`;
  const words = keptWords(kept);
  return `will ${does}${recordings > 1 ? ", in order" : ""}.${words && ` It will keep ${words}.`}`;
}

/** Why ID tracks can't start again, or null when it can; "" while there's nothing to say of it yet: nothing's picked, or
 * what is, is still being read or checked against the recording. */
export function whyNotAgain(job: Pick<Job, "missing" | "not_allowed">, fit: Pick<FitCheck, "state" | "speed"> | null, ready: boolean): string | null {
  if (job.missing || job.not_allowed) return "The recording can't be read, so its tracks can't be ID'd again.";
  if (!ready || fit?.state === "checking") return "";
  return fit?.state === "misfit" ? misfitHint(fit) : null;
}
