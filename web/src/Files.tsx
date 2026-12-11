// Making a rip's files, and the files once they're made: the "Making files" box (a row per track, made, being
// made or waiting), which stays as it was when a make stops (failed, stopped, or vinylrip quit), and Done's
// "Files" box, with what the report has to say.

import { useEffect, useRef, useState } from "react";
import { useActivity } from "./activity";
import { api, type Job, type Plan, type ProgressEvent } from "./api";
import { player, usePlayer } from "./player";
import { BRACKETED, Brackets, Callout, Chip, Icon, LineBar, Note, ProgressBar, Section, Spinner, cx, num, size } from "./ui";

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
 * page's player (the recording, in the review), and that stops the file. */
function useFilePlayer() {
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<string | null>(null);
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
    a.src = url;
    a.play().catch(() => setPlaying(null));
    setPlaying(key);
  };
  const element = <audio ref={audio} data-file onEnded={() => setPlaying(null)} />;
  return { playing, toggle, element };
}

function PlayButton({ playing, title, onClick }: { playing: boolean; title: string; onClick: () => void }) {
  return (
    <button type="button" aria-label={`${playing ? "Pause" : "Play"} “${title}”`} onClick={onClick}
      className={cx("grid size-7 shrink-0 place-items-center border border-ink transition-colors",
        playing ? "bg-ink text-paper" : "bg-panel hover:bg-ink hover:text-paper")}>
      <Icon name={playing ? "pause" : "play"} className="size-3" />
    </button>
  );
}

const ROW = "flex min-h-10 items-center gap-3 border-b border-dashed border-line-strong py-1.5 text-sm";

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
                  onClick={() => player.toggle(String(i), api.madeUrl(job.id, i))} />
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
 * was kept beside them; then what the report has to say, if anything. (Playing a file is L8's to grow.) */
export function FilesBox({ job, plan, onReport }: { job: Job; plan: Plan; onReport: () => void }) {
  const player = useFilePlayer();
  const formats = plan.settings.output.formats;
  const n = plan.tracks.length;
  const bytes = plan.tracks.reduce((sum, t) => sum + t.size, 0);
  const count = formats.length === 1 ? `${n} file${n === 1 ? "" : "s"}` : `${n} tracks × ${formats.length} formats`;
  return (
    <>
      <Section title="Files" aside={<span className="tabular">{count}{bytes ? ` // ${size(bytes)}` : ""}</span>} className="mt-5">
        <ol className="border-t border-dashed border-line-strong">
          {plan.tracks.map((t, i) => {
            const stem = t.file ? t.file.replace(/\.[^.]+$/, "") : `${t.artist} - ${t.title}`;
            const names = formats.length === 1 && t.file ? t.file : `${stem} ${formats.map((f) => EXTENSIONS[f] ?? f).join(" ")}`;
            return (
              <li key={i} className={ROW}>
                {t.file ? <PlayButton playing={player.playing === t.file} title={t.title}
                  onClick={() => player.toggle(t.file!, api.fileUrl(job.id, t.file!))} />
                  : <span aria-hidden className="size-7 shrink-0" />}
                <span className="tabular w-8 shrink-0 text-mute">{t.position || String(i + 1).padStart(2, "0")}</span>
                <span className="min-w-0 flex-1 truncate" title={names}>{names}</span>
                <span className="tabular w-16 shrink-0 text-right text-ink-2">{t.length_text}</span>
                <span className="tabular w-28 shrink-0 text-right text-ink-2">
                  {!t.file ? <span className="text-accent-ink">not found</span> : t.lufs !== null ? `${num(t.lufs)} LUFS` : ""}
                </span>
              </li>
            );
          })}
        </ol>
        <p className="mt-3 flex min-w-0 items-center gap-2 text-sm" title={plan.out_dir}>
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
