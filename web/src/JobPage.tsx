// One rip: progress while it runs, then the found tracks to review, which stay editable once the files are
// made (making them again when something's changed).

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ACTIVE, STOPPED, api, problem, setOnline, type Job, type Plan, type PlanRelease, type ProgressEvent } from "./api";
import { ReportButton } from "./Report";
import { Review, usePlanEdits } from "./Review";
import { refreshActivity, ripName, useActivity } from "./activity";
import { go } from "./nav";
import { BeforeTracks, StageStrip, beforeTracks } from "./RipStages";
import { BRACKETED, Brackets, Button, Callout, Cover, Icon, Label, Section, Spinner, StatusChip, cx, duration, showAndFlash } from "./ui";

const STEP_LABELS: Record<string, string> = {
  checksum: "Reading the recording",
  tracklist: "Reading the tracklist",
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
    // Each connection replays the job's events from the start, so a reconnect starts the list again.
    es.onopen = () => {
      setEvents([]);
      setOnline(true);
    };
    es.addEventListener("progress", (e) => setEvents((xs) => [...xs, JSON.parse((e as MessageEvent).data)]));
    es.addEventListener("job", (e) => setJob(JSON.parse((e as MessageEvent).data)));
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

  return { job, events, plan, error, reconnect: () => setTick((t) => t + 1), setJob, setPlan };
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

  // The stream ends once the rip stops running. What changes it then (a take starting or ending, Find tracks
  // started on another page, the queue reaching it) shows in the activity, asked every few seconds: follow it.
  const activity = useActivity();
  const fresh = activity?.asked === id ? activity.open?.status : undefined;
  useEffect(() => {
    if (fresh && job && fresh !== job.status && !streaming(job)) reconnect();
  }, [fresh]); // eslint-disable-line react-hooks/exhaustive-deps
  // And the other way: what this page sees change (a take saved, Find tracks done), the menu bar shows at once.
  useEffect(() => { if (job) refreshActivity(); }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  // Opened while the files are made: the tracks, for the checklist (the plan comes by itself once it's done).
  const making = job?.stage === "render" && ACTIVE.includes(job.status);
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
  const filesStarted = job.status === "done" || job.status === "rendering" || (job.status === "queued" && job.stage === "render");
  const release = plan?.releases[0];
  const reviewing = plan && (job.status === "review" || job.status === "done");
  const several = reviewing && plan.releases.length > 1 ? plan : undefined;
  /** Open release `n`'s details under its heading in the tracks (or, `open` false, only go to it), scrolled
   * to and outlined for a moment: from the header's cover, or a thing to check about the release. */
  const showRelease = (n: number, open = true) => {
    if (open && plan) setEditingRelease(plan.releases[n].id);
    setTimeout(() => showAndFlash(document.getElementById(`release-${n}`)), 0);
  };
  const make = () => act("render", () => api.render(id));
  const revert = () => act("revert", async () => {
    const p = await api.revert(id);
    editor.forget();
    onPlan(p);
  }, () => {});
  const reveal = () => act("reveal", () => api.reveal(id), () => {});

  return (
    <>
      {/* The box and the cover are one height (every line beside it truncates), so the cover fills it. */}
      <div className="flex h-[6.5rem] items-stretch border border-ink bg-panel">
        {several ? <Covers plan={several} onShow={showRelease} className="-my-px -ml-px size-[6.5rem]" />
          : reviewing && release
            ? <EditCover label={`Edit the cover of ${releaseName(release)}`} onClick={() => showRelease(0)}
                className="-my-px -ml-px size-[6.5rem] shrink-0">
                <Cover url={release.art_url} className="size-full" />
              </EditCover>
            : <Cover url={release?.art_url ?? job.art_url} className="-my-px -ml-px size-[6.5rem]" />}
        <div className="flex min-w-0 flex-1 flex-col">
          <div className="flex min-w-0 flex-1 items-center gap-4 px-4">
            <div className="min-w-0 flex-1">
              <Label className="truncate"><span title={job.id}>Rip <span className="text-faint">//</span> {started(job.created)}</span></Label>
              <h1 className="mt-1 truncate text-lg font-bold tracking-tight sm:text-xl">{ripName(job)}</h1>
            </div>
            <StatusChip job={job} />
          </div>
          <div className="flex h-8 min-w-0 shrink-0 items-center gap-3 border-t border-dashed border-line-strong px-4">
            <p className="min-w-0 flex-1 truncate text-xs text-mute">{reviewing ? recordingLine(job, plan) : takeLine(job)}</p>
          </div>
        </div>
      </div>
      <StageStrip job={job} />

      {actionError && <div className="mt-6"><Callout tone="red" title={actionError} /></div>}

      {active && (job.stage === "render" && plan ? <Making id={id} job={job} plan={plan} events={events} />
        : <Progress job={job} events={events} />)}

      {stopped && (
        <div className="mt-8">
          <Callout tone={job.status === "failed" ? "red" : "zinc"}
            title={job.status === "failed" ? `It didn't finish: ${job.error}`
              : job.status === "interrupted" ? "vinylrip stopped while this was running." : "Stopped."}>
            <p>{job.stage === "render"
              ? `Your tracks and changes are kept, and so are the ${job.files_word} made before it stopped. Try again makes them all again${plan?.settings.clean ? ", but tracks already cleaned aren't cleaned again, so it's quicker" : ""}.`
              : "Nothing was written. Try again uses whatever was already worked out, so it's quicker."}</p>
          </Callout>
          <Log events={events} startOpen={job.status === "failed"} />
        </div>
      )}

      {before && <BeforeTracks job={job} onChanged={reconnect} />}

      {reviewing && <Review job={job} plan={plan} editor={editor} editingRelease={editingRelease}
        onEditRelease={setEditingRelease} onShowRelease={showRelease} />}

      {job.status !== "recording" && <ActionBar>
        {active && (
          <Button onClick={() => act("cancel", () => api.cancel(id))} busy={busy === "cancel"}>
            <span aria-hidden className="size-2.5 bg-current" /> Stop
          </Button>
        )}
        {!active && (
          <Button variant="danger" className="mr-auto -ml-3" busy={busy === "delete"}
            title={`Delete this rip from the list (moves it to the Trash). The recording and any ${job.files_word} stay where they are.`}
            onClick={() => act("delete", () => api.remove(id), () => { refreshActivity(); go("/rips"); })}>
            Delete
          </Button>
        )}
        {reviewing && plan.made && <Made job={job} plan={plan} busy={busy} onRevert={revert} onReveal={reveal} />}
        {stopped && !before && (
          <Button variant="primary" onClick={() => act("retry", () => api.retry(id))} busy={busy === "retry"}>Try again</Button>
        )}
        {job.status === "review" && (
          <Button variant="primary" onClick={make} busy={busy === "render"}>{`Make ${plan?.files_word ?? job.files_word}${plan?.made ? " again" : ""}`}</Button>
        )}
        {job.status === "done" && (
          <Button onClick={reveal} busy={busy === "reveal"}>
            <Icon name="folder" /> Show in Finder
          </Button>
        )}
        {filesStarted && <Button variant="primary" onClick={() => go("/")}>New rip <span aria-hidden>→</span></Button>}
      </ActionBar>}
    </>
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

/** Before the tracks are found: the take, as far as there is one. */
function takeLine(job: Job) {
  if (job.status === "new") return "Waiting for its take";
  if (job.status === "recording") return `Recording · ${job.recording}`;
  return [job.length && duration(job.length), job.recording].filter(Boolean).join(" · ");
}

/** Up to four releases' covers, two by two, with hairlines between; two go corner to corner, and past four
 * the last square says how many more. Each opens its release's details (`onShow`); the last square goes to
 * the fourth release. */
function Covers({ plan, onShow, className }: { plan: Plan; onShow: (n: number, open?: boolean) => void; className?: string }) {
  const rels = plan.releases;
  const cells = rels.length === 2 ? [rels[0], null, null, rels[1]]
    : rels.length > 4 ? [...rels.slice(0, 3), "more" as const]
    : [...rels, ...Array(4 - rels.length).fill(null)];
  return (
    <div className={cx("grid shrink-0 grid-cols-2 grid-rows-2 gap-px border border-ink bg-ink", className)}>
      {cells.map((c, i) => (
        <div key={i} className="min-h-0 min-w-0 overflow-hidden bg-panel">
          {c === "more"
            ? <button type="button" onClick={() => onShow(3, false)} aria-label={`${rels.length - 3} more releases`}
                className="tabular grid size-full cursor-pointer place-items-center text-xs text-mute hover:text-ink focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-accent">
                +{rels.length - 3}
              </button>
            : c && (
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

function ActionBar({ children }: { children: React.ReactNode }) {
  return (
    <div className="fixed inset-x-0 bottom-0 z-10 border-t border-ink bg-panel/90 backdrop-blur">
      <div className="flex flex-wrap items-center justify-end gap-x-3 gap-y-2 px-4 py-2.5 sm:px-8">{children}</div>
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
    label: key === "encode" ? `Making ${job.files_word}` : STEP_LABELS[key] ?? key,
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

function useWaitingFor(): string {
  const activity = useActivity();
  return activity?.take ? "Waiting for the take that's recording: nothing else runs while a record plays."
    : "Waiting for the rip before it to finish…";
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

/** Making the files, a track at a time: the tracks as a checklist, each ticked off once it's made (and then it
 * can be played), the one being made with what's being done to it and how far that's got, and the FLAC of the
 * recording last, when it's kept. */
function Making({ id, job, plan, events }: { id: string; job: Job; plan: Plan; events: ProgressEvent[] }) {
  const waitingFor = useWaitingFor();
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<number | null>(null);
  const flac = job.status === "rendering" && job.step === "archive";
  const on = job.status === "rendering" && !flac ? job.track : null;       // the track being cleaned or made
  const made = (i: number) => flac || (on !== null && i + 1 < on);
  const one = job.files_word === "files" ? "the files" : `the ${job.files_word.replace(/s$/, "")}`;
  const toggle = (i: number) => {
    const a = audio.current!;
    if (playing === i) {
      a.pause();
      setPlaying(null);
      return;
    }
    a.src = api.madeUrl(id, i);
    a.play().catch(() => setPlaying(null));
    setPlaying(i);
  };
  const archive = job.settings.output.archive;
  const n = plan.tracks.length;
  return (
    <Section title={job.status === "queued" ? "Waiting" : `Making ${job.files_word}`}>
      {job.status === "queued" && <p className="mb-4 text-sm text-mute">{waitingFor}</p>}
      <ol>
        {plan.tracks.map((t, i) => {
          const state = made(i) ? "done" : on === i + 1 ? "current" : "pending";
          return (
            <Check key={i} n={i + 1} state={state} last={!archive && i === n - 1} label={t.title}
              aside={<>
                <span className="tabular text-xs text-mute">{t.length_text}</span>
                {state === "done" ? (
                  <button type="button" aria-label={`${playing === i ? "Pause" : "Play"} “${t.title}”`} onClick={() => toggle(i)}
                    className={cx("grid size-6 shrink-0 place-items-center border border-ink",
                      playing === i ? "bg-ink text-paper" : "hover:bg-ink hover:text-paper")}>
                    <Icon name={playing === i ? "pause" : "play"} className="size-3" />
                  </button>
                ) : <span aria-hidden className="size-6 shrink-0" />}
              </>}>
              {state === "current" && <PartBar label={job.step === "clean" ? "Cleaning" : `Making ${one}`} fraction={job.fraction} />}
            </Check>
          );
        })}
        {archive && (
          <Check n={n + 1} state={flac ? "current" : "pending"} last label="Keeping the recording as FLAC">
            {flac && <PartBar label="With a cue sheet" fraction={job.fraction} />}
          </Check>
        )}
      </ol>
      <audio ref={audio} onEnded={() => setPlaying(null)} />
      <StillGoing events={events} />
    </Section>
  );
}

/** What's being done to the track being made, and a thin bar for how far the track has got: cleaning and making
 * it together, so it fills once and is full when the track's done (once it's known). */
function PartBar({ label, fraction }: { label: string; fraction: number | null }) {
  const percent = Math.round((fraction ?? 0) * 100);
  return (
    <div className="flex items-center gap-3 pl-8 text-xs text-mute">
      <span className="shrink-0">{label}</span>
      <span role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}
        className="h-1 max-w-48 flex-1 bg-ink/10">
        <span className="block h-full bg-accent transition-[width] duration-300 ease-linear" style={{ width: `${percent}%` }} />
      </span>
    </div>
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
  // "2 MP3s", "1 AIFF"; for several formats, the tracks ("2 tracks", in each format).
  const made = word === "files" ? `${n} track${n === 1 ? "" : "s"}` : `${n} ${n === 1 ? word.replace(/s$/, "") : word}`;
  const folder = plan.out_dir.split("/").slice(-1)[0];
  return (
    <div className="order-first flex w-full min-w-0 flex-wrap items-center gap-x-3 gap-y-1 text-sm xl:order-none xl:w-auto xl:flex-1 xl:flex-nowrap xl:justify-end">
      <span className="flex min-w-0 items-center gap-3">
        <span className={cx("grid size-5 shrink-0 place-items-center", fresh ? "bg-ink text-paper" : "bg-accent text-white")}>
          <Icon name={fresh ? "check" : "alert"} className="size-3.5" />
        </span>
        <span className={cx("min-w-0 truncate", !fresh && "text-accent-ink")} title={fresh ? plan.out_dir : `The ${word} are out of date: settings, splits or tags have changed since they were made.`}>
          {fresh
            ? <>{made} made in <span className="font-medium">{folder}</span></>
            : <>{word[0].toUpperCase() + word.slice(1)} out of date: settings changed since they were made</>}
        </span>
      </span>
      {!fresh && plan.revertible && (
        <button type="button" className={cx(BRACKETED, "shrink-0")} onClick={onRevert} disabled={busy === "revert"}
          title={`Go back to the settings, splits and tags the ${word} were made with, so they're up to date again. The changes since are dropped.`}>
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
