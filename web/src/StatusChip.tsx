// A rip's status as a chip: what it's doing, or what it's waiting for.

import type { Job, Status } from "./api";
import { Chip, type Look } from "./ui";

// A new rip (no recording yet) has no chip: it's New rip with its release info filled in.
const statusLook: Record<Exclude<Status, "new">, [string, Look]> = {
  recording: ["Recording", "live"],
  recorded: ["Recorded", "turn"],
  queued: ["Waiting", "waiting"],
  analysing: ["ID'ing tracks", "working"],
  review: ["Ready to review", "turn"],
  rendering: ["Making files", "working"],
  done: ["Done", "done"],
  failed: ["Failed", "failed"],
  cancelled: ["Stopped", "waiting"],
  interrupted: ["Interrupted", "waiting"],
};

/** A rip's status, as the list and its page show it: what it's doing, or what it's waiting for. `saving`: it's
 * recording, and the recorder is stopping or saving (the server's status is still `recording`). */
export function StatusChip({ job, saving = false }: { job: Pick<Job, "status" | "tracklist" | "take_problem">; saving?: boolean }) {
  if (job.status === "new") return null;
  const [shown, look] = saving && job.status === "recording" ? ["Saving", "working" as const] : statusLook[job.status];
  const label = job.status !== "recorded" ? shown
    : job.take_problem ? "Check the recording" : !job.tracklist ? "Needs release info" : shown;
  return <Chip look={look} spinner>{label}</Chip>;
}
