// A rip before its tracks are ID'd: waiting for its recording (Record), recording, then the recording, its release
// info and “ID tracks”. And the strip across the top of every rip saying how far it's got.

import { useState, type ReactNode } from "react";
import { STOPPED, api, problem, type Job } from "./api";
import { refreshActivity } from "./activity";
import { ActionBar } from "./frame";
import { go } from "./nav";
import { RecordPanel, RecordingStage } from "./Record";
import { ReleaseInfoField, sendable, useRipTracklist } from "./Tracklist";
import { Button, Callout, Icon, Section, cx } from "./ui";

const BEFORE_TRACKS: Job["status"][] = ["new", "recording", "recorded"];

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
    ...(now === "tracklist" ? [["tracklist", "Release info"] as [Stage, string]] : []),
    ["find", "ID tracks"], ["review", "Review"], ["make", `Make ${job.files_word}`],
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
 * take starting, ID tracks, Start again), so follow it. `onJob`: the rip as it is once its release info is kept
 * (its chip changes). `notice`: what happened to ID'ing that didn't finish, shown under the recording. */
export function BeforeTracks({ job, onChanged, onJob, notice }: {
  job: Job; onChanged: () => void; onJob?: (job: Job) => void; notice?: ReactNode;
}) {
  const tracklist = useRipTracklist(job.id, onJob);
  const field = (empty?: ReactNode) => (
    <>
      <ReleaseInfoField text={tracklist.text} onText={tracklist.setText} check={tracklist.check} empty={empty}
        cover={job.art_url} disabled={!tracklist.loaded} />
      {tracklist.error && <p className="mt-2 text-xs text-accent-ink">The release info wasn't kept: {tracklist.error}</p>}
    </>
  );

  if (job.status === "new") {
    return (
      <div className="mt-8 space-y-6">
        {job.take_problem && <Callout title={job.take_problem} />}
        <RecordPanel rip={job} tracklist={field()} tracklistText={null} tracklistProblem={null}
          onRecording={() => { tracklist.flush(); onChanged(); }} />
      </div>
    );
  }
  if (job.status === "recording") {
    return (
      <div className="mt-8">
        <RecordingStage rip={job} beforeStop={tracklist.flush}
          tracklist={field(<p className="text-mute">It can wait. Without it, the rip asks for it when you press “Stop”.</p>)}
          hasTracklist={tracklist.text.trim() !== "" && sendable(tracklist.text, tracklist.check)} />
      </div>
    );
  }
  return <WhatWasIt job={job} tracklist={tracklist} field={field()} notice={notice} onChanged={onChanged} />;
}

/** The recording is in (or ID'ing didn't finish): under the recording, what's wrong with it if anything, the
 * release info, and in the action bar “ID tracks”, Start again (a recording made here) and Delete rip. */
function WhatWasIt({ job, tracklist, field, notice, onChanged }: {
  job: Job; tracklist: ReturnType<typeof useRipTracklist>; field: ReactNode; notice?: ReactNode; onChanged: () => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stopped = STOPPED.includes(job.status);
  const ready = tracklist.loaded && tracklist.text.trim() !== "" && sendable(tracklist.text, tracklist.check);
  const why = !tracklist.loaded ? null : !tracklist.text.trim() ? "Paste a link to the release, or its tracklist, first."
    : tracklist.check && !tracklist.check.readable ? "Nothing starts until the release info reads cleanly." : null;
  // What's needed first; otherwise, for a recording to check, what Start again does.
  const hint = why ?? (job.take_problem && job.recorded_here ? "The recording goes to the Trash; the rip stays, to record again." : null);

  async function act(name: string, fn: () => Promise<unknown>, after = onChanged) {
    setBusy(name);
    setError(null);
    try {
      await fn();
      refreshActivity();
      after();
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
  const again = () => act("again", () => api.startAgain(job.id));
  const remove = () => act("delete", () => api.remove(job.id), () => go("/rips"));

  return (
    <>
      {/* (The "Recording" box above is JobPage's, so what it plays carries on as the rip goes on to ID'ing.) */}
      <div className="mt-5 space-y-5 [&>section]:mt-0">
        {job.take_problem && <Callout title={job.take_problem} />}
        {notice}
        {error && <Callout tone="red" title={error} onDismiss={() => setError(null)} />}
        <Section title="Release info" aside={stopped ? "If it was wrong, change it, then try again"
          : "“ID tracks” works out where each track starts and ends, and names the files"}>
          {field}
        </Section>
      </div>
      <ActionBar>
        <div className="mr-auto -ml-1.5 flex min-w-0 items-center gap-2">
          {job.recorded_here && (
            <Button variant="danger" onClick={again} busy={busy === "again"} disabled={busy !== null}
              title="The recording goes to the Trash (Put Back in Finder brings it back); the rip stays, to record again">
              Start again
            </Button>
          )}
          <Button variant="danger" onClick={remove} busy={busy === "delete"} disabled={busy !== null}
            title="The rip and its recording go to the Trash (Put Back in Finder brings them back); any files made stay where they are.">
            Delete rip
          </Button>
          {hint && <p className="ml-2 min-w-0 truncate text-sm text-mute">{hint}</p>}
        </div>
        <span title={why ?? undefined}>
          <Button variant="primary" onClick={find} busy={busy === "find"} disabled={!ready || busy !== null}>
            {stopped ? (job.status === "interrupted" ? "Carry on" : "Try again")
              : <>{job.take_problem ? "ID tracks anyway" : "ID tracks"} <span aria-hidden>→</span></>}
          </Button>
        </span>
      </ActionBar>
    </>
  );
}
