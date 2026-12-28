// A rip while Leadertape works on it by itself: its tracks landing on the recording's waveform as they're ID'd, the steps
// and the log for when they're wanted, and what it waits for when it isn't its turn yet.

import { useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from "react";
import type { Job, ProgressEvent } from "./api";
import { useActivity } from "./activity";
import { clock } from "./format";
import { host } from "./host";
import { URL_RE, foundTracks, idingLine, keepsGoing, landed, queueWords, steps, type StepState } from "./progress";
import { RecordingBox } from "./RecordingBox";
import type { RecordingActions } from "./Recordings";
import { Button, Callout, cx, help, Icon, Spinner } from "./ui";

// --- waiting ----------------------------------------------------------------------------------------

/** A rip waiting its turn, what for (a recording, as nothing runs while a record plays, or the rips before it), and that
 * it starts by itself. Nothing is wrong, so it's a plain notice, which goes
 * once the rip starts. */
export function Waiting({ job }: { job: Job }) {
  const activity = useActivity();
  if (!activity) return null;                 // (asked for as the page opens: not known for a moment)
  if (activity.take) {
    const what = job.stage === "render" ? "Making the files" : "“ID tracks”";
    return (
      <Callout kind="plain" spinner title="Waiting for the recording to stop">
        {`Nothing else runs while a record plays. ${what} starts by itself when the recording stops.`}
      </Callout>
    );
  }
  const running = activity.running && activity.running.id !== job.id ? activity.running : null;
  const [title, words] = queueWords(running, activity.asked === job.id ? activity.ahead : 0);
  return <Callout kind="plain" spinner title={title}>{words}</Callout>;
}

/** That the page can be closed; and that a notification will say when it's done, if one will: not with that kind (or
 * all of them) switched off in Settings, nor when macOS doesn't let Leadertape send any. */
export function KeepsGoing({ kind }: { kind: "review" | "made" }) {
  const wanted = useActivity()?.notices[kind] ?? true;
  const [refused, setRefused] = useState(false);
  useEffect(() => {
    let live = true;
    host.notifications().then((a) => live && setRefused(a === "denied")).catch(() => {});
    return () => { live = false; };
  }, []);
  return <>{keepsGoing(wanted && !refused)}</>;
}

// --- ID'ing tracks ----------------------------------------------------------------------------------

const LANDING_MS = 1600;       // the line crosses the recording, and the tracks land as it passes them
const LANDING_STEPS = 24;      // in hard steps, as everything here moves

const still = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

/** How far along the recording (0–1) the line is that lands the tracks: played once, as they're found. They're
 * already down (1) when they had been found before the page opened, or when nothing should move. */
function useLanding(foundAt: number | null): number {
  const [step, setStep] = useState(LANDING_STEPS);
  const seen = useRef(foundAt);
  useLayoutEffect(() => {
    if (foundAt === null || seen.current === foundAt) return;
    seen.current = foundAt;
    if (still()) return;
    setStep(0);
    const t = window.setInterval(() => setStep((s) => Math.min(LANDING_STEPS, s + 1)), LANDING_MS / LANDING_STEPS);
    return () => {
      window.clearInterval(t);
      setStep(LANDING_STEPS);
    };
  }, [foundAt]);
  return step / LANDING_STEPS;
}

/** A rip's recording before its tracks are ID'd (with what changes its `recordings`), and while they are. Then its waveform is as tall as it can be read,
 * with a line crossing it while the tracks are looked for and a flag for each once they're found; and under it, what's
 * being done, in one line. The steps are folded away, every time. */
export function IDing({ job, events, recordings }: { job: Job; events: ProgressEvent[]; recordings?: RecordingActions }) {
  const found = useMemo(() => foundTracks(events), [events]);
  const along = useLanding(found?.at ?? null);
  const [open, setOpen] = useState(false);
  if (job.status !== "analysing") return <RecordingBox job={job} actions={recordings} />;
  const down = found ? landed(found.tracks, along, job.length ?? 0) : 0;
  return (
    <RecordingBox job={job} working={{
      title: "ID'ing tracks",
      line: found ? (along < 1 ? along : null) : "looking",
      tracks: found?.tracks.slice(0, down) ?? [],
      foot: <>
        <Spinner />
        <p className="flex min-w-0 flex-1 flex-wrap items-baseline gap-x-3 text-sm">
          <span role="status" className="font-bold">{idingLine(steps(job, events), found?.tracks.length ?? null, down)}</span>
          <span className="text-mute"><KeepsGoing kind="review" /></span>
        </p>
        <Button variant="quiet" className="-my-1 -mr-1.5" aria-expanded={open} onClick={() => setOpen(!open)}>{open ? "Hide the steps" : "Show the steps"}</Button>
      </>,
      under: open && <div className="px-5 pb-4"><StepList job={job} events={events} /></div>,
    }} />
  );
}

// --- the steps and the log ----------------------------------------------------------------------------

/** The engine's steps as a checklist, what each found at its right, over the log. */
export function StepList({ job, events }: { job: Job; events: ProgressEvent[] }) {
  return (
    <>
      <ol aria-label="Steps">
        {steps(job, events).map((s) => (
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
      <Log events={events} />
    </>
  );
}

/** One line of a checklist: ticked when done, a spinner while it's being done, nothing until then; what it found at the
 * right. */
function Check({ state, label, title, aside }: {
  state: StepState["state"]; label: string; title?: string; aside?: ReactNode;
}) {
  return (
    <li data-state={state} className="flex min-h-control items-center gap-3 border-t border-line py-1 text-sm">
      <span className="grid w-4 shrink-0 place-items-center">
        {state === "done" ? <Icon name="check" className="size-3.5" /> : state === "current" && <Spinner />}
      </span>
      <span className={cx("min-w-0 flex-1 truncate", state === "pending" && "text-mute")}>{label}</span>
      {aside && <span className="min-w-0 max-w-[50%] shrink truncate text-mute" {...help(title, true)}>{aside}</span>}
    </li>
  );
}

// What the log shows. Anything else is a marker for the page, or an event this Leadertape doesn't know: left out.
const LOGGED = ["step", "log", "warning", "error", "made"];

/** The lines of the log: each event's text, and a line for each track where they were found. */
function logged(events: ProgressEvent[]): { kind: string; text: string }[] {
  return events.flatMap((e) => e.kind === "found"
    ? (e.tracks ?? []).map((t) => ({ kind: "log", text: `${[t.position, t.title].filter(Boolean).join(" ")} ${clock(t.start, 1)} to ${clock(t.end, 1)}` }))
    : LOGGED.includes(e.kind) ? [{ kind: e.kind, text: e.text }] : []);
}

/** What was said along the way, folded. `failed`: it's what there is to look into what went wrong with; `startOpen`: and
 * there's nothing better to say of it, so it's open. Its end shows, as that's the latest; the page itself scrolls to it only
 * when it's opened by hand, so a notice above it stays in view. */
export function Log({ events, failed = false, startOpen = false }: { events: ProgressEvent[]; failed?: boolean; startOpen?: boolean }) {
  const [open, setOpen] = useState(startOpen);
  useEffect(() => { if (startOpen) setOpen(true); }, [startOpen]);
  const box = useRef<HTMLDivElement>(null);
  const pressed = useRef(false);
  useEffect(() => {
    if (!open) return;
    box.current?.scrollTo({ top: box.current.scrollHeight });
    if (pressed.current) box.current?.scrollIntoView({ block: "nearest" });
    pressed.current = false;
  }, [open, events.length]);
  const what = failed ? "the log" : "details";
  const lines = logged(events);
  if (!lines.length) return null;
  return (
    <div className="mt-2">
      <Button variant="quiet" className="-ml-1.5" aria-expanded={open} onClick={() => { pressed.current = !open; setOpen(!open); }}>
        {open ? `Hide ${what}` : `Show ${what}`}
      </Button>
      {open && (
        <div ref={box} className="mt-2 max-h-80 scroll-mb-20 overflow-auto border border-line bg-paper p-3 font-mono text-xs leading-5 whitespace-pre-wrap">
          {lines.map((e, i) => (
            <div key={i} className={cx(e.kind === "warning" && "font-medium", e.kind === "error" && "bg-hover font-bold")}>
              <span aria-hidden className="mr-2 text-mute select-none">{String(i + 1).padStart(3, "0")}</span>
              {linkify(e.kind === "warning" ? `! ${e.text}` : e.text)}
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

/** Text with its web addresses as links that open in a new tab. */
function linkify(text: string): ReactNode {
  const parts = text.split(new RegExp(`(${URL_RE.source})`, "g"));
  if (parts.length === 1) return text;
  return parts.map((p, i) => i % 2
    ? <a key={i} href={p} target="_blank" rel="noreferrer noopener" className="underline decoration-dotted underline-offset-4 hover:text-ink">{p}</a>
    : p);
}
