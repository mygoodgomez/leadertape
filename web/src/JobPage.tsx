// One rip: progress while it runs, then the found tracks to review, which stay editable once the files are
// made (making them again when something's changed).

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ACTIVE, STOPPED, api, problem, setOnline, type Job, type Plan, type PlanRelease, type ProgressEvent } from "./api";
import { FilesBox, MakingBox, StoppedNote, folderName, rowsOf, useWaitingFor } from "./Files";
import { ReportButton, ReportModal } from "./Report";
import { Review, usePlanEdits } from "./Review";
import { refreshActivity, ripName, useActivity, useTurning, watchRip } from "./activity";
import { ActionBar } from "./frame";
import { go } from "./nav";
import { RecordingBox } from "./RecordingBox";
import { BeforeTracks, StageStrip, beforeTracks } from "./RipStages";
import { RecordedSoFar } from "./Record";
import { BRACKETED, Brackets, Button, Callout, Cover, Icon, Label, ProgressBar, Section, Spinner, StatusChip, cx, duration, showAndFlash, useConfirmDelete, when, help } from "./ui";

const STEP_LABELS: Record<string, string> = {
  checksum: "Reading the recording",
  tracklist: "Reading the release info",
  release: "Finding the release",
  analyse: "Analysing the audio",
  match: "Checking tracks against previews",
  level: "Checking the recording",
  tracks: "Working out which tracks were recorded",
  clean: "Cleaning",
  archive: "Keeping the recording as FLAC",
};

/** The job, its progress events (replayed, then live) and, once there is one, its plan. */
function useJob(id: string) {
  const [job, setJob] = useState<Job | null>(null);
  const [events, setEvents] = useState<ProgressEvent[]>([]);
  const [plan, setPlan] = useState<Plan | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [tick, setTick] = useState(0);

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
      if (!closed) api.plan(id).then(setPlan).catch(() => setPlan(null));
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
  }, [id, tick]);

  // Reconnecting replays the events from the start: until then there are none, rather than the last run's
  // (which a make just queued would read as its own tracks made).
  const reconnect = useCallback(() => {
    setEvents([]);
    setTick((t) => t + 1);
  }, []);
  return { job, events, plan, error, reconnect, setJob, setPlan };
}

export function JobPage({ id }: { id: string }) {
  const { job, events, plan, error, reconnect, setJob, setPlan } = useJob(id);
  const [busy, setBusy] = useState<string | null>(null);
  const onPlan = useCallback((p: Plan) => {
    setPlan(p);
    api.job(id).then(setJob).catch(() => {});   // editing a finished rip puts it back to review
  }, [id, setPlan, setJob]);
  const editor = usePlanEdits(id, onPlan);
  const [actionError, setActionError] = useState<string | null>(null);
  const [editingRelease, setEditingRelease] = useState<string | null>(null);   // whose details are open in Review
  // Done, or a make that stopped: its files (or where it got to), or, after “Review again”, the review.
  const [view, setView] = useState<"files" | "review">("files");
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
  // And the other way: what this page sees change (a recording saved, ID'ing done), the sidebar shows at once.
  // A make starting or ending shows its files (or where it got to) first; going back to what the files were
  // made with (review to done) stays in the review.
  const was = useRef<Job["status"] | undefined>(undefined);
  useEffect(() => {
    if (job) refreshActivity();
    const running = (s?: Job["status"]) => !!s && ACTIVE.includes(s);
    if (job && (running(job.status) || running(was.current))) setView("files");
    was.current = job?.status;
  }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  // Opened while the files are made, or after a make stopped: the tracks, for the rows (the plan comes by itself
  // once the stream ends).
  const making = job?.stage === "render" && (ACTIVE.includes(job.status) || STOPPED.includes(job.status));
  useEffect(() => {
    if (making && !plan) api.plan(id).then(setPlan).catch(() => {});
  }, [making]); // eslint-disable-line react-hooks/exhaustive-deps

  async function act(name: string, fn: () => Promise<unknown>, after?: () => void) {
    setBusy(name);
    setActionError(null);
    try {
      const result = await fn();
      if (result && typeof result === "object" && "id" in result) setJob(result as Job);
      after ? after() : reconnect();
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
  const rendering = job.stage === "render" && (active || stopped || job.status === "done");   // L7's: the files
  const madeStop = stopped && job.stage === "render";
  const reviewing = plan && (job.status === "review" || ((job.status === "done" || madeStop) && view === "review"));
  const release = plan?.releases[0];
  const several = plan && plan.releases.length > 1 ? plan : undefined;
  /** Open release `n`'s details under its heading in the tracks (or, `open` false, only go to it), scrolled
   * to and outlined for a moment: from a thing to check about the release. */
  const showRelease = (n: number, open = true) => {
    if (open && plan) setEditingRelease(plan.releases[n].id);
    setTimeout(() => showAndFlash(document.getElementById(`release-${n}`)), 0);
  };
  const make = () => act("render", () => api.render(id));
  const retry = () => act("retry", () => api.retry(id));
  const revert = () => act("revert", async () => {
    const p = await api.revert(id);
    editor.forget();
    onPlan(p);
  }, () => {});
  const reveal = () => act("reveal", () => api.reveal(id), () => {});
  const remove = () => confirmDelete.ask(ripName(job), () => act("delete", () => api.remove(id), () => { refreshActivity(); go("/rips"); }));
  const rows = plan && rendering ? rowsOf(job, plan, events) : null;
  const files = plan?.files_word ?? job.files_word;
  const again = job.status === "interrupted" ? "Carry on" : job.status === "cancelled" && madeStop ? <>Make {files} <span aria-hidden>→</span></> : "Try again";

  return (
    <>
      {confirmDelete.element}
      {/* The review is the window itself: its recording, its tracks and its inspector, with no header. */}
      {!reviewing && <Header job={job} plan={plan} rendering={rendering} several={several} release={release}
        saving={activity?.take?.job === id && (activity.take.phase === "stopping" || activity.take.phase === "saving")} />}
      {!rendering && !reviewing && job.status !== "recording" && <StageStrip job={job} />}

      {actionError && <div className={reviewing ? "mb-4" : "mt-6"}><Callout tone="red" title={actionError} /></div>}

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
            ? <FilesBox job={job} plan={plan} onReport={() => setReport(true)} />
            : <MakingBox job={job} plan={plan} events={events} title={job.status === "cancelled" ? "Where it got to" : "Making files"} />}
          {active && <p className="mt-4 text-xs text-mute">You can close this page; it keeps going, and you'll get a notification.</p>}
          {job.status !== "done" && <Log events={events} startOpen={job.status === "failed"} />}
        </>
      )}
      {job.status === "done" && <ReportModal jobId={id} open={report} onClose={() => setReport(false)} onReveal={reveal} />}

      {/* ID'ing that didn't finish says what happened, over the release info to try again with. */}
      {before && <BeforeTracks job={job} onChanged={reconnect} onJob={setJob} notice={stopped && (
        <div>
          <StoppedNote job={job} made={0} total={0} />
          <Log events={events} startOpen={job.status === "failed"} />
        </div>
      )} />}

      {/* Over the review of a rip whose files are made: where they are, or that they're out of date. */}
      {reviewing && plan.made && !madeStop && (
        <Made job={job} plan={plan} busy={busy} onRevert={revert} onReveal={reveal}
          onBack={job.status === "done" ? () => setView("files") : undefined} />
      )}
      {/* The review has its own bar: playing it, then Delete rip and what's next. */}
      {reviewing && <Review job={job} plan={plan} editor={editor} editingRelease={editingRelease}
        onEditRelease={setEditingRelease} onShowRelease={showRelease} bar={{
          deleting: busy === "delete", onDelete: remove,
          // A make that stopped: back to where it got to, and on with it (Done's way back is with its files, over the review).
          onBack: madeStop ? () => setView("files") : undefined,
          next: job.status === "review" ? { label: <>{`Make ${files}${plan.made ? " again" : ""}`} <span aria-hidden>→</span></>, busy: busy === "render", run: make }
            : madeStop ? { label: again, busy: busy === "retry", run: retry }
            : undefined,
        }} />}

      {/* Before the tracks are ID'd, once the recording's in, BeforeTracks has the bar; the review has its own. */}
      {job.status !== "recording" && !reviewing && !(before && job.status !== "new") && <ActionBar>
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
            {job.status === "cancelled" ? "Review" : "Back to review"}
          </Button>
        )}
        {stopped && !before && (
          <Button variant="primary" onClick={retry} busy={busy === "retry"}>{again}</Button>
        )}
        {job.status === "review" && (
          <Button variant="primary" onClick={make} busy={busy === "render"}>{`Make ${files}${plan?.made ? " again" : ""}`}</Button>
        )}
        {job.status === "done" && <>
          <Button variant="ghost" onClick={() => setView("review")}>Review again</Button>
          <Button onClick={() => setReport(true)}>View report</Button>
          <Button onClick={reveal} busy={busy === "reveal"}>
            <Icon name="folder" /> Show in Finder
          </Button>
        </>}
      </ActionBar>}
    </>
  );
}

/** The rip's cover, name and status, and a line under the name: once the files are being made, by whom, where
 * they go and what they are; before, the recording as far as there is one (counting up while it records). The
 * chip says Saving while the recording saves; a drawn record turns while it records. (The review has no header.) */
function Header({ job, plan, rendering, several, release, saving }: {
  job: Job; plan: Plan | null; rendering: boolean; several?: Plan; release?: PlanRelease; saving: boolean;
}) {
  const line = rendering && plan ? [plan.releases.length > 1 ? "Various" : release?.artist, folderName(plan.out_dir), plan.making]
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
          {...help(rendering && plan ? plan.out_dir : job.recording ?? undefined)}>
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
  if (job.status === "recording") return `Recording · ${job.recording}`;
  return [job.artist, job.length ? `${duration(job.length)} recorded` : job.recording].filter(Boolean).join(" // ");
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
 * starts by itself. Then the steps as a checklist, under a bar for how far it's got. */
function Progress({ job, events }: { job: Job; events: ProgressEvent[] }) {
  const list = useMemo(() => steps(job, events), [job, events]);
  const waitingFor = useWaitingFor();
  const take = !!useActivity()?.take;
  if (job.status === "queued") {
    return (
      <Section title="Waiting" className="mt-5">
        <p className="flex items-baseline gap-2.5 text-sm"><span aria-hidden className="text-faint">·</span>{waitingFor}</p>
        <p className="mt-2 text-xs text-mute">
          {job.stage === "render" ? "Making the files" : "“ID tracks”"} starts by itself
          {take ? " when the recording stops." : " once it's done."}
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

/** Over the review of a rip whose files are made: where they are (with Show in Finder), or that they're out of
 * date after a change ("Make … again" is in the action bar, or go back to what they were made with), with the
 * report; and, on a done rip, the way back to its files. */
function Made({ job, plan, busy, onRevert, onReveal, onBack }: {
  job: Job; plan: Plan; busy: string | null; onRevert: () => void; onReveal: () => void; onBack?: () => void;
}) {
  const n = plan.tracks.filter((t) => t.file).length;
  const fresh = job.status === "done";
  const word = plan.files_word;
  // "2 files", "1 file"; for several formats, the tracks ("2 tracks", in each format).
  const made = `${n} ${word === "files" ? "track" : "file"}${n === 1 ? "" : "s"}`;
  const folder = plan.out_dir.split("/").slice(-1)[0];
  return (
    <div className={cx("mb-4 flex min-w-0 flex-wrap items-center gap-x-3 gap-y-1 border bg-panel px-3 py-2 text-sm",
      fresh ? "border-dashed border-line-strong" : "border-accent")}>
      <span className={cx("grid size-5 shrink-0 place-items-center", fresh ? "bg-ink text-paper" : "bg-accent text-white")}>
        <Icon name={fresh ? "check" : "alert"} className="size-3.5" />
      </span>
      <span className={cx("min-w-0 truncate", !fresh && "text-accent-ink")} {...help(fresh ? plan.out_dir : `The files are out of date: settings, splits or tags have changed since they were made.`)}>
        {fresh
          ? <>{made} made in <span className="font-medium">{folder}</span></>
          : <>Files out of date: settings changed since they were made</>}
      </span>
      {!fresh && plan.revertible && (
        <button type="button" className={cx(BRACKETED, "shrink-0")} onClick={onRevert} disabled={busy === "revert"}
          {...help(`Go back to the settings, splits and tags the files were made with, so they're up to date again. The changes since are dropped.`)}>
          <Brackets>Undo changes since</Brackets>
        </button>
      )}
      <button type="button" className={cx(BRACKETED, "shrink-0")} onClick={onReveal} {...help(`Open ${plan.out_dir}`)}>
        <Brackets>Show in Finder</Brackets>
      </button>
      <ReportButton jobId={job.id} onReveal={onReveal} />
      {onBack && (
        <button type="button" className={cx(BRACKETED, "ml-auto shrink-0")} onClick={onBack}>
          <Brackets><Icon name="back" className="size-3.5" /> Back to the files</Brackets>
        </button>
      )}
    </div>
  );
}
