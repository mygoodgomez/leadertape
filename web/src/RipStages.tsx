// A rip before its tracks are ID'd: waiting for its recording (Record), recording, then the recording, its release
// info and “ID tracks”. And the strip across the top of every rip saying how far it's got.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { STOPPED, api, problem, type Job, type Peaks, type RecordingInfo } from "./api";
import { refreshActivity } from "./activity";
import { ActionBar } from "./frame";
import { go } from "./nav";
import { player, usePlayer } from "./player";
import { RecordPanel, RecordingStage } from "./Record";
import { useTheme } from "./theme";
import { ReleaseInfoField, sendable, useRipTracklist } from "./Tracklist";
import { Button, Callout, Icon, Section, Spinner, cx, duration } from "./ui";
import { drawWave, setup, useWidth } from "./Waveform";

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

/** The recording is in (or ID'ing didn't finish): the recording, what's wrong with it if anything, the release
 * info, and in the action bar “ID tracks”, Start again (a recording made here) and Delete rip. */
function WhatWasIt({ job, tracklist, field, notice, onChanged }: {
  job: Job; tracklist: ReturnType<typeof useRipTracklist>; field: ReactNode; notice?: ReactNode; onChanged: () => void;
}) {
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const stopped = STOPPED.includes(job.status);
  const ready = tracklist.loaded && tracklist.text.trim() !== "" && sendable(tracklist.text, tracklist.check);
  const why = !tracklist.loaded ? null : !tracklist.text.trim() ? "Paste a link to the release, or its tracklist, first."
    : tracklist.check && !tracklist.check.readable ? "Nothing starts until the release info reads cleanly." : null;
  const hint = job.take_problem && job.recorded_here ? "The recording goes to the Trash; the rip stays, to record again." : why;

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
      <div className="mt-6 space-y-5 [&>section]:mt-0">
        <RecordingBox job={job} />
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

const STRETCH = 30;          // (s) the recording is played a stretch at a time, one after another
const WAVE_H = 64;

/** "96 kHz, 24-bit", "44.1 kHz" */
function format(info: RecordingInfo) {
  const khz = info.sample_rate / 1000;
  return `${Number.isInteger(khz) ? khz : khz.toFixed(1)} kHz${info.bits ? `, ${info.bits}-bit` : ""}`;
}

/** The "Recording" box of a rip whose tracks aren't ID'd yet: the whole recording's waveform (S4's peaks) with a
 * play button, how long it is and its format in the title bar. Click in the waveform to play from there; it
 * plays on to the end, a stretch at a time, with an orange line where it's got to. */
export function RecordingBox({ job }: { job: Job }) {
  const { scheme } = useTheme();     // light or dark: the canvas draws in the page's colours
  const [info, setInfo] = useState<RecordingInfo | null>(null);
  const [peaks, setPeaks] = useState<Peaks | null>(null);
  const [failed, setFailed] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box);
  const canvas = useRef<HTMLCanvasElement>(null);
  const line = useRef<HTMLDivElement>(null);
  const state = usePlayer();
  const mine = useRef(false);
  const length = info?.duration ?? job.length ?? 0;
  const on = mine.current && (state.playing || state.loading);

  useEffect(() => {
    let live = true;
    setFailed(false);
    api.recording(job.id).then((i) => live && setInfo(i)).catch(() => {});
    api.peaks(job.id).then((p) => live && setPeaks(p)).catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [job.id, job.recording]);

  // Leaving the page stops what it played.
  useEffect(() => () => {
    if (mine.current) player.stop();
  }, []);

  useEffect(() => {
    if (!canvas.current || !width) return;
    const ctx = setup(canvas.current, width, WAVE_H);
    if (peaks && length) drawWave(ctx, peaks, null, 0, length, width, 4, WAVE_H - 8);
  }, [peaks, width, length, scheme]);

  const playFrom = (t: number) => {
    const a = Math.max(0, Math.min(t, length));
    const b = Math.min(length, a + STRETCH);
    if (b - a < 0.05) return;
    mine.current = true;
    player.play(api.audioUrl(job.id, a, b), a, b, a);
  };
  const toggle = () => {
    if (on) return player.pause();
    const last = mine.current && state.end ? player.lastPosition : 0;
    playFrom(last < length - 0.25 ? last : 0);
  };

  // A stretch played to its end: the next one, until the recording's end.
  const was = useRef(false);
  useEffect(() => {
    const going = state.playing || state.loading;
    if (mine.current && was.current && !going && !state.error && state.end < length - 0.05
        && player.lastPosition >= state.end - 0.25) playFrom(state.end);
    was.current = going;
  }, [state]); // eslint-disable-line react-hooks/exhaustive-deps

  // Where it's got to, every frame.
  useEffect(() => {
    let raf = 0;
    const draw = () => {
      const at = mine.current ? player.position() : null;
      if (line.current) {
        line.current.style.display = at === null || !length ? "none" : "block";
        if (at !== null && length) line.current.style.left = `calc(${(Math.min(at, length) / length) * 100}% - 1px)`;
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [length]);

  const seek = (e: React.MouseEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    if (length && r.width) playFrom(((e.clientX - r.left) / r.width) * length);
  };
  const aside = [length ? duration(length) : null, info && format(info)].filter(Boolean).join(" // ");

  return (
    <Section title="Recording" aside={aside || undefined} bodyClassName="flex">
      <button type="button" onClick={toggle} disabled={!length} aria-label={on ? "Pause" : "Play"}
        title={state.error && mine.current ? state.error : on ? "Pause" : "Play the recording"}
        className={cx("grid w-11 shrink-0 place-items-center border-r border-ink transition-colors disabled:opacity-50",
          on ? "bg-ink text-paper" : "hover:bg-ink hover:text-paper")}>
        <Icon name={on ? "pause" : "play"} className="size-3" />
      </button>
      <div ref={box} onClick={seek} data-testid="recording-wave" className="relative min-w-0 flex-1 cursor-pointer"
        style={{ height: WAVE_H }} title="Play from here">
        <canvas ref={canvas} className="block" />
        <div ref={line} aria-hidden className="pointer-events-none absolute inset-y-0 hidden w-0.5 bg-accent" />
        {!peaks && (
          <span className="absolute inset-0 grid place-items-center text-xs text-mute">
            {failed ? "No waveform: the recording can't be read." : <span>Drawing the waveform<Spinner /></span>}
          </span>
        )}
      </div>
    </Section>
  );
}
