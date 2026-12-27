// Making a rip's files, and the files once they're made: the "Making files" box (a row per track, made, being
// made or waiting), which stays as it was when a make stops (failed, stopped, or Leadertape quit), and Done's
// "Files" box, with what the report has to say, under a check and "MP3s made", from which a flourish runs out
// across the dots.

import { useEffect, useMemo, useRef, useState, type PointerEvent as ReactPointerEvent, type RefObject } from "react";
import { useActivity } from "./activity";
import { api, type Job, type Levels, type Peaks, type Plan, type PlanTrack, type ProgressEvent } from "./api";
import { MeterBars, useMeter, type Bands } from "./Meter";
import { flourish, pickFlourish } from "./Paper";
import { player, usePlayer } from "./player";
import { useTheme } from "./theme";
import { useReducedMotion } from "./Ticker";
import { filesText } from "./tracks";
import { clock, drawWave, setup, useWidth } from "./Waveform";
import { host, useHostEvent } from "./host";
import { BRACKETED, Brackets, Callout, Chip, Icon, LineBar, Note, PathButton, ProgressBar, Section, Spinner, Stripes, colours, cx, duration, num, pathText, size, help, useMenu } from "./ui";

/** What a rip waiting its turn waits for: a recording (nothing runs while one does), which is a warning, or the
 * rip before it, which is ordinary queueing. */
export function useWaitingFor(): "recording" | "rip" {
  return useActivity()?.take ? "recording" : "rip";
}

/** The plain words for a rip waiting for the rip before it. */
export const WAITING_FOR_RIP = "Waiting for the rip before it to finish…";

/** A rip held up while a record plays, and why. Nothing is wrong, so it's a plain notice. It goes by itself once the
 * recording stops and the rip starts. */
export function WaitingForRecording({ stage }: { stage: Job["stage"] }) {
  const what = stage === "render" ? "Making the files" : "“ID tracks”";
  return (
    <Callout kind="plain" spinner title="Waiting for the recording to stop">
      {`Nothing else runs while a record plays. ${what} starts by itself when the recording stops.`}
    </Callout>
  );
}

/** The events of the latest run: everything after the last "stage" marker (written when it's queued, and
 * again when it starts). */
export function lastRun(events: ProgressEvent[]): ProgressEvent[] {
  const at = events.map((e) => e.kind).lastIndexOf("stage");
  return at >= 0 ? events.slice(at + 1) : events;
}

/** One track of a make: its "made" event once it's made (with its loudness and clicks, when the make said). */
type Row = { track: PlanTrack; state: "made" | "current" | "waiting"; made?: ProgressEvent };

/** Which tracks are made, which is being made, and which wait. A make
 * says when each track is made (a "made" event); a rip made before that only says which track it was on. */
export function rowsOf(job: Job, plan: Plan, events: ProgressEvent[]) {
  const made = new Map<number, ProgressEvent>();
  for (const e of lastRun(events)) if (e.kind === "made" && e.track) made.set(e.track, e);
  const done = job.status === "done";
  const running = job.status === "rendering";
  const on = running ? job.track : null;                   // the track being cleaned or made (1 = first)
  const reached = job.track ? job.track - 1 : 0;           // the tracks before the one it's on are made
  // (A track that's left out isn't one of them; the events go by a track's place in the whole list.)
  const rows: Row[] = plan.tracks.flatMap((track, i) => (!track.make ? [] : [{
    track, state: done || made.has(i + 1) || i < reached ? "made" : on === i + 1 ? "current" : "waiting",
    made: made.get(i + 1),
  }]));
  const at = rows.findIndex((r) => r.track.index + 1 === on);
  return { rows, count: rows.filter((r) => r.state === "made").length, on: at < 0 ? null : at + 1 };      // (on: which of them)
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

const LINE = "flex min-h-10 items-center gap-3 py-1.5";
const ROW = cx(LINE, "border-b border-line text-sm");

/** The make, a track at a time: while the files are made, and as it was left when it stopped. `title`: the
 * box's ("Making files", or "Where it got to" once stopped). Made tracks can be played while the rest are made. */
export function MakingBox({ job, plan, events, title }: {
  job: Job; plan: Plan; events: ProgressEvent[]; title: string;
}) {
  const player = useFilePlayer();
  const { rows, count, on } = rowsOf(job, plan, events);
  const n = rows.length;
  const running = job.status === "rendering";
  const queued = job.status === "queued";
  const stopped = !running && !queued;
  const aside = queued ? "waiting" : running ? `${on ?? 1} of ${n}`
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
      {queued && waitingFor === "recording" ? (
        <div className="mt-3"><WaitingForRecording stage={job.stage} /></div>
      ) : (running || queued) && (
        <div className="mt-2 flex justify-between gap-3 caps text-mute">
          <span>{queued ? WAITING_FOR_RIP : `Track ${on ?? 1} of ${n}`}</span>
          {left && <span>{left}</span>}
        </div>
      )}
      <ol className={cx("border-t border-line", job.status !== "cancelled" && "mt-3")}>
        {rows.map((r, i) => {
          const t = r.track;
          const detail = r.state === "made" ? madeLine(t.length_text, r.made)
            : r.state === "current" ? (job.step === "clean" ? cleaning(plan) : `making the ${plan.files_word === "files" ? "files" : "file"}`)
            : job.status === "cancelled" ? "not made" : job.status === "failed" && i === firstWaiting ? "stopped here" : "";
          return (
            <li key={t.index} className={ROW}>
              <RowMark state={r.state} />
              <span className="tabular w-8 shrink-0 text-mute">{t.position || String(t.index + 1).padStart(2, "0")}</span>
              <span className={cx("w-[38%] min-w-0 shrink-0 truncate", r.state === "current" && "font-medium")}>{t.title}</span>
              <span className="flex min-w-0 flex-1 items-center gap-3 text-mute">
                <span className="truncate">{detail}</span>
                {r.state === "current" && <TrackBar job={job} />}
              </span>
              {r.state === "made" && (job.status === "rendering" || job.status === "queued") && (
                <PlayButton beside playing={player.playing === String(t.index)} title={t.title}
                  onClick={() => player.toggle(String(t.index), api.madeUrl(job.id, t.index))} audio={player.audio} bands={player.bands} />
              )}
              <RowChip state={r.state} step={job.step} />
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
        : state === "current" ? <Spinner className="text-accent-ink" /> : <span className="text-faint">·</span>}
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
  return <LineBar fraction={job.fraction} label={label} className="w-24 shrink-0" />;
}

/** What happened to a make (or an ID'ing) that didn't finish, above where it got to: a callout when it failed, a
 * quiet note when it was stopped or Leadertape was quit. */
export function StoppedNote({ job, made, total }: { job: Job; made: number; total: number }) {
  const render = job.stage === "render";
  if (job.status === "failed") {
    return (
      <Callout kind="failed" title={`${render ? "Making the files" : "ID'ing tracks"} failed: ${job.error ?? "something went wrong"}`}>
        <p>{render && made
          ? `${made} of ${total} were finished. “Try again” uses whatever was already worked out, so it's quicker.`
          : "Nothing was written. “Try again” uses whatever was already worked out, so it's quicker."}</p>
      </Callout>
    );
  }
  const [lead, rest] = job.status === "interrupted"
    ? render
      ? ["Leadertape was quit while the files were being made.", `${made} of ${total} were finished. “Carry on” picks up where things left off.`]
      : ["Leadertape was quit while the tracks were being ID'd.", "“Carry on” starts that again."]
    : render
      ? ["You stopped the file creation.", `The recording, its release info, and your review are kept${made ? " along with the already generated files" : ""}.`]
      : ["You stopped the ID'ing.", "The recording and its release info are kept."];
  return <Note><span className="font-bold">{lead}</span> {rest}</Note>;
}

// --- done ------------------------------------------------------------------------------------------

/** The folder a file is in. */
const folderOf = (path: string) => path.slice(0, path.lastIndexOf("/")) || "/";

const EXTENSIONS: Record<string, string> = { mp3: ".mp3", aiff: ".aiff", wav: ".wav", flac: ".flac", alac: ".m4a" };

const FLOURISH_FIRST_MS = 150;          // from the success screen appearing to its first flourish
const FLOURISH_EVERY_MS = 5000;         // and again, while it's up

/** Over Done's files: the check in an ink square, "MP3s made" and what was made ("2 MP3s // 0:56 // 2 MB"),
 * hairlines to the right. From the check, a flourish runs out across the dots (Paper.tsx), one of the five picked
 * when this appears, the same one again every five seconds from wherever the check is then, until it goes. None
 * under Reduce motion. */
function Made({ plan }: { plan: Plan }) {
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
  const bytes = made.reduce((sum, t) => sum + t.size, 0);
  return (
    <div className="mt-6 flex min-w-0 items-center gap-4">
      <span ref={check} className="grid size-12 shrink-0 place-items-center bg-ink text-paper">
        <Icon name="check" className="size-7" />
      </span>
      <div className="min-w-0 shrink-0">
        <h2 className="text-lg">{plan.files_word[0].toUpperCase() + plan.files_word.slice(1)} made</h2>
        <p className="tabular mt-0.5 text-sm text-mute">
          {[filesText(made, plan.settings.output.formats.length, plan.files_word), duration(length), bytes ? size(bytes) : null].filter(Boolean).join(" // ")}
        </p>
      </div>
      <Stripes />
    </div>
  );
}

/** Done: a row per file (play, its number, its name, how long and how loud), the folder they're in and what
 * was kept beside them; then what the report has to say, if anything. Playing a file opens its row on the
 * file's waveform, to see where it's got to and move about in it; Space plays and pauses the open one.
 * `onReveal`: show a file in the Finder (the one named, or the first): pressing the folder line, or "Show in
 * Finder" in a row's menu (its "More" button, or a right-click on it). */
export function FilesBox({ job, plan, onReport, onReveal }: {
  job: Job; plan: Plan; onReport: () => void; onReveal: (file?: string) => void;
}) {
  // In the Mac app, File › Show in Finder is there while this is: it does what the folder line does.
  useEffect(() => {
    host.menus({ showInFinder: true });
    return () => host.menus({ showInFinder: false });
  }, []);
  useHostEvent("showInFinder", () => onReveal(plan.folders.at(-1)?.file ?? undefined));   // (the last folder's, as below)
  const player = useFilePlayer();
  const formats = plan.settings.output.formats;
  const tracks = plan.tracks.filter((t) => t.make);
  const n = tracks.length;
  const last = plan.folders.at(-1)!;
  const bytes = tracks.reduce((sum, t) => sum + t.size, 0);
  const count = formats.length === 1 ? `${n} file${n === 1 ? "" : "s"}` : `${n} tracks × ${formats.length} formats`;
  const open = tracks.find((t) => t.file && t.file === player.open);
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
      <Made plan={plan} />
      <Section title="Files" aside={<span className="tabular">{aside}</span>} className="mt-5">
        <ol className="border-t border-line">
          {tracks.map((t) => {
            const stem = t.file ? t.file.replace(/\.[^.]+$/, "") : `${t.artist} - ${t.title}`;
            const names = formats.length === 1 && t.file ? t.file : `${stem} ${formats.map((f) => EXTENSIONS[f] ?? f).join(" ")}`;
            const opened = t === open;
            return (
              <FileRow key={t.index} title={t.title} file={t.file} onReveal={onReveal} className={cx(opened && "pb-3")}
                lineClassName={cx(opened && "font-bold")} line={<>
                  {t.file ? <PlayButton playing={player.playing === t.file} title={t.title} onClick={() => play(t.file!)} audio={player.audio} bands={player.bands} />
                    : <span aria-hidden className="size-7 shrink-0" />}
                  <span className="tabular w-8 shrink-0 font-normal text-mute">{t.position || String(t.index + 1).padStart(2, "0")}</span>
                  <span className="min-w-0 flex-1 truncate" {...help(names)}>{names}</span>
                  <span className={cx("tabular w-16 shrink-0 text-right", !opened && "text-ink-2")}>{t.length_text}</span>
                  <span className={cx("tabular w-28 shrink-0 text-right", !opened && "text-ink-2")}>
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
        {/* A folder for each release, with several: each shows the first of its files. */}
        {plan.folders.slice(0, -1).map((f) => (
          <p key={f.path} className="mt-3 -mb-1.5 flex min-w-0 text-sm">
            <PathButton path={f.path} onShow={() => onReveal(f.file ?? undefined)} className="max-w-full shrink" />
          </p>
        ))}
        <p className="mt-3 flex min-w-0 items-center gap-2 text-sm">
          <PathButton path={last.path} onShow={() => onReveal(last.file ?? undefined)} className="max-w-full shrink" />
          {plan.settings.output.archive && job.recording && (
            <span className="min-w-0 shrink-[2] truncate text-mute" {...help(folderOf(job.recording))}>
              // cue sheet in {pathText(folderOf(job.recording))}
            </span>
          )}
        </p>
        {player.element}
      </Section>
      <ReportNote job={job} onReport={onReport} />
    </>
  );
}

/** One of Done's files: its line, and under it (`below`) its waveform while it's open. With a file, a "More"
 * button (⋯) at the line's end, shown under the pointer or with the keyboard in the row, as Delete is on Rips,
 * opens its menu; so does a right-click anywhere on the row. */
function FileRow({ title, file, onReveal, line, below, className, lineClassName }: {
  title: string; file: string | null; onReveal: (file?: string) => void; line: React.ReactNode; below?: React.ReactNode;
  className?: string; lineClassName?: string;
}) {
  const menu = useMenu(`“${title}”`, file ? [{ label: "Show in Finder", run: () => onReveal(file) }] : []);
  const has = !!file;
  return (
    <li className={cx("group/row border-b border-line text-sm", className)}
      onContextMenu={has ? menu.onContextMenu : undefined}>
      <div className={cx(LINE, lineClassName)}>
        {line}
        {has && (
          <span className={cx("w-7 shrink-0", !menu.open && "invisible group-focus-within/row:visible group-hover/row:visible")}>
            <button {...menu.button} aria-label={`More for “${title}”`} {...help("More")}
              className={cx("grid size-7 place-items-center border transition-colors",
                menu.open ? "border-ink bg-ink text-paper" : "border-transparent text-ink-2 hover:border-ink hover:text-ink")}>
              <Icon name="more" />
            </button>
          </span>
        )}
      </div>
      {below}
      {menu.element}
    </li>
  );
}

const WAVE_H = 56;

/** The open file's waveform (drawn as the review draws the recording's), the part played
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
