// A rip before its tracks are found: waiting for its take (Record), recording, then "What was it?" (the
// tracklist, and Find tracks). And the strip across the top of every rip saying how far it's got.

import { useState } from "react";
import { api, problem, type Job } from "./api";
import { refreshActivity } from "./activity";
import { RecordPanel, RecordingStage } from "./Record";
import { TracklistField, sendable, useRipTracklist } from "./Tracklist";
import { Button, Callout, Icon, Section, cx } from "./ui";

const BEFORE_TRACKS: Job["status"][] = ["new", "recording", "recorded"];
const STOPPED: Job["status"][] = ["failed", "cancelled", "interrupted"];

/** Whether the rip's tracks are still to be found (Find tracks didn't finish, or hasn't started): its tracklist
 * can change, and this page shows the stage it's at. */
export function beforeTracks(job: Job): boolean {
  return BEFORE_TRACKS.includes(job.status) || (STOPPED.includes(job.status) && job.stage === "analyse");
}

type Stage = "record" | "tracklist" | "find" | "review" | "make";

function stageOf(job: Job): Stage {
  switch (job.status) {
    case "new": case "recording": return "record";
    case "recorded": return job.tracklist ? "find" : "tracklist";
    case "analysing": return "find";
    case "review": return "review";
    case "rendering": case "done": return "make";
    default: return job.stage === "render" ? "make" : "find";     // waiting its turn, or stopped
  }
}

/** Record · Tracklist · Find tracks · Review · Make AIFFs: Record only for a take recorded here, Tracklist only
 * while the rip waits for one. */
export function StageStrip({ job }: { job: Job }) {
  const now = stageOf(job);
  const stages: [Stage, string][] = [
    ...(job.recorded_here ? [["record", "Record"] as [Stage, string]] : []),
    ...(now === "tracklist" ? [["tracklist", "Tracklist"] as [Stage, string]] : []),
    ["find", "Find tracks"], ["review", "Review"], ["make", `Make ${job.files_word}`],
  ];
  const at = stages.findIndex(([s]) => s === now);
  const stopped = STOPPED.includes(job.status);
  return (
    <ol aria-label="Stages" className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs">
      {stages.map(([key, label], i) => {
        const done = i < at || job.status === "done";
        const current = i === at && !done;
        return (
          <li key={key} className="flex items-center gap-2">
            {i > 0 && <span aria-hidden className="text-faint">→</span>}
            <span aria-current={current ? "step" : undefined}
              className={cx("inline-flex items-center gap-1",
                done ? "text-ink" : current ? cx("font-medium", stopped ? "text-mute line-through" : "text-accent-ink") : "text-faint")}>
              {done && <Icon name="check" className="size-3" />}{label}
            </span>
          </li>
        );
      })}
    </ol>
  );
}

/** The stage the rip is at before its tracks are found. `onChanged`: the rip's status is about to change (a
 * take starting, Find tracks, Start again), so follow it. */
export function BeforeTracks({ job, onChanged }: { job: Job; onChanged: () => void }) {
  const tracklist = useRipTracklist(job.id);
  const field = (compact: boolean) => (
    <>
      <TracklistField text={tracklist.text} onText={tracklist.setText} check={tracklist.check} compact={compact}
        disabled={!tracklist.loaded} />
      {tracklist.error && <p className="mt-1 text-xs text-accent-ink">The tracklist wasn't kept: {tracklist.error}</p>}
    </>
  );

  if (job.status === "new") {
    return (
      <div className="mt-8 space-y-6">
        {job.take_problem && <Callout title={job.take_problem} />}
        <RecordPanel rip={job} tracklist={field(true)} tracklistText={null} tracklistProblem={null}
          onRecording={() => { tracklist.flush(); onChanged(); }} />
      </div>
    );
  }
  if (job.status === "recording") {
    return (
      <div className="mt-8">
        <RecordingStage rip={job} tracklist={field(true)} beforeStop={tracklist.flush}
          hasTracklist={tracklist.text.trim() !== "" && sendable(tracklist.text, tracklist.check)} />
      </div>
    );
  }
  return <WhatWasIt job={job} tracklist={tracklist} field={field(false)} onChanged={onChanged} />;
}

/** The take is in (or Find tracks didn't finish): the tracklist, Find tracks, and (a take recorded here) Start
 * again. A take that stopped by itself says when and why first. */
function WhatWasIt({ job, tracklist, field, onChanged }: {
  job: Job; tracklist: ReturnType<typeof useRipTracklist>; field: React.ReactNode; onChanged: () => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stopped = STOPPED.includes(job.status);
  const ready = tracklist.loaded && tracklist.text.trim() !== "" && sendable(tracklist.text, tracklist.check);
  const why = !tracklist.loaded ? null : !tracklist.text.trim() ? "Paste a link to the release, or its tracklist, first."
    : tracklist.check && !tracklist.check.readable ? tracklist.check.problem : null;

  async function act(name: string, fn: () => Promise<unknown>) {
    setBusy(name);
    setError(null);
    try {
      await fn();
      refreshActivity();
      onChanged();
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(null);
    }
  }
  const find = () => act("find", async () => {
    await tracklist.flush();
    await api.find(job.id);
  });
  const again = () => {
    if (confirm("Put this take in the Trash and record it again? (Put Back in Finder brings it back.)")) {
      act("again", () => api.startAgain(job.id));
    }
  };

  return (
    <div className="mt-8 space-y-6">
      {job.take_problem && <Callout title={job.take_problem} />}
      <Section title={stopped ? "Tracklist" : "What was it?"}>
        {error && <div className="mb-5"><Callout tone="red" title={error} onDismiss={() => setError(null)} /></div>}
        <p className="mb-3 text-sm text-mute">
          {stopped ? "If it was wrong, change it, then try again."
            : "A link to the release, or its tracklist: Find tracks works out where each track starts and ends, and names the files."}
        </p>
        {field}
        <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-dotted border-line-strong pt-4">
          <span title={why ?? undefined}>
            <Button variant="primary" onClick={find} busy={busy === "find"} disabled={!ready || busy !== null}>
              {stopped ? "Try again" : <>Find tracks <span aria-hidden>→</span></>}
            </Button>
          </span>
          {job.recorded_here && (
            <Button variant="danger" onClick={again} busy={busy === "again"} disabled={busy !== null}
              title="The take goes to the Trash (Put Back in Finder brings it back); the rip stays, to record again">
              Start again
            </Button>
          )}
          {tracklist.loaded && !tracklist.text.trim() && <p className="ml-auto text-xs text-mute">{why}</p>}
        </div>
      </Section>
    </div>
  );
}
