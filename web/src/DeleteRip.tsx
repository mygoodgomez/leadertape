// Deleting a rip: what goes, and the one question the page asks first.

import { useState } from "react";
import type { Job } from "./api";
import { Modal } from "./Modal";
import { Button } from "./ui";

/** What deleting a rip puts in the Trash: its recordings too, those that Leadertape wrote; never the person's own file. */
export function whatGoes(job: Pick<Job, "recordings">): string {
  const all = job.recordings.length, ours = job.recordings.filter((r) => r.ours).length;
  if (!all) return "The rip goes to the Trash.";
  if (ours === all) return `The rip and its ${all > 1 ? "recordings" : "recording"} go to the Trash.`;
  if (!ours) return `The rip goes to the Trash. Your ${all > 1 ? "recordings stay where they are" : "recording stays where it is"}.`;
  const left = all - ours;
  return `The rip and the ${ours > 1 ? "recordings" : "recording"} Leadertape made go to the Trash. Your own ${left > 1 ? "recordings stay where they are" : "recording stays where it is"}.`;
}

/** Asks before a rip is deleted, in a modal: the one place the page asks first. (Start again and the rest
 * don't: what they move to the Trash, Put Back brings back, and asking every time teaches clicking through.)
 * `ask(name, job, run)` opens it for the rip `job`, called `name`; Delete runs `run`, Cancel or Esc does nothing. */
export function useConfirmDelete() {
  const [asked, setAsked] = useState<{ name: string; job: Job; run: () => void } | null>(null);
  const close = () => setAsked(null);
  const element = (
    <Modal open={asked !== null} onClose={close} title="Delete rip" footer={<>
      <Button variant="quiet" onClick={close}>Cancel</Button>
      <Button variant="sure" onClick={() => { const run = asked!.run; close(); run(); }}>Delete</Button>
    </>}>
      <p className="text-sm leading-relaxed">
        Delete <span className="font-medium">{asked?.name}</span>? {asked && whatGoes(asked.job)} Any files made stay where
        they are.
      </p>
    </Modal>
  );
  return { ask: (name: string, job: Job, run: () => void) => setAsked({ name, job, run }), element };
}
