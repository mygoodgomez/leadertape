// Making a rip's files, and the files once they're made: the "Making files" box (a row per track, made, being
// made or waiting), which stays as it was when a make stops (failed, stopped, or vinylrip quit), and Done's
// "Files" box, with what the report has to say.

import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from "react";
import { useActivity } from "./activity";
import { api, type Job, type Peaks, type Plan, type ProgressEvent } from "./api";
import { player, usePlayer } from "./player";
import { useTheme } from "./theme";
import { clock, drawWave, setup, useWidth } from "./Waveform";
import { BRACKETED, Brackets, Callout, Chip, Icon, LineBar, Note, ProgressBar, Section, Spinner, colours, cx, num, size, help } from "./ui";

/** What a rip waiting its turn waits for: a recording (nothing runs while one does), or the rip before it. */
export function useWaitingFor(): string {
  const activity = useActivity();
  return activity?.take ? "Waiting for the recording to stop: nothing else runs while a record plays."
    : "Waiting for the rip before it to finish…";
}

/** The events of the latest run: everything after the last "stage" marker (written when it's queued, and
 * again when it starts). */
export function lastRun(events: ProgressEvent[]): ProgressEvent[] {
  const at = events.map((e) => e.kind).lastIndexOf("stage");
  return at >= 0 ? events.slice(at + 1) : events;
}

/** One track of a make: its "made" event once it's made (with its loudness and clicks, when the make said). */
type Row = { state: "made" | "current" | "waiting"; made?: ProgressEvent };

/** Which tracks are made, which is being made, and which wait; and whether the FLAC of the recording is. A make
 * says when each track is made (a "made" event); a rip made before that only says which track it was on. */
export function rowsOf(job: Job, plan: Plan, events: ProgressEvent[]) {
  const made = new Map<number, ProgressEvent>();
  for (const e of lastRun(events)) if (e.kind === "made" && e.track) made.set(e.track, e);
  const n = plan.tracks.length;
  const flac = job.step === "archive";
  const done = job.status === "done";
  const running = job.status === "rendering";
  const on = running && !flac ? job.track : null;                // the track being cleaned or made (1 = first)
  const reached = flac ? n : job.track ? job.track - 1 : 0;      // the tracks before the one it's on are made
  const rows: Row[] = plan.tracks.map((_, i) => ({
    state: done || made.has(i + 1) || i < reached ? "made" : on === i + 1 ? "current" : "waiting",
    made: made.get(i + 1),
  }));
  const archive: Row["state"] | null = !plan.settings.output.archive ? null
    : done ? "made" : running && flac ? "current" : "waiting";
  return { rows, archive, count: rows.filter((r) => r.state === "made").length, on };
}

/** "About 2 minutes left", from how far the make is and how long it's taken so far; null until that's known. */
function timeLeft(job: Job, events: ProgressEvent[]): string | null {
  const stage = [...events].reverse().find((e) => e.kind === "stage");
  const overall = job.overall;
  if (!stage || overall === null || overall < 0.03) return null;
  const took = Date.now() / 1000 - stage.at;
  if (took < 3) return null;
  const left = (took * (1 - overall)) / overall;
  if (left < 45) return "Less than a minute left";
  if (left < 90) return "About a minute left";
  return `About ${Math.round(left / 60)} minutes left`;
}

/** What's being done to the track being cleaned, in a few words: "clicks, rumble, hiss". */
function cleaning(plan: Plan): string {
  const c = plan.settings.clean;
  if (!c) return "";
  return [c.declick && "clicks", c.decrackle && "crackle", c.derumble && "rumble", c.mono_bass && "mono bass",
    c.dehiss && "hiss"].filter(Boolean).join(", ");
}

/** "6:26 // −9.6 LUFS // 71 clicks repaired": a made track, as far as the make said. */
function madeLine(length: string, e?: ProgressEvent) {
  return [length, e?.lufs != null && `${num(e.lufs)} LUFS`,
    e?.clicks != null && `${e.clicks} click${e.clicks === 1 ? "" : "s"} repaired`].filter(Boolean).join(" // ");
}

/** Plays a made file, one at a time (`key` says which), and one sound on the page at a time: a file stops the
 * page's player (the recording, in the review), and that stops the file. `open`: the file last played, which
 * plays on from where it was paused (another starts from its beginning). */
function useFilePlayer() {
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const shared = usePlayer();
  useEffect(() => {
    if (shared.playing) {
      audio.current?.pause();
      setPlaying(null);
    }
  }, [shared.playing]);
  const toggle = (key: string, url: string) => {
    const a = audio.current!;
    if (playing === key) {
      a.pause();
      setPlaying(null);
      return;
    }
    player.pause();
    if (open !== key || !a.src) a.src = url;
    setOpen(key);
    player.meter(a);      // (its play button shows its levels)
    a.play().catch(() => setPlaying(null));
    setPlaying(key);
  };
  /** Move the open file to `t` seconds in, playing or not. */
  const seek = (t: number) => {
    const a = audio.current;
    if (a && a.src) a.currentTime = Math.max(0, Math.min(t, Number.isFinite(a.duration) ? a.duration : t));
  };
  /** Close the open file: it no longer is one (made again under another name). */
  const close = () => {
    audio.current?.pause();
    audio.current?.removeAttribute("src");
    setPlaying(null);
    setOpen(null);
  };
  const element = <audio ref={audio} data-file onEnded={() => setPlaying(null)} />;
  return { playing, open, toggle, seek, close, audio, element };
}

/** `audio`: the element the file plays on. While it sounds, the button is a meter of it (see useMeter); under the
 * pointer it's the pause it always was, so it's plain what a click does. */
function PlayButton({ playing, title, onClick, audio }: {
  playing: boolean; title: string; onClick: () => void; audio?: RefObject<HTMLAudioElement | null>;
}) {
  const bars = useMeter(playing ? audio : undefined);
  return (
    <button type="button" aria-label={`${playing ? "Pause" : "Play"} “${title}”`} onClick={onClick}
      className={cx("group grid size-7 shrink-0 place-items-center border border-ink transition-colors",
        playing ? "bg-ink text-paper" : "bg-panel hover:bg-ink hover:text-paper")}>
      {bars ? (
        <>
          <span aria-hidden data-meter className="flex h-3.5 items-end gap-0.5 [grid-area:1/1] group-hover:invisible">
            {bars.map((ref, i) => <span key={i} ref={ref} data-level={0} className="w-[3px] bg-current" style={{ height: 2 }} />)}
          </span>
          <span className="invisible [grid-area:1/1] group-hover:visible"><Icon name="pause" className="size-3" /></span>
        </>
      ) : <Icon name={playing ? "pause" : "play"} className="size-3" />}
    </button>
  );
}

// The meter: low, mid and high, each in hard steps, as a 1-bit meter would show them. Each band is its energy
// (summed over its bins), shown against its own average of the last second or so: bass carries far more energy
// than the top end, so on one scale for all three the bass bar would fill and the high one hardly move; and
// against its loudest, a band that's held (a bass line, a chord) would sit full. So a band at its average is
// halfway up, a beat lifts it, and a gap drops it; silence is an empty bar whatever its average.
const METER_BANDS = [[40, 250], [250, 2000], [2000, 12000]] as const;    // Hz
const METER_TICK = 90;          // ms: about 11 times a second
const METER_STEPS = 4;          // above none: five heights in all
const METER_DB_A_STEP = 2;      // dB above or below a band's average for each step up or down
const METER_AVERAGE = 0.1;      // how far a band's average moves to its level each tick: most of the way in a second
const METER_QUIET = -80;        // dB: a band's energy where its bar is empty, however it compares with its average;
                                // from there, a step more for each 6 dB louder at most, so a quiet band (a record's
                                // surface noise between tracks) is shown low, not halfway as its average would have it

const stillQuery = () => window.matchMedia("(prefers-reduced-motion: reduce)");

/** The three bars of `audio`'s meter while it sounds and they can be seen: refs for them, which the meter moves
 * itself, about 11 times a second (not re-rendered each time). Null when there are no bars to show: it isn't
 * playing yet (or any more), the page is hidden, or motion is reduced (the pause is shown, as it was before
 * there was a meter). Nothing runs while it's null. */
function useMeter(audio: RefObject<HTMLAudioElement | null> | undefined) {
  const a = audio?.current ?? null;
  const [sounding, setSounding] = useState(false);
  const [still, setStill] = useState(() => stillQuery().matches);
  const [shown, setShown] = useState(() => document.visibilityState === "visible");
  const r0 = useRef<HTMLSpanElement>(null), r1 = useRef<HTMLSpanElement>(null), r2 = useRef<HTMLSpanElement>(null);

  // Sounding: playing, and not waiting for more of the file (loading shows the pause, as it did).
  useEffect(() => {
    if (!a) return setSounding(false);
    const check = () => setSounding(!a.paused && !a.ended && a.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA);
    const events = ["playing", "pause", "waiting", "ended", "emptied", "seeking", "seeked"];
    check();
    events.forEach((e) => a.addEventListener(e, check));
    return () => events.forEach((e) => a.removeEventListener(e, check));
  }, [a]);

  useEffect(() => {
    const q = stillQuery();
    const onStill = () => setStill(q.matches);
    const onShown = () => setShown(document.visibilityState === "visible");
    q.addEventListener("change", onStill);
    document.addEventListener("visibilitychange", onShown);
    return () => {
      q.removeEventListener("change", onStill);
      document.removeEventListener("visibilitychange", onShown);
    };
  }, []);

  const an = player.meterOf(a);
  const on = !!an && sounding && shown && !still;

  useEffect(() => {
    if (!on || !an) return;
    const bins = new Float32Array(an.frequencyBinCount);
    const perBin = an.context.sampleRate / an.fftSize;
    const average: number[] = METER_BANDS.map(() => NaN);
    const tick = () => {
      an.getFloatFrequencyData(bins);
      METER_BANDS.forEach(([lo, hi], b) => {
        let power = 0;
        for (let k = Math.ceil(lo / perBin); k <= Math.min(hi / perBin, bins.length - 1); k++) power += 10 ** (bins[k] / 10);
        const db = power > 0 ? 10 * Math.log10(power) : -Infinity;
        const most = Math.min(Math.floor((db - METER_QUIET) / 6), METER_STEPS);
        let level = 0;
        if (most > 0) {
          average[b] = Number.isNaN(average[b]) ? db : average[b] + (db - average[b]) * METER_AVERAGE;
          level = Math.min(Math.max(Math.round(METER_STEPS / 2 + (db - average[b]) / METER_DB_A_STEP), 1), most);
        }
        const bar = [r0, r1, r2][b].current;
        if (bar && bar.dataset.level !== String(level)) {
          bar.dataset.level = String(level);
          bar.style.height = `${2 + 3 * level}px`;      // 2 to 14 px, in the button's 26
        }
      });
    };
    tick();
    const timer = setInterval(tick, METER_TICK);
    return () => clearInterval(timer);
  }, [on, an]);

  return on ? [r0, r1, r2] : null;
}

const LINE = "flex min-h-10 items-center gap-3 py-1.5";
const ROW = cx(LINE, "border-b border-dashed border-line-strong text-sm");

/** The make, a track at a time: while the files are made, and as it was left when it stopped. `title`: the
 * box's ("Making files", or "Where it got to" once stopped). Made tracks can be played while the rest are made. */
export function MakingBox({ job, plan, events, title }: {
  job: Job; plan: Plan; events: ProgressEvent[]; title: string;
}) {
  const player = useFilePlayer();
  const { rows, archive, count, on } = rowsOf(job, plan, events);
  const n = plan.tracks.length;
  const running = job.status === "rendering";
  const queued = job.status === "queued";
  const stopped = !running && !queued;
  const flac = running && job.step === "archive";
  const aside = queued ? "waiting" : running ? (flac ? `${n} of ${n}` : `${on ?? 1} of ${n}`)
    : job.status === "failed" ? `stopped at ${count} of ${n}`
    : job.status === "cancelled" ? `${count} of ${n} made` : `${count} of ${n}`;
  const left = running ? timeLeft(job, events) : null;
  const waitingFor = useWaitingFor();
  const firstWaiting = rows.findIndex((r) => r.state === "waiting");
  return (
    <Section title={title} aside={aside} className="mt-5">
      {job.status !== "cancelled" && (
        <ProgressBar label="Files made" stopped={stopped}
          fraction={stopped || queued ? (job.overall ?? count / n) : (job.overall ?? 0)} />
      )}
      {(running || queued) && (
        <div className="mt-2 flex justify-between gap-3 text-[0.68rem] tracking-[0.18em] text-mute uppercase">
          <span>{queued ? waitingFor : flac ? "Keeping the recording as FLAC" : `Track ${on ?? 1} of ${n}`}</span>
          {left && <span>{left}</span>}
        </div>
      )}
      <ol className={cx("border-t border-dashed border-line-strong", job.status !== "cancelled" && "mt-3")}>
        {plan.tracks.map((t, i) => {
          const r = rows[i];
          const detail = r.state === "made" ? madeLine(t.length_text, r.made)
            : r.state === "current" ? (job.step === "clean" ? cleaning(plan) : `making the ${plan.files_word === "files" ? "files" : "file"}`)
            : job.status === "cancelled" ? "not made" : job.status === "failed" && i === firstWaiting ? "stopped here" : "";
          return (
            <li key={i} className={ROW}>
              <RowMark state={r.state} />
              <span className="tabular w-8 shrink-0 text-mute">{t.position || String(i + 1).padStart(2, "0")}</span>
              <span className={cx("w-[38%] min-w-0 shrink-0 truncate", r.state === "current" && "font-medium text-accent-ink")}>{t.title}</span>
              <span className="flex min-w-0 flex-1 items-center gap-3 text-mute">
                <span className="truncate">{detail}</span>
                {r.state === "current" && <TrackBar job={job} />}
              </span>
              {r.state === "made" && (job.status === "rendering" || job.status === "queued") && (
                <PlayButton playing={player.playing === String(i)} title={t.title}
                  onClick={() => player.toggle(String(i), api.madeUrl(job.id, i))} audio={player.audio} />
              )}
              <RowChip state={r.state} step={job.step} />
            </li>
          );
        })}
        {archive && (
          <li className={ROW}>
            <RowMark state={archive} />
            <span className="w-8 shrink-0" />
            <span className="w-[38%] min-w-0 shrink-0 truncate">The recording as FLAC</span>
            <span className="flex min-w-0 flex-1 items-center gap-3 truncate text-mute">
              <span className="truncate">with a cue sheet</span>
              {archive === "current" && <TrackBar job={job} />}
            </span>
            <RowChip state={archive} step="archive" />
          </li>
        )}
      </ol>
      {player.element}
    </Section>
  );
}

function RowMark({ state }: { state: Row["state"] }) {
  return (
    <span aria-hidden className="grid w-4 shrink-0 place-items-center">
      {state === "made" ? <Icon name="check" className="size-3.5" />
        : state === "current" ? <Spinner className="text-accent-ink" /> : <span className="text-faint">·</span>}
    </span>
  );
}

function RowChip({ state, step }: { state: Row["state"]; step: string | null }) {
  if (state === "made") return <Chip look="done">Made</Chip>;
  if (state === "current") return <Chip look="working">{step === "clean" ? "Cleaning" : step === "archive" ? "Keeping" : "Making"}</Chip>;
  return <Chip look="waiting">Waiting</Chip>;
}

/** How far the track being made has got: cleaning and making it together, so it fills once. */
function TrackBar({ job }: { job: Job }) {
  const label = job.step === "clean" ? "Cleaning" : job.step === "archive" ? "Keeping the recording as FLAC" : "Making the file";
  return <LineBar fraction={job.fraction} label={label} className="w-24 shrink-0" />;
}

/** What happened to a make (or an ID'ing) that didn't finish, above where it got to: a callout when it failed, a
 * dashed note when it was stopped or vinylrip was quit. */
export function StoppedNote({ job, made, total }: { job: Job; made: number; total: number }) {
  const render = job.stage === "render";
  if (job.status === "failed") {
    return (
      <Callout tone="red" title={`${render ? "Making the files" : "ID'ing tracks"} failed: ${job.error ?? "something went wrong"}`}>
        <p>{render && made
          ? `${made} of ${total} were finished. “Try again” uses whatever was already worked out, so it's quicker.`
          : "Nothing was written. “Try again” uses whatever was already worked out, so it's quicker."}</p>
      </Callout>
    );
  }
  const [lead, rest] = job.status === "interrupted"
    ? render
      ? ["vinylrip was quit while the files were being made.", `${made} of ${total} were finished. “Carry on” picks up where things left off.`]
      : ["vinylrip was quit while the tracks were being ID'd.", "“Carry on” starts that again."]
    : render
      ? ["You stopped the file creation.", `The recording, its release info, and your review are kept${made ? " along with the already generated files" : ""}.`]
      : ["You stopped the ID'ing.", "The recording and its release info are kept."];
  return <Note><span className="font-bold">{lead}</span> {rest}</Note>;
}

// --- done ------------------------------------------------------------------------------------------

/** "Music › Vinyl Rips 2026-12-08": where the files are, from the folder they're in. */
export function folderName(dir: string): string {
  return dir.split("/").filter(Boolean).slice(-2).join(" › ");
}

const EXTENSIONS: Record<string, string> = { mp3: ".mp3", aiff: ".aiff", wav: ".wav", flac: ".flac", alac: ".m4a" };

/** Done: a row per file (play, its number, its name, how long and how loud), the folder they're in and what
 * was kept beside them; then what the report has to say, if anything. Playing a file opens its row on the
 * file's waveform, to see where it's got to and move about in it; Space plays and pauses the open one. */
export function FilesBox({ job, plan, onReport }: { job: Job; plan: Plan; onReport: () => void }) {
  const player = useFilePlayer();
  const formats = plan.settings.output.formats;
  const n = plan.tracks.length;
  const bytes = plan.tracks.reduce((sum, t) => sum + t.size, 0);
  const count = formats.length === 1 ? `${n} file${n === 1 ? "" : "s"}` : `${n} tracks × ${formats.length} formats`;
  const open = plan.tracks.find((t) => t.file && t.file === player.open);
  const play = (file: string) => player.toggle(file, api.fileUrl(job.id, file));
  // Made again under other names: the file that was open isn't one any more.
  useEffect(() => {
    if (player.open && !open) player.close();
  });
  // Space plays and pauses the open file, unless typing, on a button (whose own Space it is), or in the report.
  useEffect(() => {
    if (!open?.file) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== " " || e.metaKey || e.ctrlKey || e.altKey) return;
      if ((e.target as HTMLElement).closest("input, textarea, select, button, a, [contenteditable], dialog")) return;
      e.preventDefault();
      if (!e.repeat) play(open.file!);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });
  const aside = [count, bytes ? size(bytes) : null].filter(Boolean).join(" // ");
  return (
    <>
      <Section title="Files" aside={<span className="tabular">{aside}</span>} className="mt-5">
        <ol className="border-t border-dashed border-line-strong">
          {plan.tracks.map((t, i) => {
            const stem = t.file ? t.file.replace(/\.[^.]+$/, "") : `${t.artist} - ${t.title}`;
            const names = formats.length === 1 && t.file ? t.file : `${stem} ${formats.map((f) => EXTENSIONS[f] ?? f).join(" ")}`;
            const opened = t === open;
            return (
              <li key={i} className={cx("border-b border-dashed border-line-strong text-sm", opened && "pb-3")}>
                <div className={cx(LINE, opened && "font-bold")}>
                  {t.file ? <PlayButton playing={player.playing === t.file} title={t.title} onClick={() => play(t.file!)} audio={player.audio} />
                    : <span aria-hidden className="size-7 shrink-0" />}
                  <span className="tabular w-8 shrink-0 font-normal text-mute">{t.position || String(i + 1).padStart(2, "0")}</span>
                  <span className="min-w-0 flex-1 truncate" {...help(names)}>{names}</span>
                  <span className={cx("tabular w-16 shrink-0 text-right", !opened && "text-ink-2")}>{t.length_text}</span>
                  <span className={cx("tabular w-28 shrink-0 text-right", !opened && "text-ink-2")}>
                    {!t.file ? <span className="text-accent-ink">not found</span> : t.lufs !== null ? `${num(t.lufs)} LUFS` : ""}
                  </span>
                </div>
                {opened && (
                  <FileWave key={t.file} jobId={job.id} file={t.file!} title={t.title} length={t.length}
                    audio={player.audio} onSeek={player.seek} />
                )}
              </li>
            );
          })}
        </ol>
        <p className="mt-3 flex min-w-0 items-center gap-2 text-sm" {...help(plan.out_dir)}>
          <Icon name="folder" className="size-4 shrink-0" />
          <span className="shrink-0">{folderName(plan.out_dir)}</span>
          <span className="min-w-0 truncate text-mute">
            {"// "}{plan.settings.output.archive ? "the recording kept beside them as FLAC, with a cue sheet, and the report" : "the report beside them"}
          </span>
        </p>
        {player.element}
      </Section>
      <ReportNote job={job} onReport={onReport} />
    </>
  );
}

const WAVE_H = 56;

/** The open file's waveform (from S3's peaks, drawn as the review draws the recording's), the part played
 * tinted and an accent line where it's got to (gone once it's played out), with "2:21 / 6:09" beside it. Click or drag in it to move; the
 * arrow keys move 5 seconds. */
function FileWave({ jobId, file, title, length, audio, onSeek }: {
  jobId: string; file: string; title: string; length: number;
  audio: React.RefObject<HTMLAudioElement | null>; onSeek: (t: number) => void;
}) {
  const { scheme } = useTheme();     // light or dark: the canvas draws in the page's colours
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box);
  const canvas = useRef<HTMLCanvasElement>(null);
  const playedCanvas = useRef<HTMLCanvasElement>(null);
  const played = useRef<HTMLDivElement>(null);
  const line = useRef<HTMLDivElement>(null);
  const [peaks, setPeaks] = useState<Peaks | null>(null);
  const [at, setAt] = useState(0);
  const [duration, setDuration] = useState(length);
  const dragging = useRef(false);

  useEffect(() => {
    let live = true;
    api.filePeaks(jobId, file).then((p) => live && setPeaks(p)).catch(() => {});
    return () => { live = false; };
  }, [jobId, file]);

  // The waveform, the whole file across the box: in grey, easier on the eye than the ink a loud master fills the
  // box with; and again darker, shown as far as it's played.
  useEffect(() => {
    if (!canvas.current || !playedCanvas.current || !width) return;
    const c = colours();
    for (const [el, tone] of [[canvas.current, c.mute], [playedCanvas.current, c.ink2]] as const) {
      const ctx = setup(el, width, WAVE_H);
      if (peaks) drawWave(ctx, peaks, null, 0, duration, width, 2, WAVE_H - 4, tone);
    }
  }, [peaks, width, duration, scheme]);

  // Where it's got to, every frame: the tint and the line moved directly; the time shown once a second.
  useEffect(() => {
    let raf = 0, second = -1;
    const draw = () => {
      const a = audio.current;
      if (a) {
        const d = Number.isFinite(a.duration) && a.duration > 0 ? a.duration : null;
        if (d && Math.abs(d - duration) > 0.01) setDuration(d);
        const total = d ?? duration;
        const f = total > 0 ? Math.min(1, a.currentTime / total) : 0;
        if (played.current) played.current.style.width = `${f * 100}%`;
        if (line.current) {
          line.current.style.left = `calc(${f * 100}% - 1px)`;
          line.current.hidden = a.ended;      // played out: no line left at its end
        }
        if (Math.floor(a.currentTime) !== second) {
          second = Math.floor(a.currentTime);
          setAt(a.currentTime);
        }
      }
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [audio, duration]);

  const timeAt = (e: ReactPointerEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return Math.min(Math.max(0, (e.clientX - r.left) / r.width), 1) * duration;
  };
  const move = (t: number) => {
    onSeek(t);
    setAt(t);
  };

  return (
    <div className="flex items-center gap-3 pl-[5.25rem]">
      <div ref={box} role="slider" tabIndex={0} aria-label={`Position in “${title}”`}
        aria-valuemin={0} aria-valuemax={Math.round(duration)} aria-valuenow={Math.round(at)}
        aria-valuetext={`${clock(at)} of ${clock(duration)}`}
        className="relative min-w-0 flex-1 cursor-pointer touch-none border border-ink bg-panel select-none"
        style={{ height: WAVE_H + 2 }}
        onPointerDown={(e) => {
          dragging.current = true;
          e.currentTarget.setPointerCapture(e.pointerId);
          move(timeAt(e));
        }}
        onPointerMove={(e) => dragging.current && move(timeAt(e))}
        onPointerUp={() => { dragging.current = false; }}
        onPointerCancel={() => { dragging.current = false; }}
        onKeyDown={(e) => {
          const to = e.key === "ArrowLeft" ? at - 5 : e.key === "ArrowRight" ? at + 5
            : e.key === "Home" ? 0 : e.key === "End" ? duration : null;
          if (to === null) return;
          e.preventDefault();
          move(Math.min(Math.max(0, to), duration));
        }}>
        <canvas ref={canvas} className="absolute inset-0" />
        <div ref={played} aria-hidden className="absolute inset-y-0 left-0 overflow-hidden bg-accent-soft" style={{ width: 0 }}>
          <canvas ref={playedCanvas} className="absolute inset-y-0 left-0" />
        </div>
        <div ref={line} aria-hidden data-playhead className="absolute inset-y-0 w-0.5 bg-accent" style={{ left: -1 }} />
      </div>
      <span className="tabular w-24 shrink-0 text-right font-normal text-mute">
        <span className="font-bold text-ink">{clock(at)}</span> / {clock(duration)}
      </span>
    </div>
  );
}

/** "1 thing in the report: …", in a dashed note under the files, when the report has things to check. */
function ReportNote({ job, onReport }: { job: Job; onReport: () => void }) {
  const [things, setThings] = useState<string[] | null>(null);
  useEffect(() => {
    let live = true;
    api.report(job.id).then((r) => live && setThings([...r.to_check, ...r.splits_to_check])).catch(() => {});
    return () => { live = false; };
  }, [job.id, job.updated]);
  if (!things?.length) return null;
  const n = things.length;
  return (
    <Note className="mt-5 flex flex-wrap items-baseline gap-x-3 gap-y-1">
      <span className="min-w-0 flex-1">
        <span className="font-bold">{n} thing{n === 1 ? "" : "s"} in the report:</span> {things[0]}
        {n > 1 && <span className="text-mute"> And {n - 1} more.</span>}
      </span>
      <button type="button" className={cx(BRACKETED, "shrink-0")} onClick={onReport}><Brackets>View report</Brackets></button>
    </Note>
  );
}
