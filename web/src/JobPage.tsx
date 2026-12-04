// One rip: progress while it runs, the found tracks to review, then the MP3s.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ACTIVE, api, problem, setOnline, type Job, type Plan, type ProgressEvent } from "./api";
import { Notes, Review } from "./Review";
import { go } from "./nav";
import { Button, Callout, Cover, Icon, Section, Spinner, StatusChip, cx, num, signed } from "./ui";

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
  const [changing, setChanging] = useState(false);
  const onPlan = useCallback((p: Plan) => {
    setPlan(p);
    api.job(id).then(setJob).catch(() => {});   // editing a finished rip puts it back to review
  }, [id, setPlan, setJob]);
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

  return (
    <>
      <Back />
      <header className="mt-6 flex items-start gap-4">
        <Cover url={release?.art_url ?? job.art_url} className="size-16" />
        <div className="min-w-0 flex-1">
          <h1 className="text-xl font-semibold tracking-tight">{job.title ?? "New rip"}</h1>
          <p className="mt-1 truncate text-sm text-zinc-500">{subtitle(job, release)}</p>
        </div>
        <StatusChip status={job.status} />
      </header>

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

      {plan && (job.status === "review" || (job.status === "done" && changing)) && <Review job={job} plan={plan} onPlan={onPlan} />}
      {plan && job.status === "done" && !changing && <Results job={job} plan={plan} />}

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
          <Button variant="primary" onClick={() => act("render", () => api.render(id))} busy={busy === "render"}>Make MP3s</Button>
        )}
        {job.status === "done" && (
          <>
            {changing
              ? <Button onClick={() => setChanging(false)}>Back to the MP3s</Button>
              : <Button onClick={() => setChanging(true)}>Change something</Button>}
            <Button variant="primary" onClick={() => act("reveal", () => api.reveal(id), () => {})} busy={busy === "reveal"}>
              <Icon name="folder" /> Show in Finder
            </Button>
          </>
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
    : ["checksum", ...(job.screenshot ? ["tracklist"] : []), "release", "analyse", "match", ...(job.settings.claude ? ["review"] : [])];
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
    label: STEP_LABELS[key] ?? key,
    state: i < at ? "done" : i === at ? "current" : "pending",
    detail: detail[key],
    url: urls[key],
  }));
}

/** A step's latest log line, said simply. */
function plainDetail(step: string, text: string, count: number): string {
  if (step === "tracklist") return `${count} track${count === 1 ? "" : "s"} on the screenshot`;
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

// --- review ---------------------------------------------------------------------------------------

function ToCheck({ plan }: { plan: Plan }) {
  const items = [...plan.uncertain, ...plan.warnings];
  if (!items.length) {
    return (
      <p className="mt-10 flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-400">
        <Icon name="check" className="size-4 text-emerald-600" />
        Every track was found, every split had a clear gap, and nothing looks cut off.
      </p>
    );
  }
  return (
    <div className="mt-10">
      <Callout title={`${items.length} thing${items.length === 1 ? "" : "s"} to check`}>
        <ul className="list-disc space-y-1 pl-4">
          {items.map((w, i) => <li key={i}>{w}</li>)}
        </ul>
      </Callout>
    </div>
  );
}

// --- results --------------------------------------------------------------------------------------

function Results({ job, plan }: { job: Job; plan: Plan }) {
  const made = plan.tracks.filter((t) => t.file);
  const [playing, setPlaying] = useState<string | null>(null);
  const [progress, setProgress] = useState(0);
  const audio = useRef<HTMLAudioElement>(null);

  function toggle(file: string) {
    const a = audio.current!;
    if (playing === file) {
      a.pause();
      setPlaying(null);
      return;
    }
    a.src = api.fileUrl(job.id, file);
    a.play();
    setPlaying(file);
  }

  return (
    <>
      <p className="mt-10 text-sm text-zinc-600 dark:text-zinc-400">
        {made.length} MP3{made.length === 1 ? "" : "s"} in <span className="font-medium text-zinc-900 dark:text-zinc-100">{plan.out_dir.split("/").slice(-1)[0]}</span>
      </p>
      <audio ref={audio} onTimeUpdate={(e) => setProgress(e.currentTarget.currentTime / (e.currentTarget.duration || 1))}
        onEnded={() => setPlaying(null)} />
      <ul className="mt-3 divide-y divide-zinc-100 dark:divide-zinc-800/70">
        {made.map((t) => (
          <li key={t.index} className="flex items-center gap-3 py-3">
            <button type="button" onClick={() => toggle(t.file!)} aria-label={playing === t.file ? "Pause" : "Play"}
              className="grid size-8 shrink-0 place-items-center rounded-full ring-1 ring-zinc-200 hover:bg-zinc-50 dark:ring-zinc-800 dark:hover:bg-zinc-900">
              <Icon name={playing === t.file ? "pause" : "play"} className="size-3.5" />
            </button>
            <div className="min-w-0 flex-1">
              <div className="truncate text-sm font-medium">{t.title}</div>
              {playing === t.file ? (
                <div className="mt-1.5 h-0.5 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800">
                  <div className="h-full bg-accent" style={{ width: `${progress * 100}%` }} />
                </div>
              ) : (
                <div className="truncate text-xs text-zinc-500">{t.artist}</div>
              )}
            </div>
            <div className="tabular shrink-0 text-right text-xs text-zinc-500">
              <div>{t.length_text}</div>
              {t.lufs !== null && <div title="Loudness · highest true peak">{num(t.lufs)} LUFS · {num(t.true_peak ?? 0)} dBTP</div>}
            </div>
          </li>
        ))}
      </ul>
      <ToCheck plan={plan} />
      <CleanupResults plan={plan} />
      <Notes plan={plan} />
      <p className="mt-10 text-sm">
        <a href={api.fileUrl(job.id, "vinylrip report.md")} target="_blank" rel="noreferrer"
          className="text-zinc-500 underline decoration-zinc-300 underline-offset-4 hover:text-zinc-900 dark:hover:text-zinc-100">
          Full report
        </a>
      </p>
    </>
  );
}

function CleanupResults({ plan }: { plan: Plan }) {
  const cleaned = plan.tracks.filter((t) => t.clean_stats);
  if (!cleaned.length) return null;
  return (
    <Section title="Cleanup">
      <ul className="space-y-1.5 text-sm">
        {cleaned.map((t) => {
          const s = t.clean_stats!;
          return (
            <li key={t.index} className="flex justify-between gap-4">
              <span className="truncate">{t.title}</span>
              <span className="tabular shrink-0 text-zinc-500">
                {Math.round(s.repairs_per_min)} repairs a minute · {Math.round(s.on_hits_pct)}% on drum hits · highs {signed(s.hf_change_db)} dB
              </span>
            </li>
          );
        })}
      </ul>
    </Section>
  );
}
