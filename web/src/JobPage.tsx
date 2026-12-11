// One rip: progress while it runs, then the found tracks to review, which stay editable once the files are
// made (making them again when something's changed).

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ACTIVE, STOPPED, api, problem, setOnline, type Job, type Plan, type PlanRelease, type ProgressEvent } from "./api";
import { FilesBox, MakingBox, StoppedNote, folderName, rowsOf, useWaitingFor } from "./Files";
import { ReportButton, ReportModal } from "./Report";
import { Review, usePlanEdits } from "./Review";
import { refreshActivity, ripName, useActivity, watchRip } from "./activity";
import { ActionBar } from "./frame";
import { go } from "./nav";
import { BeforeTracks, StageStrip, beforeTracks } from "./RipStages";
import { BRACKETED, Brackets, Button, Callout, Cover, Icon, Label, Section, Spinner, StatusChip, cx, duration, showAndFlash } from "./ui";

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
   * to and outlined for a moment: from the header's cover, or a thing to check about the release. */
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
  const remove = () => act("delete", () => api.remove(id), () => { refreshActivity(); go("/rips"); });
  const rows = plan && rendering ? rowsOf(job, plan, events) : null;
  const files = plan?.files_word ?? job.files_word;
  const again = job.status === "interrupted" ? "Carry on" : job.status === "cancelled" && madeStop ? <>Make {files} <span aria-hidden>→</span></> : "Try again";

  return (
    <>
      <Header job={job} plan={plan} rendering={rendering && !reviewing} reviewing={!!reviewing} several={several}
        release={release} onShowRelease={showRelease} />
      {!(rendering && !reviewing) && <StageStrip job={job} />}

      {actionError && <div className="mt-6"><Callout tone="red" title={actionError} /></div>}

      {active && !(job.stage === "render" && plan) && <Progress job={job} events={events} />}

      {/* ID'ing that didn't finish: what happened, then the release info to try again with (BeforeTracks). */}
      {stopped && !madeStop && (
        <div className="mt-8">
          <StoppedNote job={job} made={0} total={0} />
          <Log events={events} startOpen={job.status === "failed"} />
        </div>
      )}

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

      {before && <BeforeTracks job={job} onChanged={reconnect} />}

      {reviewing && <Review job={job} plan={plan} editor={editor} editingRelease={editingRelease}
        onEditRelease={setEditingRelease} onShowRelease={showRelease} />}

      {job.status !== "recording" && <ActionBar>
        {job.status === "rendering" && <p className="mr-auto text-sm text-mute">Recording waits while the files are made.</p>}
        {active && (
          <Button variant={job.stage === "render" ? "danger" : "secondary"} onClick={() => act("cancel", () => api.cancel(id))} busy={busy === "cancel"}>
            {job.stage !== "render" && <span aria-hidden className="size-2.5 bg-current" />} Stop
          </Button>
        )}
        {!active && (
          <Button variant="danger" className="mr-auto -ml-3" busy={busy === "delete"}
            title={`The rip and its recording go to the Trash (Put Back in Finder brings them back); any files made stay where they are.`}
            onClick={remove}>
            Delete rip
          </Button>
        )}
        {/* Done, or a make that stopped, and back from the review to it. */}
        {(job.status === "done" || madeStop) && plan && view === "review" && (
          <Button variant="ghost" onClick={() => setView("files")}>
            <Icon name="back" className="size-3.5" /> {job.status === "done" ? "Back to the files" : "Back to where it got to"}
          </Button>
        )}
        {reviewing && plan.made && (job.status !== "done" || view === "review") && !madeStop && (
          <Made job={job} plan={plan} busy={busy} onRevert={revert} onReveal={reveal} />
        )}
        {madeStop && plan && view === "files" && (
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
        {job.status === "done" && view === "files" && <>
          <Button variant="ghost" onClick={() => setView("review")}>Review again</Button>
          <Button onClick={() => setReport(true)}>View report</Button>
        </>}
        {job.status === "done" && (
          <Button onClick={reveal} busy={busy === "reveal"}>
            <Icon name="folder" /> Show in Finder
          </Button>
        )}
        {job.status === "done" && <Button variant="primary" onClick={() => go("/")}>New rip <span aria-hidden>→</span></Button>}
      </ActionBar>}
    </>
  );
}

/** The rip's cover, name and status, and a line under the name: once the files are being made, by whom, where
 * they go and what they are; in the review, what's on the recording; before, the recording as far as there is
 * one. The cover opens the release's details in the review. */
function Header({ job, plan, rendering, reviewing, several, release, onShowRelease }: {
  job: Job; plan: Plan | null; rendering: boolean; reviewing: boolean; several?: Plan; release?: PlanRelease;
  onShowRelease: (n: number, open?: boolean) => void;
}) {
  const line = rendering && plan ? [plan.releases.length > 1 ? "Various" : release?.artist, folderName(plan.out_dir), plan.making]
    .filter(Boolean).join(" // ")
    : reviewing && plan ? recordingLine(job, plan) : takeLine(job);
  return (
    <div className="flex min-w-0 items-center gap-4">
      {several ? <Covers plan={several} onShow={reviewing ? onShowRelease : undefined} className="size-24" />
        : reviewing && release
          ? <EditCover label={`Edit the cover of ${releaseName(release)}`} onClick={() => onShowRelease(0)} className="size-24 shrink-0">
              <Cover url={release.art_url} className="size-full" />
            </EditCover>
          : <Cover url={release?.art_url ?? job.art_url} className="size-24" />}
      <div className="min-w-0 flex-1">
        <Label className="truncate"><span title={job.id}>Rip <span className="text-faint">//</span> {started(job.created)}</span></Label>
        <h1 className="mt-1 truncate text-2xl font-bold tracking-tight">{ripName(job)}</h1>
        <p className="mt-1 truncate text-sm text-mute" title={rendering && plan ? plan.out_dir : undefined}>{line}</p>
      </div>
      <StatusChip job={job} />
    </div>
  );
}

/** Whether the rip's events are streaming in: while it runs, or records. */
function streaming(job: Job) {
  return ACTIVE.includes(job.status) || job.status === "recording";
}

/** When the rip was started, in full: "Dec 4, 2026, 11:08 AM". */
function started(iso: string) {
  const d = new Date(iso);
  return `${d.toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" })}, ${d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
}

/** The header is about the recording: what's on it, how long, which file. Each release's own details are on
 * its heading in the tracks. */
function recordingLine(job: Job, plan: Plan) {
  const n = plan.tracks.length, r = plan.releases.length;
  return [`${r} release${r === 1 ? "" : "s"}`, `${n} track${n === 1 ? "" : "s"}`, duration(plan.duration), job.recording].join(" · ");
}

/** Before the tracks are ID'd: the recording, as far as there is one. */
function takeLine(job: Job) {
  if (job.status === "new") return "Waiting for its recording";
  if (job.status === "recording") return `Recording · ${job.recording}`;
  return [job.length && duration(job.length), job.recording].filter(Boolean).join(" · ");
}

/** Up to four releases' covers, two by two, with hairlines between; two go corner to corner, and past four
 * the last square says how many more. In the review, each opens its release's details (`onShow`); the last
 * square goes to the fourth release. */
function Covers({ plan, onShow, className }: { plan: Plan; onShow?: (n: number, open?: boolean) => void; className?: string }) {
  const rels = plan.releases;
  const cells = rels.length === 2 ? [rels[0], null, null, rels[1]]
    : rels.length > 4 ? [...rels.slice(0, 3), "more" as const]
    : [...rels, ...Array(4 - rels.length).fill(null)];
  return (
    <div className={cx("grid shrink-0 grid-cols-2 grid-rows-2 gap-px border border-ink bg-ink", className)}>
      {cells.map((c, i) => (
        <div key={i} className="min-h-0 min-w-0 overflow-hidden bg-panel">
          {c === "more" && !onShow
            ? <span className="tabular grid size-full place-items-center text-xs text-mute">+{rels.length - 3}</span>
            : c === "more" && onShow
            ? <button type="button" onClick={() => onShow(3, false)} aria-label={`${rels.length - 3} more releases`}
                className="tabular grid size-full cursor-pointer place-items-center text-xs text-mute hover:text-ink focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-accent">
                +{rels.length - 3}
              </button>
            : c && !onShow ? <Cover url={c.art_url} bare className="size-full" />
            : c && onShow && (
              <EditCover label={`Edit the cover of ${releaseName(c)}`} onClick={() => onShow(rels.indexOf(c))} className="size-full">
                <Cover url={c.art_url} bare className="size-full" />
              </EditCover>
            )}
        </div>
      ))}
    </div>
  );
}

/** A cover in the header, as a button that opens its release's details: "Edit" shows over it on hover. */
function EditCover({ label, onClick, className, children }: {
  label: string; onClick: () => void; className?: string; children: React.ReactNode;
}) {
  return (
    <button type="button" onClick={onClick} aria-label={label} title={label}
      className={cx("group relative block cursor-pointer focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-accent", className)}>
      {children}
      <span aria-hidden className="pointer-events-none absolute inset-x-0 bottom-0 bg-ink/80 py-0.5 text-center text-[0.6rem] tracking-[0.18em] text-paper uppercase opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
        Edit
      </span>
    </button>
  );
}

function releaseName(r: PlanRelease) {
  return [r.artist, r.album].filter(Boolean).join(" – ") || "this release";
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

function Progress({ job, events }: { job: Job; events: ProgressEvent[] }) {
  const list = useMemo(() => steps(job, events), [job, events]);
  const waitingFor = useWaitingFor();
  return (
    <Section title={job.status === "queued" ? "Waiting" : "Progress"}>
      {job.status === "queued" && <p className="mb-4 text-sm text-mute">{waitingFor}</p>}
      <ol>
        {list.map((s, i) => (
          <Check key={s.key} n={i + 1} state={s.state} last={i === list.length - 1} label={s.label}>
            {s.detail && s.state !== "pending" && (
              <div className="truncate pl-8 text-xs text-mute">
                {s.url ? (
                  <a href={s.url} target="_blank" rel="noreferrer noopener"
                    className="inline-flex items-center gap-1 underline decoration-dotted underline-offset-4 hover:text-ink">
                    {s.detail} <Icon name="external" className="size-3" />
                  </a>
                ) : s.detail}
              </div>
            )}
          </Check>
        ))}
      </ol>
      <StillGoing events={events} />
    </Section>
  );
}

/** One line of a checklist: ticked when done, a spinner while it's being done, dashed until then. */
function Check({ n, state, last, label, aside, children }: {
  n: number; state: StepState["state"]; last: boolean; label: string; aside?: React.ReactNode; children?: React.ReactNode;
}) {
  return (
    <li className="flex gap-3">
      <div className="flex flex-col items-center">
        <span className={cx("grid size-5 shrink-0 place-items-center text-xs",
          state === "done" && "bg-ink text-paper",
          state === "current" && "border border-accent text-accent-ink",
          state === "pending" && "border border-dashed border-line-strong")}>
          {state === "done" && <Icon name="check" className="size-3" />}
          {state === "current" && <Spinner />}
        </span>
        {!last && <span className="my-1 w-0 flex-1 border-l border-dotted border-line-strong" />}
      </div>
      <div className="min-w-0 flex-1 pb-5">
        <div className="flex items-center gap-3 text-sm leading-5">
          <span className="tabular text-xs text-faint">{String(n).padStart(2, "0")}</span>
          <span className={cx("min-w-0 flex-1 truncate",
            state === "pending" ? "text-faint" : state === "current" ? "font-medium text-accent-ink" : "font-medium")}>{label}</span>
          {aside}
        </div>
        {children}
      </div>
    </li>
  );
}

function StillGoing({ events }: { events: ProgressEvent[] }) {
  return (
    <>
      <p className="border-t border-dashed border-line-strong pt-3 text-xs text-mute">You can close this page; it keeps going, and you'll get a notification.</p>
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

/** In the bar at the bottom, beside the button it's about: where the files are (Show in Finder is the button),
 * or that they're out of date after a change (Make … again is the button, or going back to what they were
 * made with), with the report. Narrower than a desktop, it has a line of its own, over the buttons. */
function Made({ job, plan, busy, onRevert, onReveal }: {
  job: Job; plan: Plan; busy: string | null; onRevert: () => void; onReveal: () => void;
}) {
  const n = plan.tracks.filter((t) => t.file).length;
  const fresh = job.status === "done";
  const word = plan.files_word;
  // "2 files", "1 file"; for several formats, the tracks ("2 tracks", in each format).
  const made = `${n} ${word === "files" ? "track" : "file"}${n === 1 ? "" : "s"}`;
  const folder = plan.out_dir.split("/").slice(-1)[0];
  return (
    <div className="order-first flex w-full min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-sm xl:order-none xl:w-auto xl:flex-1 xl:flex-nowrap xl:justify-end">
      <span className="flex min-w-0 items-center gap-3">
        <span className={cx("grid size-5 shrink-0 place-items-center", fresh ? "bg-ink text-paper" : "bg-accent text-white")}>
          <Icon name={fresh ? "check" : "alert"} className="size-3.5" />
        </span>
        <span className={cx("min-w-0 truncate", !fresh && "text-accent-ink")} title={fresh ? plan.out_dir : `The files are out of date: settings, splits or tags have changed since they were made.`}>
          {fresh
            ? <>{made} made in <span className="font-medium">{folder}</span></>
            : <>Files out of date: settings changed since they were made</>}
        </span>
      </span>
      {!fresh && plan.revertible && (
        <button type="button" className={cx(BRACKETED, "shrink-0")} onClick={onRevert} disabled={busy === "revert"}
          title={`Go back to the settings, splits and tags the files were made with, so they're up to date again. The changes since are dropped.`}>
          <Brackets>Undo changes since</Brackets>
        </button>
      )}
      {!fresh && (
        <span className="hidden md:contents">
          <button type="button" className={cx(BRACKETED, "shrink-0")} onClick={onReveal} title={`Open ${plan.out_dir}`}>
            <Brackets>Show in Finder</Brackets>
          </button>
        </span>
      )}
      <ReportButton jobId={job.id} onReveal={onReveal} />
    </div>
  );
}
