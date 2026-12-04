// One rip: progress while it runs, then the found tracks to review, which stay editable once the MP3s are
// made (making them again when something's changed).

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ACTIVE, api, problem, setOnline, type Job, type Plan, type ProgressEvent } from "./api";
import { ReleaseFields, Review, SourceLink, usePlanEdits } from "./Review";
import { go } from "./nav";
import { Button, Callout, Cover, Icon, Section, Spinner, StatusChip, cx } from "./ui";

const STEP_LABELS: Record<string, string> = {
  checksum: "Reading the recording",
  tracklist: "Reading the tracklist",
  release: "Finding the release",
  analyse: "Analysing the audio",
  match: "Matching previews",
  review: "Claude's review",
  clean: "Cleaning",
  encode: "Making MP3s",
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
  const [editingRelease, setEditingRelease] = useState(false);
  const onPlan = useCallback((p: Plan) => {
    setPlan(p);
    api.job(id).then(setJob).catch(() => {});   // editing a finished rip puts it back to review
  }, [id, setPlan, setJob]);
  const editor = usePlanEdits(id, onPlan);
  const [actionError, setActionError] = useState<string | null>(null);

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
    return (
      <>
        <Back />
        <p className="mt-10 text-sm text-zinc-500">{error === "No such rip." ? "This rip has been deleted." : error}</p>
      </>
    );
  }
  if (!job) {
    return (
      <>
        <Back />
        <div className="mt-16 flex justify-center text-zinc-400"><Spinner className="size-5" /></div>
      </>
    );
  }

  const active = ACTIVE.includes(job.status);
  const release = plan?.releases[0];
  const reviewing = plan && (job.status === "review" || job.status === "done");
  const single = reviewing && plan.releases.length === 1 ? release : undefined;
  const make = () => act("render", () => api.render(id));

  return (
    <>
      <Back />
      <header className="mt-6 flex items-start gap-4">
        <Cover url={release?.art_url ?? job.art_url} className="size-16" />
        <div className="min-w-0 flex-1">
          <h1 className="text-xl font-semibold tracking-tight">{job.title ?? "New rip"}</h1>
          <p className="mt-1 truncate text-sm text-zinc-500">{subtitle(job, release)}</p>
        </div>
        <div className="flex shrink-0 items-center gap-4">
          {single && (
            <div className="flex items-center gap-1">
              <SourceLink release={single} className="mr-2 hidden sm:inline-flex" />
              <Button variant="ghost" className="h-7 text-xs" aria-expanded={editingRelease}
                onClick={() => setEditingRelease(!editingRelease)}>{editingRelease ? "Close" : "Edit"}</Button>
            </div>
          )}
          <StatusChip status={job.status} />
        </div>
      </header>
      {single && editingRelease && plan && (
        <div className="mt-4"><ReleaseFields plan={plan} release={single} onSave={editor.saveTags} /></div>
      )}
      {reviewing && plan.made && (
        <Made job={job} plan={plan} busy={busy} onMake={make} onRevert={() => act("revert", async () => {
          const p = await api.revert(id);
          editor.forget();
          onPlan(p);
        }, () => {})} />
      )}

      {actionError && <div className="mt-6"><Callout tone="red" title={actionError} /></div>}

      {active && <Progress job={job} events={events} />}

      {(job.status === "failed" || job.status === "cancelled" || job.status === "interrupted") && (
        <div className="mt-10">
          <Callout tone={job.status === "failed" ? "red" : "zinc"}
            title={job.status === "failed" ? `It didn't finish: ${job.error}`
              : job.status === "interrupted" ? "vinylrip stopped while this was running." : "Stopped."}>
            <p>{job.stage === "render" ? "The tracks found before are kept." : "Nothing was written."} Retrying uses whatever was already worked out, so it's quicker.</p>
          </Callout>
          <Log events={events} startOpen={job.status === "failed"} />
        </div>
      )}

      {reviewing && <Review job={job} plan={plan} editor={editor} />}

      <ActionBar>
        {active && (
          <Button onClick={() => act("cancel", () => api.cancel(id))} busy={busy === "cancel"}>Stop</Button>
        )}
        {!active && (
          <Button variant="danger" className="mr-auto" busy={busy === "delete"}
            onClick={() => {
              if (confirm("Delete this rip from the list? The recording and any MP3s stay where they are.")) {
                act("delete", () => api.remove(id), () => go("/"));
              }
            }}>
            Delete
          </Button>
        )}
        {(job.status === "failed" || job.status === "cancelled" || job.status === "interrupted") && (
          <Button variant="primary" onClick={() => act("retry", () => api.retry(id))} busy={busy === "retry"}>Try again</Button>
        )}
        {job.status === "review" && (
          <Button variant="primary" onClick={make} busy={busy === "render"}>{plan?.made ? "Make MP3s again" : "Make MP3s"}</Button>
        )}
        {job.status === "done" && (
          <Button variant="primary" onClick={() => act("reveal", () => api.reveal(id), () => {})} busy={busy === "reveal"}>
            <Icon name="folder" /> Show in Finder
          </Button>
        )}
      </ActionBar>
    </>
  );
}

function subtitle(job: Job, release?: Plan["releases"][number]) {
  const bits: string[] = [];
  if (release) {
    if (release.label) bits.push(release.label);
    if (release.year) bits.push(release.year);
    if (release.genre) bits.push(release.genre);
  }
  bits.push(job.recording);
  return bits.join(" · ");
}

function Back() {
  return (
    <a href="#/" className="-ml-2 inline-flex items-center gap-1 rounded-md px-2 py-1 text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100">
      <Icon name="back" className="size-3.5" /> Rips
    </a>
  );
}

function ActionBar({ children }: { children: React.ReactNode }) {
  return (
    <div className="fixed inset-x-0 bottom-0 border-t border-zinc-200/80 bg-white/85 backdrop-blur dark:border-zinc-800 dark:bg-zinc-950/85">
      <div className="flex items-center justify-end gap-2 px-5 py-3 sm:px-8">{children}</div>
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
    : ["checksum", "tracklist", "release", "analyse", "match", ...(job.settings.claude ? ["review"] : [])];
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
      if (current === "tracklist" && /Claude is reading it/.test(e.text)) {
        detail[current] = "Not in vinylrip's format, so Claude is reading it";
        continue;
      }
      lines[current] = (lines[current] ?? 0) + 1;
      detail[current] = plainDetail(current, e.text.trim(), lines[current], job.screenshot ? "on the screenshot" : "in the tracklist");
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
    label: STEP_LABELS[key] ?? key,
    state: i < at ? "done" : i === at ? "current" : "pending",
    detail: detail[key],
    url: urls[key],
  }));
}

/** A step's latest log line, said simply. */
function plainDetail(step: string, text: string, count: number, where: string): string {
  if (step === "tracklist") return `${count} track${count === 1 ? "" : "s"} ${where}`;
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
  return (
    <Section title={job.status === "queued" ? "Waiting for the rip before it to finish…" : undefined}>
      <ol className="space-y-0">
        {list.map((s, i) => (
          <li key={s.key} className="flex gap-3">
            <div className="flex flex-col items-center">
              <span className={cx("grid size-6 place-items-center rounded-full",
                s.state === "done" && "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900",
                s.state === "current" && "bg-accent-soft text-accent dark:bg-accent/20 dark:text-blue-300",
                s.state === "pending" && "ring-1 ring-zinc-200 dark:ring-zinc-800")}>
                {s.state === "done" && <Icon name="check" className="size-3.5" />}
                {s.state === "current" && <Spinner className="size-3.5" />}
              </span>
              {i < list.length - 1 && <span className="my-1 w-px flex-1 bg-zinc-200 dark:bg-zinc-800" />}
            </div>
            <div className="min-w-0 pb-6">
              <div className={cx("text-sm leading-6", s.state === "pending" ? "text-zinc-400" : "font-medium")}>{s.label}</div>
              {s.detail && s.state !== "pending" && (
                <div className="truncate text-sm text-zinc-500">
                  {s.url ? (
                    <a href={s.url} target="_blank" rel="noreferrer noopener"
                      className="inline-flex items-center gap-1 underline decoration-zinc-300 underline-offset-2 hover:text-zinc-900 dark:decoration-zinc-600 dark:hover:text-zinc-100">
                      {s.detail} <Icon name="external" className="size-3.5" />
                    </a>
                  ) : s.detail}
                </div>
              )}
            </div>
          </li>
        ))}
      </ol>
      <p className="text-sm text-zinc-500">You can close this page; it keeps going, and you'll get a notification.</p>
      <Log events={events} />
    </Section>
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
    <div className="mt-6">
      <button type="button" onClick={() => setOpen(!open)} className="text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100">
        {open ? "Hide details" : "Show details"}
      </button>
      {open && (
        <div className="mt-2 max-h-80 overflow-auto rounded-lg bg-zinc-50 p-3 font-mono text-xs leading-5 whitespace-pre-wrap dark:bg-zinc-900">
          {lines.map((e, i) => (
            <div key={i} className={cx(e.kind === "warning" && "text-amber-700 dark:text-amber-300",
              e.kind === "error" && "text-red-600 dark:text-red-400")}>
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
    ? <a key={i} href={p} target="_blank" rel="noreferrer noopener" className="underline underline-offset-2 hover:text-zinc-900 dark:hover:text-zinc-100">{p}</a>
    : p);
}

// --- the MP3s -------------------------------------------------------------------------------------

/** Where the MP3s are, or that they're out of date after a change (and going back to what they were made
 * with), with the report. */
function Made({ job, plan, busy, onMake, onRevert }: {
  job: Job; plan: Plan; busy: string | null; onMake: () => void; onRevert: () => void;
}) {
  const n = plan.tracks.filter((t) => t.file).length;
  const fresh = job.status === "done";
  const link = "font-medium underline decoration-current/30 underline-offset-4 hover:decoration-current";
  return (
    <div className={cx("mt-5 flex flex-wrap items-center gap-x-4 gap-y-1 rounded-xl px-4 py-2.5 text-sm ring-1",
      fresh ? "bg-emerald-50 text-emerald-900 ring-emerald-200/70 dark:bg-emerald-950/40 dark:text-emerald-100 dark:ring-emerald-900/60"
        : "bg-amber-50 text-amber-900 ring-amber-200/70 dark:bg-amber-950/40 dark:text-amber-100 dark:ring-amber-900/60")}>
      <Icon name={fresh ? "check" : "alert"} className="size-4 shrink-0" />
      <span className="mr-auto">
        {fresh
          ? <>{n} MP3{n === 1 ? "" : "s"} made in <span className="font-medium">{plan.out_dir.split("/").slice(-1)[0]}</span></>
          : <>The MP3s are out of date: you've changed things since they were made.</>}
      </span>
      {!fresh && <button type="button" className={link} onClick={onMake} disabled={busy === "render"}>Make them again</button>}
      {!fresh && plan.revertible && (
        <button type="button" className={link} onClick={onRevert} disabled={busy === "revert"}
          title="Go back to the settings, splits and tags the MP3s were made with, so they're up to date again. The changes since are dropped.">
          Revert settings
        </button>
      )}
      <a href={api.reportUrl(job.id)} target="_blank" rel="noreferrer" className={link} title={plan.report}>View Report</a>
    </div>
  );
}
