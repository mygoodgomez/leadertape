// The steps of a rip, from the recording to its files, and which one it's on.

import type { Job } from "./api";

export type StepKey = "record" | "info" | "find" | "review" | "make";

export interface Step {
  key: StepKey;
  label: string;
  state: "done" | "now" | "next";
}

/** The step a rip is on, by its status. */
function stepOf(job: Pick<Job, "status" | "stage" | "tracklist">): StepKey {
  switch (job.status) {
    case "new": case "recording": return "record";
    case "recorded": return job.tracklist ? "find" : "info";
    case "analysing": return "find";
    case "review": return "review";
    case "rendering": case "done": return "make";
    default: return job.stage === "render" ? "make" : "find";     // waiting its turn, or stopped
  }
}

/** Recording → Release info → ID tracks → Review → Make MP3s, each done, the one it's on, or still to come. A rip made
 * from a file has no Recording. Release info is done as soon as it's there, even while the record still plays. On Done
 * they all are. `reviewing`: its review is on screen, which can be open again after a make: that's the step then. */
export function ripSteps(job: Pick<Job, "status" | "stage" | "tracklist" | "recorded_here" | "files_word">, reviewing = false): Step[] {
  const now = reviewing ? "review" : stepOf(job);
  const steps: [StepKey, string][] = [
    ...(job.recorded_here || now === "record" ? [["record", "Recording"] as [StepKey, string]] : []),
    ["info", "Release info"], ["find", "ID tracks"], ["review", "Review"], ["make", `Make ${job.files_word}`],
  ];
  const at = steps.findIndex(([key]) => key === now);
  const finished = job.status === "done" && !reviewing;
  return steps.map(([key, label], i) => ({
    key, label, state: finished || i < at || (key === "info" && !!job.tracklist) ? "done" : i === at ? "now" : "next",
  }));
}
