// A rip before its tracks are ID'd: waiting for its recording (Record), recording, then the recording, its release
// info and “ID tracks”. And the bar across the top of every page of a rip: whose it is, and how far it's got.

import { useCallback, useState, type ReactNode } from "react";
import { STOPPED, api, problem, type Job } from "./api";
import { refreshActivity } from "./activity";
import { useConfirmDelete, whatGoes } from "./DeleteRip";
import { misfitHint } from "./fit";
import { ActionBar, TopBar } from "./frame";
import { ripName } from "./names";
import { go } from "./nav";
import { RecordBox } from "./Record";
import { RecordingStage } from "./RecordingStage";
import { ripSteps } from "./steps";
import { ReleaseInfoField, isSearch, sendable, useRipTracklist } from "./Tracklist";
import { Button, Callout, cx, help, Icon, Note, Section, Warn } from "./ui";

/** The bar across the top of every page of a rip: whose it is, one quiet `fact` about it as it is now, and how far along
 * it is, with a tick on each step that's done and a square on the one it's on (steps.ts). With the page too narrow for
 * all of that, a step that's done keeps its tick and leaves its words to a screen reader, so the name has room. */
export function RipBar({ job, fact, reviewing = false }: { job: Job; fact?: ReactNode; reviewing?: boolean }) {
  const name = ripName(job);
  const steps = ripSteps(job, reviewing);
  const fit = useCallback((bar: HTMLDivElement | null) => {
    if (!bar) return;
    const title = bar.querySelector("h1")!;
    const measure = () => {
      // Try all the words first, even when widening a bar that's already showing just ticks.
      bar.removeAttribute("data-compact");
      if (title.scrollWidth > title.clientWidth) bar.setAttribute("data-compact", "");
    };
    const resized = new ResizeObserver(measure);
    resized.observe(bar);
    document.fonts.ready.then(measure);
    return () => resized.disconnect();
  }, [name, fact, job.status, job.stage, job.recorded_here, job.files_word, !!job.tracklist, reviewing]);
  return (
    <TopBar>
      <div ref={fit} className="group/bar flex h-record items-center gap-4 px-5" data-testid="rip-bar">
        <div className="flex min-w-0 flex-1 items-baseline gap-3">
          <h1 className="min-w-0 truncate text-sm font-bold" {...help(name)}>{name}</h1>
          {fact && <span className="shrink-0 text-xs whitespace-nowrap text-mute">{fact}</span>}
        </div>
        <ol aria-label="Stages" className="flex shrink-0 items-center gap-2 text-xs whitespace-nowrap">
          {steps.map((s, i) => (
            <li key={s.key} data-step={s.state} className="flex items-center gap-2">
              {i > 0 && <span aria-hidden className="text-faint">→</span>}
              <span aria-current={s.state === "now" ? "step" : undefined}
                className={cx("inline-flex items-center gap-1.5", s.state === "now" ? "font-bold text-ink" : "text-mute")}>
                {s.state === "done" && <Icon name="check" className="size-3" />}
                {s.state === "now" && <span aria-hidden className="size-2 bg-accent" />}
                <span className={cx(s.state === "done" && "group-data-compact/bar:sr-only")}>{s.label}</span>
              </span>
            </li>
          ))}
        </ol>
      </div>
    </TopBar>
  );
}

/** The stage the rip is at before its tracks are found. `onRecordNext`: a side is to be recorded again (RecordingStage).
 * `onChanged`: the rip's status is about to change (a
 * take starting, ID tracks, Start again), so follow it. `onJob`: the rip as it is once its release info is kept
 * (its chip changes). `notice`: what happened to ID'ing that didn't finish, shown under the recording. */
export function BeforeTracks({ job, onChanged, onJob, onRecordNext, notice }: {
  job: Job; onChanged: () => void; onJob?: (job: Job) => void; onRecordNext?: () => void; notice?: ReactNode;
}) {
  // A release picked is checked against the recording, once it's in: its stream is followed again for the answer.
  const tracklist = useRipTracklist(job.id, (j) => { onJob?.(j); if (j.fit?.state === "checking") onChanged(); });
  const field = (empty?: ReactNode) => (
    <>
      <ReleaseInfoField text={tracklist.text} onText={tracklist.setText} check={tracklist.check} empty={empty}
        cover={job.art_url} disabled={!tracklist.loaded} memo={job.id} fit={job.fit}
        onKeep={async () => { onJob?.(await api.keepFit(job.id)); onChanged(); }} />
      {tracklist.error && <Warn small className="mt-2">The release info wasn't kept: {tracklist.error}</Warn>}
    </>
  );

  if (job.status === "new") {
    return (
      <div className="mt-5 space-y-5 [&>section]:mt-0">
        {job.take_problem && <Callout title={job.take_problem} />}
        <RecordBox title="Record" job={job.id} onRecording={() => { tracklist.flush(); onChanged(); }} />
        <Section title="Release info" aside="now, while it records, or after">{field()}</Section>
      </div>
    );
  }
  if (job.status === "recording") {
    return (
      <div>
        <RecordingStage rip={job} tracklist={tracklist} onRecordNext={onRecordNext} />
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
  const confirmDelete = useConfirmDelete();
  const stopped = STOPPED.includes(job.status);
  const ready = tracklist.loaded && tracklist.text.trim() !== "" && sendable(tracklist.text, tracklist.check);
  const misfit = job.fit?.state === "misfit" && job.fit.link === tracklist.text.trim();
  const why = !tracklist.loaded ? null : !tracklist.text.trim() || isSearch(tracklist.text) ? "Pick the release first."
    : tracklist.check && !tracklist.check.readable ? "Nothing starts until the release info reads cleanly."
    : misfit && job.fit ? misfitHint(job.fit) : null;
  // What's needed first; otherwise, for a recording to check, what Start again does.
  const hint = why ?? (job.take_problem && job.recorded_here && job.recordings.length === 1 ? "The recording goes to the Trash; the rip stays, to record again." : null);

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
  const remove = () => confirmDelete.ask(ripName(job), job, () => act("delete", () => api.remove(job.id), () => go("/rips")));

  return (
    <>
      {/* (The "Recording" box above is JobPage's, so what it plays carries on as the rip goes on to ID'ing.) */}
      <div className="mt-5 space-y-5 [&>section]:mt-0">
        {job.take_problem && <Callout title={job.take_problem} />}
        {job.recording_note && <Note>{job.recording_note}</Note>}
        {notice}
        {error && <Callout kind="failed" title={error} onDismiss={() => setError(null)} />}
        <Section title="Release info" aside={stopped ? "If it was wrong, change it, then try again" : undefined}>
          {field}
        </Section>
      </div>
      {confirmDelete.element}
      <ActionBar
        left={<>
          {/* (With several, one's taken out on its own row, and another recorded.) */}
          {job.recorded_here && job.recordings.length === 1 && (
            <Button variant="away" onClick={again} busy={busy === "again"} disabled={busy !== null}
              {...help("The recording goes to the Trash (Put Back in Finder brings it back); the rip stays, to record again")}>
              Start again
            </Button>
          )}
          <Button variant="away" onClick={remove} busy={busy === "delete"} disabled={busy !== null}
            {...help(`${whatGoes(job)} Any files made stay where they are.`)}>
            Delete rip
          </Button>
        </>}
        right={<>
          {hint && <p className="min-w-0 flex-1 text-right text-sm leading-snug text-mute">{hint}</p>}
          <span {...help(why ?? "Works out where each track starts and ends, and names the files")}>
            <Button variant="primary" onClick={find} busy={busy === "find"} disabled={!ready || misfit || busy !== null}>
              {stopped ? (job.status === "interrupted" ? "Carry on" : "Try again")
                : <>{job.take_problem ? "ID tracks anyway" : "ID tracks"} <span aria-hidden>→</span></>}
            </Button>
          </span>
        </>} />
    </>
  );
}
