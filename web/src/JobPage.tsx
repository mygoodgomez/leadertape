// One rip: progress while it runs, then the found tracks to review. Once the files are made, the success
// screen, once; after that the rip opens to its review, which stays editable: the rip is the document and the
// files made from it are exports, the person's own, which nothing here keeps track of.

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ACTIVE, ApiError, STOPPED, api, filesThere, problem, setOnline, type FilesThere, type Job, type Plan, type PlanRelease, type ProgressEvent } from "./api";
import { FilesBox, MakingBox, StoppedNote, WAITING_FOR_RIP, WaitingForRecording, rowsOf, useWaitingFor } from "./Files";
import { ReportModal } from "./Report";
import { Review, usePlanEdits } from "./Review";
import { refreshActivity, ripName, useActivity, useTurning, watchRip } from "./activity";
import { ActionBar } from "./frame";
import { host } from "./host";
import { go } from "./nav";
import { RecordingBox } from "./RecordingBox";
import { BeforeTracks, StageStrip, beforeTracks } from "./RipStages";
import { RecordedSoFar } from "./Record";
import { BRACKETED, Brackets, Button, Callout, Cover, Icon, Label, Modal, PathButton, ProgressBar, Section, Spinner, StatusChip, cx, duration, fileName, pathText, showAndFlash, useConfirmDelete, when, help } from "./ui";

const STEP_LABELS: Record<string, string> = {
  checksum: "Reading the recording",
  tracklist: "Reading the release info",
  release: "Finding the release",
  analyse: "Analysing the audio",
  match: "Checking tracks against previews",
  level: "Checking the recording",
  tracks: "Working out which tracks were recorded",
  clean: "Cleaning",
};

/** The job, its progress events (replayed, then live) and, once there is one, its plan. */
function useJob(id: string) {
  const [job, setJob] = useState<Job | null>(null);
  const [events, setEvents] = useState<ProgressEvent[]>([]);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);
  // Its plan, once the tracks are ID'd (none yet: a 404). One this Leadertape can't read (a newer one saved it) is
  // said instead of the rip, as a rip it can't read is.
  const loadPlan = useCallback(() => api.plan(id).then(setPlan).catch((e) => {
    if (e instanceof ApiError && e.status === 400) setError(problem(e));
    else setPlan(null);
  }), [id]);

  useEffect(() => {
    let closed = false;
    setEvents([]);
    const es = new EventSource(`/api/jobs/${id}/events`);
    // Each connection replays the job's events from the start, so a reconnect starts the list again. The replay
    // is shown all at once, with the job that follows it: a part of it on its own could be the last run's (its
    // tracks made) without the marker that starts this one.
    let backlog: ProgressEvent[] | null = null;
    es.onopen = () => {
      backlog = [];
      setEvents([]);
      setOnline(true);
    };
    es.addEventListener("progress", (e) => {
      const event: ProgressEvent = JSON.parse((e as MessageEvent).data);
      if (backlog) backlog.push(event);
      else setEvents((xs) => [...xs, event]);
    });
    es.addEventListener("job", (e) => {
      if (backlog) {
        setEvents(backlog);
        backlog = null;
      }
      setJob(JSON.parse((e as MessageEvent).data));
    });
    es.addEventListener("end", () => {
      es.close();
      if (!closed) loadPlan();
    });
    es.onerror = () => {
      // While the browser retries by itself (CONNECTING) the server is down; CLOSED means it refused the stream.
      if (es.readyState === EventSource.CONNECTING) setOnline(false);
      else if (!closed) {
        api.job(id).then(setJob).catch((err) => setError(problem(err)));
      }
    };
    return () => {
      closed = true;
      es.close();
    };
  }, [id, tick, loadPlan]);

  // Reconnecting replays the events from the start: until then there are none, rather than the last run's
  // (which a make just queued would read as its own tracks made).
  const reconnect = useCallback(() => {
    setEvents([]);
    setTick((t) => t + 1);
  }, []);
  return { job, events, plan, error, reconnect, setJob, setPlan, loadPlan };
}

export function JobPage({ id }: { id: string }) {
  const { job, events, plan, error, reconnect, setJob, setPlan, loadPlan } = useJob(id);
  const [busy, setBusy] = useState<string | null>(null);
  const onPlan = useCallback((p: Plan) => {
    setPlan(p);
    api.job(id).then(setJob).catch(() => {});   // its summary (title, tracks, to check) for the header and sidebar
  }, [id, setPlan, setJob]);
  const editor = usePlanEdits(id, onPlan);
  const [actionError, setActionError] = useState<string | null>(null);
  const [editingRelease, setEditingRelease] = useState<string | null>(null);   // whose details are open in Review
  // A make that stopped: where it got to, or its review. Done: the success screen, the first time it's seen
  // after a make, and the review after that (null: as the rip says, before the page has chosen).
  const [view, setView] = useState<"files" | "review" | null>(null);
  // Asked before a make replaces files already there, and the make to go on with.
  const [replacing, setReplacing] = useState<{ there: FilesThere; go: () => void } | null>(null);
  const [report, setReport] = useState(false);
  const confirmDelete = useConfirmDelete();

  // The stream ends once the rip stops running. What changes it then (a take starting or ending, Find tracks
  // started on another page, the queue reaching it) shows in the activity, asked every few seconds: follow it.
  const activity = useActivity();
  useEffect(() => {
    watchRip(id);
    return () => watchRip(null);
  }, [id]);
  const fresh = activity?.asked === id ? activity.open?.status : undefined;
  useEffect(() => {
    if (fresh && job && fresh !== job.status && !streaming(job)) reconnect();
  }, [fresh]); // eslint-disable-line react-hooks/exhaustive-deps
  // Its recording moved away (or put back) while the page is open: the activity says so too.
  // So does one Leadertape isn't allowed to read where it is (macOS refused its folder), or is again.
  const gone = activity?.asked === id ? activity.open?.missing : undefined;
  const refused = activity?.asked === id && activity.open ? activity.open.not_allowed : undefined;
  useEffect(() => {
    if (gone !== undefined && job && gone !== job.missing) setJob({ ...job, missing: gone });
  }, [gone]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (refused !== undefined && job && refused !== job.not_allowed) setJob({ ...job, not_allowed: refused });
  }, [refused]); // eslint-disable-line react-hooks/exhaustive-deps
  // Each time the recording is found again, everything that reads it starts afresh (its waveform, what plays).
  const [found, setFound] = useState(0);
  // And the other way: what this page sees change (a recording saved, ID'ing done), the sidebar shows at once.
  // A make starting or ending shows its files (or where it got to) first.
  const was = useRef<Job["status"] | undefined>(undefined);
  useEffect(() => {
    if (job) refreshActivity();
    const running = (s?: Job["status"]) => !!s && ACTIVE.includes(s);
    if (job && (running(job.status) || running(was.current))) setView("files");
    was.current = job?.status;
  }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  // Files made and the success screen not seen yet (a make that finished here, or while the page was closed):
  // it's shown, and said to be, so the rip opens to its review from now on.
  useEffect(() => {
    if (job?.status !== "done" || job.made_seen) return;
    setView("files");
    api.seen(id).then(setJob).catch(() => {});
  }, [job?.status, job?.made_seen]); // eslint-disable-line react-hooks/exhaustive-deps
  // Opened while the files are made, or after a make stopped: the tracks, for the rows (the plan comes by itself
  // once the stream ends).
  const making = job?.stage === "render" && (ACTIVE.includes(job.status) || STOPPED.includes(job.status));
  useEffect(() => {
    if (making && !plan) loadPlan();
  }, [making]); // eslint-disable-line react-hooks/exhaustive-deps

  async function act(name: string, fn: () => Promise<unknown>, after?: (result: unknown) => void) {
    setBusy(name);
    setActionError(null);
    try {
      const result = await fn();
      if (result && typeof result === "object" && "id" in result) setJob(result as Job);
      after ? after(result) : reconnect();
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  if (error) {
    return <p className="mt-10 text-sm text-mute">{error === "No such rip." ? "This rip has been deleted." : error}</p>;
  }
  if (!job) {
    return <div className="mt-16 flex justify-center text-mute"><Spinner /></div>;
  }

  const active = ACTIVE.includes(job.status);
  const before = beforeTracks(job);
  const stopped = STOPPED.includes(job.status);
  const rendering = job.stage === "render" && (active || stopped || job.status === "done");   // the files
  const madeStop = stopped && job.stage === "render";
  const shown = view ?? (job.status === "done" && job.made_seen ? "review" : "files");
  const reviewing = plan && (job.status === "review" || ((job.status === "done" || madeStop) && shown === "review"));
  // A finished rip opening to its review: nothing of the success screen while its plan comes.
  const toReview = job.status === "done" && shown === "review";
  const release = plan?.releases[0];
  const several = plan && plan.releases.length > 1 ? plan : undefined;
  /** Open release `n`'s details under its heading in the tracks (or, `open` false, only go to it), scrolled
   * to and outlined for a moment: from a thing to check about the release. */
  const showRelease = (n: number, open = true) => {
    if (open && plan) setEditingRelease(plan.releases[n].id);
    setTimeout(() => showAndFlash(document.getElementById(`release-${n}`)), 0);
  };
  // Make files, or a make that stopped tried again: files of the same names already there are replaced only once
  // the person says so (asked now, on disk; not about those the stopped make wrote itself).
  const start = (name: string, request: typeof api.render, replace = false) =>
    act(name, () => request(id, replace).catch((e) => {
      const there = filesThere(e);
      if (!there) throw e;
      setReplacing({ there, go: () => start(name, request, true) });
      return null;
    }), (started) => { if (started) reconnect(); });
  const make = () => start("render", api.render);
  const retry = () => start("retry", api.retry);
  const reveal = (file?: string) => act("reveal", () => api.reveal(id, file), () => {});
  const remove = () => confirmDelete.ask(ripName(job), job, () => act("delete", () => api.remove(id), () => { refreshActivity(); go("/rips"); }));
  const rows = plan && rendering ? rowsOf(job, plan, events) : null;
  const files = plan?.files_word ?? job.files_word;
  const again = job.status === "interrupted" ? "Carry on" : job.status === "cancelled" && madeStop ? <>Make {files} <span aria-hidden>→</span></> : "Try again";

  return (
    <Fragment key={found}>
      {confirmDelete.element}
      {/* The review is the window itself: its recording, its tracks and its inspector, with no header. */}
      {!reviewing && !toReview && <Header job={job} plan={plan} rendering={rendering} several={several} release={release}
        saving={activity?.take?.job === id && (activity.take.phase === "stopping" || activity.take.phase === "saving")} />}
      {!rendering && !reviewing && !toReview && job.status !== "recording" && <StageStrip job={job} />}

      {actionError && <div className={reviewing ? "mb-4" : "mt-6"}><Callout tone="red" title={actionError} /></div>}
      {job.missing && job.recording && (
        <div className={reviewing ? "mb-4" : "mt-6"}>
          <MissingRecording job={job} onFound={(j) => { setJob(j); setFound((n) => n + 1); reconnect(); }} />
        </div>
      )}
      {job.not_allowed && (
        <div className={reviewing ? "mb-4" : "mt-6"}><NotAllowed sentence={job.not_allowed} /></div>
      )}

      {/* Before the tracks are ID'd, once the recording's in: the same box, so what it plays carries on as
          ID'ing starts, or is cancelled. */}
      {((before && job.status !== "new" && job.status !== "recording") || (active && job.stage === "analyse")) && (
        <div className="mt-6 [&>section]:mt-0"><RecordingBox job={job} /></div>
      )}
      {active && !(job.stage === "render" && plan) && <Progress job={job} events={events} />}

      {rendering && plan && rows && !reviewing && (
        <>
          {stopped && <div className="mt-5"><StoppedNote job={job} made={rows.count} total={plan.tracks.length} /></div>}
          {job.status === "done"
            ? <FilesBox job={job} plan={plan} onReport={() => setReport(true)} onReveal={reveal} />
            : <MakingBox job={job} plan={plan} events={events} title={job.status === "cancelled" ? "Where it got to" : "Making files"} />}
          {active && <p className="mt-4 text-xs text-mute">You can close this page; it keeps going, and you'll get a notification.</p>}
          {job.status !== "done" && <Log events={events} startOpen={job.status === "failed"} />}
        </>
      )}
      {job.status === "done" && <ReportModal jobId={id} open={report} onClose={() => setReport(false)} />}

      {/* ID'ing that didn't finish says what happened, over the release info to try again with. */}
      {before && <BeforeTracks job={job} onChanged={reconnect} onJob={setJob} notice={stopped && (
        <div>
          <StoppedNote job={job} made={0} total={0} />
          <Log events={events} startOpen={job.status === "failed"} />
        </div>
      )} />}

      {/* Over the review of a rip whose files are made: that they were, where to, and how (the report). Nothing
          about the files as they are now: they're the person's. */}
      {reviewing && job.status === "done" && <MadeLine folder={plan.folder} onReport={() => setReport(true)}
        onShow={() => act("reveal", () => api.revealAll(id), () => {})} />}
      <ReplaceFiles jobId={id} there={replacing?.there ?? null} files={files} onCancel={() => setReplacing(null)}
        onReplace={() => { setReplacing(null); replacing?.go(); }} />
      {/* The review has its own bar: playing it, then Delete rip and what's next. */}
      {reviewing && <Review job={job} plan={plan} editor={editor} editingRelease={editingRelease}
        onEditRelease={setEditingRelease} onShowRelease={showRelease} bar={{
          deleting: busy === "delete", onDelete: remove,
          // A make that stopped: back to where it got to, and on with it.
          onBack: madeStop ? () => setView("files") : undefined,
          next: job.status === "review" || job.status === "done" ? { label: <>{`Make ${files}`} <span aria-hidden>→</span></>, busy: busy === "render", run: make }
            : madeStop ? { label: again, busy: busy === "retry", run: retry }
            : undefined,
        }} />}

      {/* Before the tracks are ID'd, once the recording's in, BeforeTracks has the bar; the review has its own. */}
      {job.status !== "recording" && !reviewing && !toReview && !(before && job.status !== "new") && <ActionBar>
        {job.status === "rendering" && <p className="mr-auto text-sm text-mute">Recording waits while the files are made.</p>}
        {active && job.stage === "render" && (
          <Button variant="danger" onClick={() => act("cancel", () => api.cancel(id))} busy={busy === "cancel"}>Stop</Button>
        )}
        {/* ID'ing, or waiting to: Cancel puts the rip back as it was before “ID tracks”. */}
        {active && job.stage === "analyse" && (
          <Button variant="danger" className="mr-auto -ml-1.5" onClick={() => act("cancel", () => api.cancel(id))} busy={busy === "cancel"}
            {...help("Stop ID'ing the tracks. The recording and its release info stay as they are, for “ID tracks” again.")}>
            Cancel
          </Button>
        )}
        {!active && (
          <Button variant="danger" className="mr-auto -ml-3" busy={busy === "delete"}
            {...help(`The rip and its recording go to the Trash; any files made stay where they are.`)}
            onClick={remove}>
            Delete rip
          </Button>
        )}
        {/* A make that stopped: where it got to, and its review. */}
        {madeStop && plan && (
          <Button variant={job.status === "cancelled" ? "secondary" : "ghost"} onClick={() => setView("review")}>
            Back to review
          </Button>
        )}
        {stopped && !before && (
          <Button variant="primary" onClick={retry} busy={busy === "retry"}>{again}</Button>
        )}
        {job.status === "review" && (
          <Button variant="primary" onClick={make} busy={busy === "render"}>{`Make ${files}`}</Button>
        )}
        {job.status === "done" && <>
          <Button variant="ghost" onClick={() => setView("review")}>Back to review</Button>
          <Button onClick={() => setReport(true)}>View report</Button>
        </>}
      </ActionBar>}
    </Fragment>
  );
}

/** The rip's cover, name and status, and a line under the name: once the files are being made, by whom, where
 * they go and what they are; before, the recording as far as there is one (counting up while it records). The
 * chip says Saving while the recording saves; a drawn record turns while it records. (The review has no header.) */
function Header({ job, plan, rendering, several, release, saving }: {
  job: Job; plan: Plan | null; rendering: boolean; several?: Plan; release?: PlanRelease; saving: boolean;
}) {
  const line = rendering && plan ? [plan.releases.length > 1 ? "Various" : release?.artist, pathText(plan.folder), plan.making]
    .filter(Boolean).join(" // ")
    : takeLine(job);
  const turning = useTurning(job.id);
  return (
    <div className="flex min-w-0 items-center gap-4">
      {several ? <Covers plan={several} className="size-24" />
        : <Cover url={release?.art_url ?? job.art_url} className="size-24" turning={turning} />}
      <div className="min-w-0 flex-1">
        <Label className="truncate"><span {...help(job.id)}>Rip <span className="text-faint">//</span> {when(job.created, true)}</span></Label>
        <h1 className="mt-1 truncate text-2xl font-bold tracking-tight">{ripName(job)}</h1>
        <p className="mt-1 truncate text-sm text-mute"
          {...help(rendering && plan ? plan.folder : job.recording ?? undefined)}>
          {job.status === "recording" ? <>{job.artist && `${job.artist} // `}<RecordedSoFar job={job} /></> : line}
        </p>
      </div>
      <StatusChip job={job} saving={saving} />
    </div>
  );
}

/** Whether the rip's events are streaming in: while it runs, or records. */
function streaming(job: Job) {
  return ACTIVE.includes(job.status) || job.status === "recording";
}

/** Before the tracks are ID'd: the recording, as far as there is one ("Headhunters // 21:40 recorded"). */
function takeLine(job: Job) {
  if (job.status === "new") return "Waiting for its recording";
  if (job.status === "recording") return `Recording · ${fileName(job.recording ?? "")}`;
  return [job.artist, job.length ? `${duration(job.length)} recorded` : job.recording && fileName(job.recording)].filter(Boolean).join(" // ");
}

/** Up to four releases' covers, two by two, with hairlines between; two go corner to corner, and past four
 * the last square says how many more. */
function Covers({ plan, className }: { plan: Plan; className?: string }) {
  const rels = plan.releases;
  const cells = rels.length === 2 ? [rels[0], null, null, rels[1]]
    : rels.length > 4 ? [...rels.slice(0, 3), "more" as const]
    : [...rels, ...Array(4 - rels.length).fill(null)];
  return (
    <div className={cx("grid shrink-0 grid-cols-2 grid-rows-2 gap-px border border-ink bg-ink", className)}>
      {cells.map((c, i) => (
        <div key={i} className="min-h-0 min-w-0 overflow-hidden bg-panel">
          {c === "more"
            ? <span className="tabular grid size-full place-items-center text-xs text-mute">+{rels.length - 3}</span>
            : c && <Cover url={c.art_url} bare className="size-full" />}
        </div>
      ))}
    </div>
  );
}

// --- progress -------------------------------------------------------------------------------------

interface StepState {
  key: string;
  label: string;
  state: "done" | "current" | "pending";
  detail?: string;
  url?: string;     // the page the detail is about, such as the release found on Discogs
}

function steps(job: Job, events: ProgressEvent[]): StepState[] {
  // Only this run's events: everything after the last "stage" marker.
  const lastStage = events.map((e) => e.kind).lastIndexOf("stage");
  const run = lastStage >= 0 ? events.slice(lastStage + 1) : events;
  const expected = job.stage === "render"
    ? [...(job.settings.clean !== "none" ? ["clean"] : []), "encode"]
    : ["tracklist", "release", "checksum", "analyse", "match", "level"];
  const seen: string[] = [];
  const detail: Record<string, string> = {};
  const urls: Record<string, string | undefined> = {};
  const lines: Record<string, number> = {};
  let current: string | null = null;
  for (const e of run) {
    if (e.kind === "step" && e.step) {
      current = e.step;
      if (!seen.includes(e.step)) seen.push(e.step);
    } else if (current && (e.kind === "log" || e.kind === "warning") && e.text.trim()) {
      lines[current] = (lines[current] ?? 0) + 1;
      if (current === "tracklist" && lines[current] > 1) continue;      // the first release's line stands for them
      detail[current] = plainDetail(current, e.text.trim(), lines[current]);
      urls[current] = /^Found\b/i.test(e.text.trim()) ? e.text.match(URL_RE)?.[0] : undefined;
    }
  }
  const order = [...new Set([...expected, ...seen])].sort((a, b) => {
    const ia = seen.indexOf(a), ib = seen.indexOf(b);
    if (ia >= 0 && ib >= 0) return ia - ib;
    return expected.indexOf(a) - expected.indexOf(b);
  });
  const at = current ? order.indexOf(current) : -1;
  return order.map((key, i) => ({
    key,
    label: key === "encode" ? "Making the files" : STEP_LABELS[key] ?? key,
    state: i < at ? "done" : i === at ? "current" : "pending",
    detail: detail[key],
    url: urls[key],
  }));
}

/** A step's latest log line, said simply. */
function plainDetail(step: string, text: string, count: number): string {
  if (step === "match") return `${count} checked against ${count === 1 ? "its preview" : "their previews"}`;
  const found = text.match(/^Found(?: on| \()(\w+)\)?:/i);
  if (found) {
    const where = { apple: "Apple Music", discogs: "Discogs", bandcamp: "Bandcamp", web: "the web" }[found[1].toLowerCase()] ?? found[1];
    return `Found on ${where}`;
  }
  return text.replace(/^! /, "");
}

/** ID'ing (or, until its rows can show, making the files) as it goes. Waiting its turn: what for, and that it
 * starts by itself (a warning while a record plays). Then the steps as a checklist, under a bar for how far it's
 * got. */
function Progress({ job, events }: { job: Job; events: ProgressEvent[] }) {
  const list = useMemo(() => steps(job, events), [job, events]);
  const waitingFor = useWaitingFor();
  if (job.status === "queued") {
    if (waitingFor === "recording") return <div className="mt-5"><WaitingForRecording stage={job.stage} /></div>;
    return (
      <Section title="Waiting" className="mt-5">
        <p className="flex items-baseline gap-2.5 text-sm"><span aria-hidden className="text-faint">·</span>{WAITING_FOR_RIP}</p>
        <p className="mt-2 text-xs text-mute">
          {job.stage === "render" ? "Making the files" : "“ID tracks”"} starts by itself once it's done.
        </p>
      </Section>
    );
  }
  const at = list.findIndex((s) => s.state === "current");
  const fraction = at < 0 ? 0 : (at + Math.min(1, Math.max(0, job.fraction ?? 0))) / list.length;
  return (
    <Section title="Progress" className="mt-5">
      <ProgressBar fraction={fraction} label="How far it's got" />
      <ol className="mt-4 border-b border-dashed border-line-strong">
        {list.map((s) => (
          <Check key={s.key} state={s.state} label={s.label} title={s.detail} aside={s.detail && s.state !== "pending" && (
            s.url ? (
              <a href={s.url} target="_blank" rel="noreferrer noopener"
                className="inline-flex items-center gap-1 underline decoration-dotted underline-offset-4 hover:text-ink">
                {s.detail} <Icon name="external" className="size-3" />
              </a>
            ) : s.detail
          )} />
        ))}
      </ol>
      <div className="mt-4"><StillGoing events={events} /></div>
    </Section>
  );
}

/** One line of a checklist: ticked when done, a spinner while it's being done, a dot until then; what it found
 * at the right. */
function Check({ state, label, title, aside }: {
  state: StepState["state"]; label: string; title?: string; aside?: React.ReactNode;
}) {
  return (
    <li className="flex min-h-9 items-center gap-3 border-t border-dashed border-line-strong py-1.5 text-sm">
      <span className={cx("grid w-4 shrink-0 place-items-center", state === "current" ? "text-accent-ink" : "text-faint")}>
        {state === "done" ? <Icon name="check" className="size-3.5 text-ink" /> : state === "current" ? <Spinner /> : <span aria-hidden>·</span>}
      </span>
      <span className={cx("min-w-0 flex-1 truncate", state === "pending" ? "text-mute" : state === "current" && "font-medium")}>{label}</span>
      {aside && <span className="min-w-0 max-w-[50%] shrink truncate text-xs text-mute" {...help(title, true)}>{aside}</span>}
    </li>
  );
}

function StillGoing({ events }: { events: ProgressEvent[] }) {
  return (
    <>
      <p className="text-xs text-mute">You can close this page; it keeps going, and you'll get a notification.</p>
      <Log events={events} />
    </>
  );
}

function Log({ events, startOpen = false }: { events: ProgressEvent[]; startOpen?: boolean }) {
  const [open, setOpen] = useState(startOpen);
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    if (open) end.current?.scrollIntoView({ block: "nearest" });
  }, [open, events.length]);
  const lines = events.filter((e) => e.kind !== "stage");
  if (!lines.length) return null;
  return (
    <div className="mt-4">
      <Button variant="ghost" className="-ml-1.5 h-7 text-xs" onClick={() => setOpen(!open)}>
        {open ? "Hide details" : "Show details"}
      </Button>
      {open && (
        <div className="mt-2 max-h-80 overflow-auto border border-line bg-paper p-3 font-mono text-xs leading-5 whitespace-pre-wrap">
          {lines.map((e, i) => (
            <div key={i} className={cx(e.kind === "warning" && "text-accent-ink",
              e.kind === "error" && "bg-accent-soft text-accent-ink")}>
              <span aria-hidden className="mr-2 text-faint select-none">{String(i + 1).padStart(3, "0")}</span>
              {linkify(e.kind === "warning" ? `! ${e.text}` : e.text)}
            </div>
          ))}
          <div ref={end} />
        </div>
      )}
    </div>
  );
}

const URL_RE = /https?:\/\/[^\s)<>"“”]+/;

/** Text with its web addresses as links that open in a new tab. */
function linkify(text: string): React.ReactNode {
  const parts = text.split(new RegExp(`(${URL_RE.source})`, "g"));
  if (parts.length === 1) return text;
  return parts.map((p, i) => i % 2
    ? <a key={i} href={p} target="_blank" rel="noreferrer noopener" className="underline decoration-dotted underline-offset-4 hover:text-ink">{p}</a>
    : p);
}

// --- the files ------------------------------------------------------------------------------------

/** Over the review of a finished rip: a quiet line that its files were made, and the report of how. It checks
 * nothing: once made, the files are the person's, to rename, move or delete. */
/** A rip whose recording isn't where it was: says so, and where it was. In the Mac app, “Locate…” finds it
 * where it's gone (the same recording, by its checksum); a browser can't hand over a file's path, so there it can
 * only be put back. */
function MissingRecording({ job, onFound }: { job: Job; onFound: (job: Job) => void }) {
  const recording = job.recording ?? "";
  const folder = recording.slice(0, recording.lastIndexOf("/")) || "/";
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function locate() {
    setError(null);
    const path = await host.chooseFile("locate", folder);
    if (!path) return;
    setBusy(true);
    try {
      onFound(await api.locate(job.id, path));
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Callout title={`Can't find “${fileName(recording)}”.`}>
      <p className="flex flex-wrap items-center gap-x-1.5 text-ink-2">
        It was in <span className="font-mono text-xs text-ink" {...help(folder)}>{pathText(folder)}</span>.
      </p>
      <p className="mt-1.5 text-ink-2">
        {host.native
          ? <>If it's been moved or renamed, “Locate…” finds it. If it's on a disk that isn't plugged in, plug it in.</>
          : <>Put it back there, or plug in the disk it's on, to hear it, ID its tracks or make its files.</>}
      </p>
      {host.native && (
        <div className="mt-3 flex items-center gap-3">
          <Button onClick={locate} busy={busy}>Locate…</Button>
          {error && <span role="alert" className="text-xs text-accent-ink">{error}</span>}
        </div>
      )}
    </Callout>
  );
}

/** The rip's recording is in a folder Leadertape isn't allowed to read (macOS refused it): the engine's sentence,
 * and in the app, System Settings, where it can be allowed. Allowed, the box goes by itself (the activity says so). */
function NotAllowed({ sentence }: { sentence: string }) {
  return (
    <Callout title={sentence}>
      {host.native && (
        <div className="mt-1 flex items-center gap-3">
          <Button onClick={host.openFilesAndFoldersSettings}>Open System Settings</Button>
        </div>
      )}
    </Callout>
  );
}

/** Over the review of a rip whose files are made: "✓ Made · Music › Leadertape › … · [ View report ]". The folder
 * is the one the files went in (with several releases, the one their folders share); pressing it shows it in the
 * Finder, with the rip's files in it selected (or its releases' folders). */
function MadeLine({ folder, onShow, onReport }: { folder: string; onShow: () => void; onReport: () => void }) {
  return (
    <p className="mb-4 flex min-w-0 items-center gap-x-3 text-sm text-mute">
      <Icon name="check" className="size-3.5 shrink-0" />
      <span>Made</span>
      <span aria-hidden>·</span>
      <PathButton path={folder} onShow={onShow} className="min-w-0 shrink text-ink-2" />
      <span aria-hidden>·</span>
      <button type="button" className={cx(BRACKETED, "shrink-0")} onClick={onReport}>
        <Brackets>View report</Brackets>
      </button>
    </p>
  );
}

/** A file or folder named in a sentence or a list, which shows it in the Finder when pressed (as `PathButton`, for
 * a folder on a line of its own). */
function ShownPath({ path, onShow, className, children }: {
  path: string; onShow: () => void; className?: string; children: string;
}) {
  return (
    <button type="button" onClick={onShow} {...help(`Show in Finder\n${path}`)}
      className={cx("cursor-pointer text-left underline-offset-4 decoration-1 hover:underline focus-visible:underline", className)}>
      {children}
    </button>
  );
}

/** Asked before Make files replaces files of the same names already where they go (from an earlier make, or
 * anything else there): "Replace" makes them, over those; "Cancel" leaves everything as it is. To look at them
 * first, or move them out of the way, the folder and each name show it in the Finder; the question stays open. */
function ReplaceFiles({ jobId, there, files, onCancel, onReplace }: {
  jobId: string; there: FilesThere | null; files: string; onCancel: () => void; onReplace: () => void;
}) {
  const n = there?.files.length ?? 0;
  const [error, setError] = useState<string | null>(null);      // here, as the page's own is behind this
  useEffect(() => setError(null), [there]);
  const show = (name?: string) => {
    setError(null);
    api.revealThere(jobId, name).catch((e) => setError(problem(e)));
  };
  return (
    <Modal open={there !== null} onClose={onCancel} title={`Replace ${n === 1 ? "file" : "files"}`} width="medium" footer={<>
      <p className="mr-auto text-xs text-mute">This writes the {files} anew, from the rip's current settings.</p>
      <Button variant="ghost" onClick={onCancel}>Cancel</Button>
      <Button variant="danger" onClick={onReplace}>Replace</Button>
    </>}>
      <p className="text-sm leading-relaxed">
        {n === 1 ? "1 file with this name is" : `${n} files with these names are`} already
        in {there && <ShownPath path={there.path} onShow={() => show()} className="font-medium">{pathText(there.path)}</ShownPath>}. Replace {n === 1 ? "it" : "them"}?
      </p>
      <ul aria-label="Files already there" className="mt-3 max-h-48 overflow-y-auto border-t border-dashed border-line-strong py-1.5 text-xs text-ink-2">
        {there?.files.map((f) => (
          <li key={f} className="flex">
            <ShownPath path={`${there.path}/${f}`} onShow={() => show(f)} className="min-w-0 truncate py-0.5">{f}</ShownPath>
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="mt-3 text-sm text-accent-ink">{error}</p>}
    </Modal>
  );
}
