// Another release for a rip whose tracks were ID'd: picking it, under the release's heading in the review, and what's said
// of the tracks once they've been ID'd again for it.

import { useState, type ReactNode } from "react";
import { api, problem, type IdAgain, type Job, type Plan, type PlanRelease, type ProgressEvent } from "./api";
import { keptWords, toChangeFrom, whyNotAgain, willDo, willFit, wouldKeep } from "./again";
import { refreshActivity } from "./activity";
import { Log } from "./Running";
import { ReleaseInfoField, sendable, useRipTracklist } from "./Tracklist";
import { Button, Callout, help, Warn } from "./ui";
import { NOT_RELEASED, withCount } from "./unreleased";

/** What a rip's page does for ID'ing its tracks again. */
export interface AgainActions {
  onJob: (job: Job) => void;               // the rip, as an answer has it
  onFollow: () => void;                    // it's about to change by itself (a release being checked, ID tracks)
  onStart: () => void;                     // ID tracks, with what's picked
  onRevert: () => void;
  onDismiss: () => void;
  busy: string | null;                     // which of them is on its way: "find", "revert" or "dismiss"
}

/** The release info box, to pick another release with, and ID tracks. What's picked waits on the rip, and is checked against
 * the recording as on a new one's; the rip is as it is until ID tracks. */
export function ChangeRelease({ job, plan, release, actions }: {
  job: Job; plan: Plan; release: PlanRelease; actions: AgainActions;
}) {
  const { onJob, onFollow } = actions;
  const tracklist = useRipTracklist(job.id, (j) => { onJob(j); if (j.fit?.state === "checking") onFollow(); },
    (info) => toChangeFrom(info, release));
  const text = tracklist.text.trim();
  const fit = job.fit && job.fit.link === text ? job.fit : null;
  // (Saved, as only then is it known whether it's to be checked.)
  const ready = tracklist.loaded && text !== "" && sendable(tracklist.text, tracklist.check) && tracklist.saved && !tracklist.error;
  const why = whyNotAgain(job, fit, ready);
  const { start, busy, error } = useIdAgain(job, actions);
  return (
    <div className="border-t border-line bg-hover px-4 py-3" role="group" aria-label="Change release">
      <ReleaseInfoField text={tracklist.text} onText={tracklist.setText} check={tracklist.check} disabled={!tracklist.loaded} focused
        memo={`${job.id} again`} fit={job.fit} onKeep={async () => { onJob(await api.keepFit(job.id)); }} none={release.source !== "none"} />
      {tracklist.error && <Warn small className="mt-2">The release info wasn't kept: {tracklist.error}</Warn>}
      <div className="mt-3 border-t border-line pt-3">
        <WillId busy={busy} error={error} disabled={why !== null} onStart={() => start()}>
          {why === null ? <><b className="text-ink">ID tracks</b> {willDo(wouldKeep(plan), text)}</>
            : why || "Pick the release, paste its link or type its tracks. Nothing changes until “ID tracks”."}
        </WillId>
      </div>
    </div>
  );
}

/** ID tracks, run again: with `info`, when it's given, else what waits on the rip. */
function useIdAgain(job: Job, { onJob, onFollow }: AgainActions) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function start(info?: () => Promise<string>) {
    setBusy(true);
    setError(null);
    try {
      if (info) await api.setTracklist(job.id, await info());
      onJob(await api.find(job.id));
      refreshActivity();
      onFollow();
    } catch (e) {
      setError(problem(e));
      setBusy(false);
    }
  }
  return { start, busy, error };
}

/** What ID tracks will do, and the button that does it. */
function WillId({ children, busy, error, disabled, onStart, onCancel }: {
  children: ReactNode; busy: boolean; error: string | null; disabled: boolean; onStart: () => void; onCancel?: () => void;
}) {
  return (
    <>
      <div className="flex items-center gap-4">
        <p className="min-w-0 flex-1 text-sm text-ink-2">{children}</p>
        {onCancel && <Button variant="quiet" className="shrink-0" disabled={busy} onClick={onCancel}>Cancel</Button>}
        <Button variant="primary" className="shrink-0" busy={busy} disabled={disabled} onClick={onStart}>
          ID tracks <span aria-hidden>→</span>
        </Button>
      </div>
      {error && <Warn alert className="mt-2">{error}</Warn>}
    </>
  );
}

/** Another count of tracks, for a record that isn't released: what ID tracks will do with it. Nothing's changed until then, the
 * release info neither; `onCancel` puts the count back. */
export function CountAgain({ job, plan, count, onCancel, actions }: {
  job: Job; plan: Plan; count: number | null; onCancel: () => void; actions: AgainActions;
}) {
  const why = whyNotAgain(job, null, true);
  const { start, busy, error } = useIdAgain(job, actions);
  return (
    <div className="border-t border-line bg-hover px-4 py-3" role="group" aria-label="Another count of tracks">
      <WillId busy={busy} error={error} disabled={why !== null} onCancel={onCancel}
        onStart={() => start(async () => withCount((await api.tracklist(job.id)).text ?? NOT_RELEASED, count))}>
        {why === null ? <><b className="text-ink">ID tracks</b> {willDo(wouldKeep(plan), withCount(NOT_RELEASED, count))}</> : why}
      </WillId>
    </div>
  );
}

/** Under the recordings, once there's another, one fewer or another order: what ID tracks will do with them. */
export function RecordingsAgain({ job, plan, actions }: { job: Job; plan: Plan; actions: AgainActions }) {
  const why = whyNotAgain(job, null, true);
  const { start, busy, error } = useIdAgain(job, actions);
  const unreleased = plan.releases.some((r) => r.source === "none") ? NOT_RELEASED : null;
  return (
    <div className="border-t border-line bg-hover px-5 py-3" role="group" aria-label="The recordings have changed">
      <WillId busy={busy} error={error} disabled={why !== null} onStart={() => start()}>
        {why === null ? <><b className="text-ink">ID tracks</b> {willFit(wouldKeep(plan), job.recordings.length, unreleased)}</> : why}
      </WillId>
    </div>
  );
}

/** Over the tracks, once they've been ID'd again: what was kept, and the way back, until the next change or make. */
export function IddAgain({ again, actions }: { again: IdAgain; actions: AgainActions }) {
  const kept = keptWords(again);
  return (
    <Callout kind="plain" title="Tracks ID'd again." actions={
      <Button variant="quiet" className="-mr-1.5" busy={actions.busy === "revert"} onClick={actions.onRevert}
        {...help("The release, the tracks and their starts and ends as they were before this run of ID tracks")}>
        Revert ID changes
      </Button>
    }>
      {kept && `It kept ${kept}.`}
    </Callout>
  );
}

/** Over the review, when ID'ing them again failed or was stopped: the tracks are as they were. */
export function NotIddAgain({ again, events, actions }: { again: IdAgain; events: ProgressEvent[]; actions: AgainActions }) {
  if (again.state === "stopped") {
    return <Callout kind="plain" title="Stopped. The release and its tracks are as they were." onDismiss={actions.onDismiss} />;
  }
  return (
    <div>
      <Callout kind="failed" title="The tracks couldn't be ID'd again, so they're as they were." onDismiss={actions.onDismiss}
        actions={<Button busy={actions.busy === "find"} onClick={actions.onStart}>Try again</Button>}>
        {again.why}
      </Callout>
      <Log events={events} failed startOpen={false} />
    </div>
  );
}
