// Making a rip's files, and the files once they're made: the "Making files" box (a row per track, made, being
// made or waiting), which stays as it was when a make stops (failed, stopped, or Leadertape quit), and Done's
// "Files" box, with what the report has to say, under a check and "MP3s made", from which a flourish runs out
// across the dots.

import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from "react";
import { colours, setup, useWidth } from "./canvas";
import { unchecked, uncheckedText } from "./checks";
import { clock, duration, folderOf, num, size } from "./format";
import { useMenu } from "./Menu";
import { failedWords, doneBefore, lastRun, rowsOf, stoppedWords, timeLeft, type Row } from "./progress";
import { api, type Job, type Levels, type Peaks, type Plan, type ProgressEvent } from "./api";
import { MeterBars, useMeter, type Bands } from "./Meter";
import { flourish, pickFlourish } from "./Paper";
import { player, usePlayer } from "./player";
import { useTheme } from "./theme";
import { useReducedMotion } from "./Ticker";
import { filesText } from "./tracks";
import { host, useHostEvent } from "./host";
import {
  Button, Callout, Chip, cx, help, Icon, LineBar, Note, PathButton, PathLine, ProgressBar, Section, Spinner,
} from "./ui";
import { drawWave } from "./wave";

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
 * plays on from where it was paused (another starts from its beginning).
 *
 * The file plays on an <audio> element of its own, straight out, not through the page's audio graph: in WebKit
 * (Safari, and the Mac app's window) an element sent into the graph stands still for a quarter of a second a third
 * of a second after it starts, and a made file can be a whole track, too long to fetch and decode whole first as
 * the recording's stretches are (player.ts). So its play button's meter has no analyser to read: it shows the
 * file's levels, worked out by the server (`bands`), where the file has got to. */
function useFilePlayer() {
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [url, setUrl] = useState<string | null>(null);
  const bands = useFileBands(audio, url);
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
    setUrl(url);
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
    setUrl(null);
  };
  const element = <audio ref={audio} data-file onEnded={() => setPlaying(null)} />;
  return { playing, open, toggle, seek, close, audio, bands, element };
}

/** The levels of the file at `url` where `audio` has got to in it, for its play button's meter: none while
 * they're on their way, and silence while it's muted. */
function useFileBands(audio: RefObject<HTMLAudioElement | null>, url: string | null): Bands | null {
  const [levels, setLevels] = useState<{ url: string; levels: Levels } | null>(null);
  useEffect(() => {
    if (!url) return;
    let live = true;
    api.fileLevels(url).then((l) => live && setLevels({ url, levels: l })).catch(() => {});
    return () => { live = false; };
  }, [url]);
  const got = levels?.url === url ? levels.levels : null;
  return useMemo(() => got && (() => {
    const a = audio.current;
    const at = a ? Math.floor(a.currentTime * got.perSecond) * 3 : -1;
    if (!a || a.muted || a.volume === 0 || at < 0 || at + 3 > got.data.length) return [-Infinity, -Infinity, -Infinity];
    return [got.data[at], got.data[at + 1], got.data[at + 2]];
  }), [audio, got]);
}

/** `audio`: the element the file plays on, and `bands` its levels. While it sounds, the button is a meter of it
 * (Meter.tsx); under the pointer it's the pause it always was, so it's plain what a click does. `beside`: next to
 * a chip, and as tall as one. */
function PlayButton({ playing, title, onClick, audio, bands, beside = false }: {
  playing: boolean; title: string; onClick: () => void; audio?: RefObject<HTMLAudioElement | null>;
  bands?: Bands | null; beside?: boolean;
}) {
  const bars = useFileMeter(playing ? audio : undefined, bands ?? null);
  return (
    <button type="button" aria-label={`${playing ? "Pause" : "Play"} “${title}”`} onClick={onClick}
      className={cx("group grid shrink-0 place-items-center border border-ink transition-colors", beside ? "size-small" : "size-7",
        playing ? "bg-ink text-paper" : "bg-panel hover:bg-ink hover:text-paper")}>
      {bars ? <MeterBars bars={bars} /> : <Icon name={playing ? "pause" : "play"} className="size-3" />}
    </button>
  );
}

/** The meter's bars for a made file playing on `audio`, while it sounds (see useMeter). */
function useFileMeter(audio: RefObject<HTMLAudioElement | null> | undefined, bands: Bands | null) {
  const a = audio?.current ?? null;
  const [sounding, setSounding] = useState(false);

  // Sounding: playing, and not waiting for more of the file (loading shows the pause, as it did).
  useEffect(() => {
    if (!a) return setSounding(false);
    const check = () => setSounding(!a.paused && !a.ended && a.readyState >= HTMLMediaElement.HAVE_FUTURE_DATA);
    const events = ["playing", "pause", "waiting", "ended", "emptied", "seeking", "seeked"];
    check();
    events.forEach((e) => a.addEventListener(e, check));
    return () => events.forEach((e) => a.removeEventListener(e, check));
  }, [a]);

  return useMeter(a && bands, sounding);
}

/** The make, a track at a time, and then the whole rip as one file, when that's made too: while the files are made, and as it was left when it stopped. Made tracks can be played
 * while the rest are made. Stopped by the person, it's the files as they are, with no bar: nothing's under way, and
 * nothing went wrong. */
export function MakingBox({ job, plan, events }: { job: Job; plan: Plan; events: ProgressEvent[] }) {
  const player = useFilePlayer();
  const { rows, count, on } = rowsOf(job, plan, events);
  const n = rows.length, whole = rows.at(-1)?.whole ?? false, tracks = whole ? n - 1 : n;
  const running = job.status === "rendering";
  const at = on ?? Math.min(count + 1, n);
  const queued = job.status === "queued";
  const stopped = job.status === "cancelled";
  const aside = stopped ? undefined : queued ? "waiting" : job.status === "failed" ? `stopped at ${count} of ${n}` : `${count} of ${n}`;
  const started = lastRun(events).length < events.length ? events.filter((e) => e.kind === "stage").at(-1)!.at : null;
  const left = running && started ? timeLeft(job.overall, doneBefore(plan, events), Date.now() / 1000 - started) : null;
  return (
    <Section title={stopped ? "Files" : "Making files"} aside={aside} bodyClassName="">
      {!stopped && (
        <div className="border-b border-line px-5 pt-4 pb-3">
          <ProgressBar label="Files made" stopped={!running && !queued}
            fraction={running ? (job.overall ?? 0) : (job.overall ?? count / n)} />
          {running && (
            <div className="mt-2 flex justify-between gap-3 caps text-mute">
              <span>{at > tracks ? "The whole rip" : `Track ${at} of ${tracks}`}</span>
              {left && <span>{left}</span>}
            </div>
          )}
        </div>
      )}
      <ol className="px-5 py-1">
        {rows.map((r) => {
          const t = r.track;
          const detail = r.state === "made" ? madeLine(t.length_text, r.made)
            : r.state === "current" ? (job.step === "clean" ? cleaning(plan) : `making the ${plan.files_word === "files" ? "files" : "file"}`) : "";
          const not = (stopped || job.status === "failed") && r.state !== "made";
          return (
            <li key={t.index} className="flex min-h-[38px] items-center gap-3 border-b border-line py-1 text-sm last:border-b-0">
              <RowMark state={r.state} />
              <span className="tabular w-6 shrink-0 text-mute">{r.whole ? "" : t.position || t.called.padStart(2, "0")}</span>
              <span className={cx("min-w-0 flex-1 truncate font-medium", not && "text-mute")} {...help(t.title, true)}>{t.title}</span>
              <span className="flex min-w-0 shrink items-center justify-end gap-3 text-mute">
                <span className="truncate">{detail}</span>
                {r.state === "current" && <TrackBar job={job} />}
              </span>
              {r.state === "made" && !r.whole && (running || queued) && (
                <PlayButton beside playing={player.playing === String(t.index)} title={t.title}
                  onClick={() => player.toggle(String(t.index), api.madeUrl(job.id, t.index))} audio={player.audio} bands={player.bands} />
              )}
              <span className="flex w-[104px] shrink-0 justify-end">
                {not ? <span className="text-mute">not made</span> : <RowChip state={r.state} step={job.step} />}
              </span>
            </li>
          );
        })}
      </ol>
      {player.element}
    </Section>
  );
}

function RowMark({ state }: { state: Row["state"] }) {
  return (
    <span aria-hidden className="grid w-4 shrink-0 place-items-center">
      {state === "made" ? <Icon name="check" className="size-3.5" />
        : state === "current" && <Spinner />}
    </span>
  );
}

function RowChip({ state, step }: { state: Row["state"]; step: string | null }) {
  if (state === "made") return <Chip look="done">Made</Chip>;
  if (state === "current") return <Chip look="working">{step === "clean" ? "Cleaning" : "Making"}</Chip>;
  return <Chip look="waiting">Waiting</Chip>;
}

/** How far the track being made has got: cleaning and making it together, so it fills once. */
function TrackBar({ job }: { job: Job }) {
  const label = job.step === "clean" ? "Cleaning" : "Making the file";
  return <LineBar fraction={job.fraction} label={label} className="w-[130px] shrink-0" />;
}

/** What happened to a make (or an ID'ing) that didn't finish, above where it got to: a callout when it failed, a plain
 * notice of what's kept when the person stopped it, a quiet note when Leadertape was quit. `rows`: the make's;
 * `kept`: how many of them going on needn't make again. */
export function StoppedNote({ job, rows = [], kept = 0 }: { job: Job; rows?: Row[]; kept?: number }) {
  const render = job.stage === "render";
  const total = rows.length, done = rows.filter((r) => r.state === "made"), made = done.length;
  if (render && job.status === "cancelled") {
    const [title, words] = stoppedWords(done.map((r) => r.track.title), total);
    return <Callout kind="plain" title={title}>{words}</Callout>;
  }
  if (job.status === "failed") {
    const [title, words] = failedWords(job, made, kept, total);
    return <Callout kind="failed" title={title}><p>{words}</p></Callout>;
  }
  const [lead, rest] = job.status === "interrupted"
    ? render
      ? ["Leadertape was quit while the files were being made.", `${made} of ${total} were finished. “Carry on” picks up where things left off.`]
      : ["Leadertape was quit while the tracks were being ID'd.", "“Carry on” starts that again."]
    : ["You stopped the ID'ing.", "The recording and its release info are kept."];
  return <Note><span className="font-bold">{lead}</span> {rest}</Note>;
}

// --- done ------------------------------------------------------------------------------------------

const EXTENSIONS: Record<string, string> = { mp3: ".mp3", aiff: ".aiff", wav: ".wav", flac: ".flac", alac: ".m4a" };

const FLOURISH_FIRST_MS = 150;          // from the success screen appearing to its first flourish
const FLOURISH_EVERY_MS = 5000;         // and again, while it's up

/** Over Done's files: the check in an ink square, what was made ("4 MP3s made", "24:12 // 58 MB"), and at the right the
 * folder it's in (one for each release, with several), which shows it in the Finder. From the check, a flourish runs out
 * across the dots (Paper.tsx), one of the five picked when this appears, the same one again every five seconds from
 * wherever the check is then, until it goes. None under Reduce motion. */
function Made({ plan, onReveal }: { plan: Plan; onReveal: (file?: string) => void }) {
  const check = useRef<HTMLSpanElement>(null);
  const reduced = useReducedMotion();
  const [kind] = useState(pickFlourish);
  useEffect(() => {
    if (reduced) return;
    const run = () => {
      const box = check.current?.getBoundingClientRect();
      if (box) flourish(kind, box.left + box.width / 2, box.top + box.height / 2);
    };
    let every = 0;
    const first = window.setTimeout(() => {
      run();
      every = window.setInterval(run, FLOURISH_EVERY_MS);
    }, FLOURISH_FIRST_MS);
    return () => {
      window.clearTimeout(first);
      window.clearInterval(every);
      flourish(null);
    };
  }, [kind, reduced]);
  const made = plan.tracks.filter((t) => t.make);
  const length = made.reduce((sum, t) => sum + t.length, 0);
  const bytes = made.reduce((sum, t) => sum + t.size, plan.one_file?.size ?? 0);
  return (
    <div className="mt-5 flex min-w-0 items-center gap-4">
      <span ref={check} className="grid size-[42px] shrink-0 place-items-center bg-ink text-paper">
        <Icon name="check" className="size-6" />
      </span>
      <div className="min-w-0 shrink-0">
        <h2 className="text-lg font-bold">{filesText(made, plan.settings.output.formats.length, plan.files_word, plan.one_file?.files)} made</h2>
        <p className="tabular text-sm text-mute">{[duration(length), bytes ? size(bytes) : null].filter(Boolean).join(" // ")}</p>
      </div>
      <div className="flex min-w-0 flex-1 flex-col items-end gap-1 text-sm">
        {plan.folders.map((f) => (
          <PathButton key={f.path} path={f.path} onShow={() => onReveal(f.file ?? undefined)} className="max-w-full" />
        ))}
      </div>
    </div>
  );
}

/** Done: what was made and the folder it's in; a row per file (play, its number, its name, how long and how loud); then
 * what went through unchecked, if anything did. Playing a file opens its row on the file's waveform, to see where it's
 * got to and move about in it; Space plays and pauses the open one. `onReveal`: show a file in the Finder (the one
 * named, or the first): pressing a folder, or "Show in Finder" in a row's menu (its "More" button, or a right-click on
 * it). `onShow`: what "Show files" does. */
export function FilesBox({ job, plan, onReveal, onShow, onReview }: {
  job: Job; plan: Plan; onReveal: (file?: string) => void; onShow: () => void; onReview: () => void;
}) {
  // In the Mac app, File › Show in Finder is there while this is: it does what "Show files" does.
  useEffect(() => {
    host.menus({ showInFinder: true });
    return () => host.menus({ showInFinder: false });
  }, []);
  useHostEvent("showInFinder", onShow);
  const player = useFilePlayer();
  const formats = plan.settings.output.formats;
  const whole = plan.one_file?.files ? { ...plan.one_file, index: plan.tracks.length, number: "" } : null;
  const rows = [...plan.tracks.filter((t) => t.make).map((t) => ({ ...t, number: t.position || t.called.padStart(2, "0") })), ...(whole ? [whole] : [])];
  const things = unchecked(plan);
  const open = rows.find((t) => t.file && t.file === player.open);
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
  return (
    <>
      <Made plan={plan} onReveal={onReveal} />
      <Section title="Files" bodyClassName="px-5 py-1">
        <ol>
          {rows.map((t) => {
            const stem = t.file ? t.file.replace(/\.[^.]+$/, "") : "artist" in t ? `${t.artist} - ${t.title}` : t.title;
            const names = formats.length === 1 && t.file ? t.file : `${stem} ${formats.map((f) => EXTENSIONS[f] ?? f).join(" ")}`;
            const opened = t.index === open?.index;
            return (
              <FileRow key={t.index} title={t.title} file={t.file} onReveal={onReveal} className={cx(opened && "pb-3")} line={<>
                  {t.file ? <PlayButton beside playing={player.playing === t.file} title={t.title} onClick={() => play(t.file!)} audio={player.audio} bands={player.bands} />
                    : <span aria-hidden className="size-small shrink-0" />}
                  <span className="tabular w-6 shrink-0 text-mute">{t.number}</span>
                  <span className="min-w-0 flex-1 truncate font-medium" {...help(t === whole ? `${names}: the whole rip as one file. The cue sheet beside it says where each track starts` : names)}>{names}</span>
                  <span className="tabular shrink-0 text-right">{t.length_text}</span>
                  <span className="tabular min-w-22 shrink-0 text-right text-mute">
                    {!t.file ? <span className="text-ink">not found</span> : t.lufs !== null ? `${num(t.lufs)} LUFS` : ""}
                  </span>
                </>}
                below={opened && (
                  <FileWave key={t.file} jobId={job.id} file={t.file!} title={t.title} length={t.length}
                    audio={player.audio} onSeek={player.seek} />
                )} />
            );
          })}
        </ol>
        {plan.settings.output.archive && job.recording && (
          <p className="flex min-w-0 items-baseline border-t border-line py-3 text-sm" {...help(folderOf(job.recording))}>
            <span className="shrink-0 whitespace-pre text-mute">Cue sheet in </span><PathLine path={folderOf(job.recording)} />
          </p>
        )}
        {player.element}
      </Section>
      {things.length > 0 && (
        <div className="mt-5">
          <Callout kind="plain" title={`${things.length} ${things.length === 1 ? "thing" : "things"} went through unchecked.`}
            actions={<Button variant="quiet" className="-mr-1.5" onClick={onReview}>Back to review</Button>}>{uncheckedText(things)}</Callout>
        </div>
      )}
    </>
  );
}

/** One of Done's files: its line, and under it (`below`) its waveform while it's open. With a file, the "More" button
 * (⋯) at the line's end opens its menu; so does a right-click anywhere on the row. */
function FileRow({ title, file, onReveal, line, below, className }: {
  title: string; file: string | null; onReveal: (file?: string) => void; line: React.ReactNode; below?: React.ReactNode;
  className?: string;
}) {
  const menu = useMenu(`“${title}”`, file ? [{ label: "Show in Finder", icon: "folder", run: () => onReveal(file) }] : []);
  const has = !!file;
  return (
    <li className={cx("border-b border-line text-sm last:border-b-0", className)}
      onContextMenu={has ? menu.onContextMenu : undefined}>
      <div className="flex min-h-[44px] items-center gap-3 py-1.5">
        {line}
        <span className="w-small shrink-0">
          {has && (
            <button {...menu.button} aria-label={`More for “${title}”`} {...help("More")}
              className={cx("grid size-small place-items-center border transition-colors",
                menu.open ? "border-ink bg-ink text-paper" : "border-transparent hover:border-ink")}>
              <Icon name="more" />
            </button>
          )}
        </span>
      </div>
      {below}
      {menu.element}
    </li>
  );
}

const WAVE_H = 56;

/** The open file's waveform (drawn as the review draws the recording's), an accent line where it's got to (gone once it's
 * played out), and "2:21 / 6:09" beside it. Click or drag in it to move; the arrow keys move 5 seconds. */
function FileWave({ jobId, file, title, length, audio, onSeek }: {
  jobId: string; file: string; title: string; length: number;
  audio: React.RefObject<HTMLAudioElement | null>; onSeek: (t: number) => void;
}) {
  const { scheme } = useTheme();     // light or dark: the canvas draws in the page's colours
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box);
  const canvas = useRef<HTMLCanvasElement>(null);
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

  // The waveform, the whole file across the box.
  useEffect(() => {
    if (!canvas.current || !width) return;
    const ctx = setup(canvas.current, width, WAVE_H);
    if (peaks) drawWave(ctx, peaks, null, 0, duration, width, 2, WAVE_H - 4, colours().ink);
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
    <div className="flex items-center gap-3">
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
        <div ref={line} aria-hidden data-playhead className="absolute inset-y-0 w-0.5 bg-accent" style={{ left: -1 }} />
      </div>
      <span className="tabular min-w-20 shrink-0 text-right text-mute">
        <span className="font-medium text-ink">{clock(at)}</span> / {clock(duration)}
      </span>
    </div>
  );
}
