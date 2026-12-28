// Which of a rip's views its page shows, by what the rip is doing and what was last chosen here.

import { ACTIVE, STOPPED, type Job } from "./api";

type At = Pick<Job, "status" | "stage" | "made_seen">;

/** What a rip's page shows:
 * - `before`: its tracks are still to be found. It waits for its recording, records, has its release info to give, or
 *   ID'ing didn't finish.
 * - `iding`: its tracks are being ID'd, or wait for their turn.
 * - `files`: they're being made, they're made, or where a make that stopped got to.
 * - `review`: the tracks. */
export type RipView = "before" | "iding" | "files" | "review";

/** The view a rip is at. Between a make that ended and the review, `chosen` is the one last asked for here (null: none
 * yet). Files made are shown first, once; after that the rip opens to its review. */
export function ripView(job: At, chosen: "files" | "review" | null): RipView {
  if (job.status === "review") return "review";
  if (beforeTracks(job)) return "before";
  if (ACTIVE.includes(job.status)) return job.stage === "analyse" ? "iding" : "files";
  return chosen ?? (job.status === "done" && job.made_seen ? "review" : "files");
}

/** Whether the rip's tracks are still to be found (ID'ing didn't finish, or hasn't started): its release info can change. */
export function beforeTracks(job: Pick<Job, "status" | "stage">): boolean {
  return ["new", "recording", "recorded"].includes(job.status) || (STOPPED.includes(job.status) && job.stage === "analyse");
}

/** Whether the rip's events are streaming in: while it runs, or records. */
export function streaming(job: Pick<Job, "status">) {
  return ACTIVE.includes(job.status) || job.status === "recording";
}
