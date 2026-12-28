// What a run (ID'ing tracks, or making files) has said so far, read from its events: its steps, the tracks it has
// found or made, how long it has to go, and what stopping it leaves; and what a rip waiting its turn waits for.

import type { FoundTrack, Job, Plan, PlanTrack, ProgressEvent } from "./api";
import { duration } from "./format";

const STEP_LABELS: Record<string, string> = {
  checksum: "Reading the recording",
  tracklist: "Reading the release info",
  release: "Finding the release",
  analyse: "Finding where each track starts and ends",
  level: "Checking the recording",
  clean: "Cleaning",
  encode: "Making the files",
};

export const URL_RE = /https?:\/\/[^\s)<>"“”]+/;

export interface StepState {
  key: string;
  label: string;
  state: "done" | "current" | "pending";
  detail?: string;
  url?: string;     // the page the detail is about, such as the release found on Discogs
}

/** The events of the latest run: everything after the last "stage" marker (written when it's queued, and
 * again when it starts). */
export function lastRun(events: ProgressEvent[]): ProgressEvent[] {
  const at = events.map((e) => e.kind).lastIndexOf("stage");
  return at >= 0 ? events.slice(at + 1) : events;
}

/** The latest run's steps: those it's been through, the one it's on, and those to come. */
export function steps(job: Pick<Job, "stage"> & { settings: Pick<Job["settings"], "clean"> }, events: ProgressEvent[]): StepState[] {
  const expected = job.stage === "render"
    ? [...(job.settings.clean !== "none" ? ["clean"] : []), "encode"]
    : ["tracklist", "release", "checksum", "analyse", "level"];
  const seen: string[] = [];
  const detail: Record<string, string> = {};
  const urls: Record<string, string | undefined> = {};
  const lines: Record<string, number> = {};
  let current: string | null = null;
  for (const e of lastRun(events)) {
    if (e.kind === "step" && e.step) {
      // (Which tracks were recorded is worked out on the way to where they are: one step, ticked once they're found.)
      current = e.step === "tracks" ? "analyse" : e.step;
      if (!seen.includes(current)) seen.push(current);
    } else if (current && e.kind === "found") {
      detail[current] ??= e.tracks?.length === 1 ? "1 track" : `${e.tracks?.length ?? 0} tracks`;     // (a warning says more)
    } else if (current && (e.kind === "log" || e.kind === "warning") && e.text.trim()) {
      lines[current] = (lines[current] ?? 0) + 1;
      if (current === "tracklist" && lines[current] > 1) continue;      // the first release's line stands for them
      detail[current] = plainDetail(e.text.trim());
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
export function plainDetail(text: string): string {
  const found = text.match(/^Found (?:on |\()(\w+)\)?:/i);
  if (found) {
    // (Apple Music: kept for older rips)
    const where = { apple: "Apple Music", discogs: "Discogs", musicbrainz: "MusicBrainz", bandcamp: "Bandcamp", web: "the web" }[found[1].toLowerCase()] ?? found[1];
    const lengths = text.match(/the lengths from (\w+):/);
    return `Found on ${where}` + (lengths ? `, lengths from ${lengths[1]}` : "");
  }
  // The recording's own line: how long it is and its rate. (Its name is at the top of the page, or the rip's is.)
  const recording = text.match(/^Recording: .* \(([\d:.]+), (\d+) Hz\)$/);
  if (recording) {
    const seconds = recording[1].split(":").reduce((all, part) => all * 60 + Number(part), 0);
    return `${duration(seconds)}, ${Number(recording[2]) / 1000} kHz`;
  }
  return text.replace(/^! /, "");
}

/** Where the latest run found the tracks, once it has (`at`: when it said so); null until then. */
export function foundTracks(events: ProgressEvent[]): { at: number; tracks: FoundTrack[] } | null {
  const e = lastRun(events).filter((e) => e.kind === "found").at(-1);
  return e?.tracks?.length ? { at: e.at, tracks: e.tracks } : null;
}

/** How many of the tracks the line has passed, `along` (0–1) the recording: a track's flag lands once the line is past
 * its end, and all are down when it gets to the recording's. */
export function landed(tracks: Pick<FoundTrack, "end">[], along: number, length: number): number {
  if (along >= 1 || !length) return tracks.length;
  return tracks.filter((t) => t.end <= along * length).length;
}

/** The one line under the waveform: what the engine's doing until it has found the tracks, in its step's own words, then
 * how many have landed. */
export function idingLine(list: StepState[], found: number | null, down: number): string {
  if (found !== null) return `${down} of ${found} ${found === 1 ? "track" : "tracks"} found`;
  return (list.find((s) => s.state === "current") ?? list[0]).label;
}

/** What a rip waiting its turn waits for: the rip running now, and how many more (`ahead`) start before it does. */
export function queueWords(running: Pick<Job, "album" | "stage"> | null, ahead: number): [string, string] {
  const title = ahead ? "In line." : "Next in line.";
  const more = ahead === 1 ? "1 more rip is" : `${ahead} more rips are`;
  const waiting = `${more} waiting before this one`;
  if (!running) return [title, ahead ? `${waiting}. It starts by itself after ${ahead === 1 ? "that one" : "them"}.` : "This starts by itself."];
  const doing = `${running.album ?? "Another rip"} is ${running.stage === "render" ? "being made" : "having its tracks ID'd"}`;
  return [title, ahead ? `${doing}, and ${waiting}. This starts by itself after them.` : `${doing}. This starts by itself when it's done.`];
}

/** That the page can be closed; and the notification, when one will be sent. */
export function keepsGoing(notified: boolean): string {
  return `You can close this page. It keeps going${notified ? ", and you'll get a notification" : ""}.`;
}

/** What a running rip is doing, in a few words: "ID'ing tracks", "Cleaning // 3 of 12", "Making files // 3 of 12"
 * (the track it's on, and how many there are). */
export function doing(job: Pick<Job, "status" | "step" | "track" | "tracks">): string {
  if (job.status === "analysing") return "ID'ing tracks";
  if (job.status !== "rendering") return "";
  const of = job.track && job.tracks ? ` // ${job.track > job.tracks ? "the whole rip" : `${job.track} of ${job.tracks}`}` : "";
  return job.step === "clean" ? `Cleaning${of}` : `Making files${of}`;
}

// --- making files ------------------------------------------------------------------------------------

/** One of the files a make makes, a track or (`whole`) the whole rip as one file, after them: its "made" event once it's made
 * (with its loudness and clicks, when the make said). */
export type Row = {
  track: Pick<PlanTrack, "index" | "title" | "position" | "called" | "length_text">; whole: boolean;
  state: "made" | "current" | "waiting"; made?: ProgressEvent;
};

const ONE_FILE = 0.5;        // how much of a make the whole rip as one file is, beside its tracks (the engine's, making.py)

/** Which tracks are made, which is being made, and which wait. A make says when each track is made (a "made" event); a rip
 * made before that only says which track it was on. Those a make that stopped had finished (`kept`) are made from the
 * start, before the one that goes on with it has said so. */
export function rowsOf(job: Pick<Job, "status" | "track">, plan: Pick<Plan, "tracks" | "kept" | "one_file">, events: ProgressEvent[]) {
  const of = (run: ProgressEvent[]) => new Map(run.filter((e) => e.kind === "made" && e.track).map((e) => [e.track!, e]));
  const made = of(lastRun(events)), before = of(events);
  const done = job.status === "done";
  const on = job.status === "rendering" ? job.track : null;       // the track being cleaned or made (1 = first)
  const reached = job.track ? job.track - 1 : 0;                  // the tracks before the one it's on are made
  // (A track that's left out isn't one of them; the events go by a track's place in the whole list.)
  const whole = plan.one_file?.files ? { ...plan.one_file, index: plan.tracks.length, position: "", called: "", make: true } : null;
  const rows: Row[] = [...plan.tracks, ...(whole ? [whole] : [])].flatMap((track, i) => {
    if (!track.make) return [];
    const kept = !done && plan.kept.includes(i);
    const isMade = done || made.has(i + 1) || kept || i < reached;
    return [{ track, whole: track === whole, state: isMade ? "made" : on === i + 1 ? "current" : "waiting", made: made.get(i + 1) ?? (kept ? before.get(i + 1) : undefined) }];
  });
  const at = rows.findIndex((r) => r.track.index + 1 === on);
  return { rows, count: rows.filter((r) => r.state === "made").length, on: at < 0 ? null : at + 1 };      // (on: which of them)
}

/** How many files are made: a track's one for each format, and the whole rip's as one file. */
export function filesMade(rows: Pick<Row, "state" | "whole">[], formats: number, whole: number): number {
  return rows.reduce((n, r) => n + (r.state !== "made" ? 0 : r.whole ? whole : formats), 0);
}

/** How much of the make was done before it started, 0–1, as it counts it (each track for its length): the tracks it said
 * were made before it had started on any. */
export function doneBefore({ tracks, one_file }: { tracks: Pick<PlanTrack, "make" | "starts_at" | "ends_at">[]; one_file: { files: number } | null },
  events: ProgressEvent[]): number {
  const run = lastRun(events);
  const first = run.findIndex((e) => e.kind === "step" && e.track);
  const kept = run.slice(0, first < 0 ? run.length : first).filter((e) => e.kind === "made").map((e) => e.track! - 1);
  const lengths = tracks.map((t) => (t.make ? t.ends_at - t.starts_at : 0));
  const sum = (all: number[]) => all.reduce((a, b) => a + b, 0);
  if (one_file?.files) lengths.push(ONE_FILE * sum(lengths));
  return sum(lengths) ? sum(lengths.filter((_, i) => kept.includes(i))) / sum(lengths) : 0;
}

/** "About 2 minutes left", from how far the make is (`overall`, 0–1), how far it was when it started (`before`), and how
 * long it's taken since (s); null until that can be told. */
export function timeLeft(overall: number | null, before: number, took: number): string | null {
  if (overall === null || overall - before < 0.03 || took < 3) return null;
  const left = (took * (1 - overall)) / (overall - before);
  if (left < 5) return "Nearly done";
  if (left < 55) return `About ${Math.max(5, Math.round(left / 5) * 5)} seconds left`;
  if (left < 90) return "About a minute left";
  return `About ${Math.round(left / 60)} minutes left`;
}

/** What Stop does to the files, on the button: those already made stay. */
export function stopLabel(files: number): string {
  return files ? `Stop, keep ${files} ${files === 1 ? "file" : "files"}` : "Stop";
}

/** What a make that was stopped left, in a title and a line: which tracks are made, by name (three at most). */
export function stoppedWords(made: string[], total: number): [string, string] {
  const rest = "The recording and your review are as you left them.";
  if (!made.length) return ["Stopped. No files were made.", rest];
  const names = made.length > 3 ? [...made.slice(0, 3), `${made.length - 3} more`] : made;
  const list = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0];
  return [`Stopped. ${made.length} of ${total} ${made.length === 1 ? "is" : "are"} made and kept.`, `${list}. ${rest}`];
}

const UNEXPECTED = "Unexpected error: ";
const LONGEST_REASON = 220;

/** Whether it failed for a reason nobody foresaw, so all there is to say is in the log: the server marks one. */
export function unexpected(job: Pick<Job, "status" | "error">): boolean {
  return job.status === "failed" && !!job.error?.startsWith(UNEXPECTED);
}

/** What went wrong with one that failed: what failed and why, on a line or two (the rest of a long reason is in the log), and
 * what's there now and what “Try again” does. `kept`: how many of the `made` tracks it needn't make again. */
export function failedWords({ stage, error }: Pick<Job, "stage" | "error">, made: number, kept: number, total: number): [string, string] {
  const making = stage === "render", what = making ? "Making the files" : "ID'ing tracks";
  const odd = !!error?.startsWith(UNEXPECTED);
  const why = (odd ? error!.slice(UNEXPECTED.length) : error ?? "something went wrong").trim().split("\n")[0];
  const title = `${what} failed${odd ? " unexpectedly" : ""}: ${why.length > LONGEST_REASON ? `${why.slice(0, LONGEST_REASON).trimEnd()}…` : why}`;
  const quicker = "“Try again” uses whatever was already worked out, so it's quicker.";
  if (!making) return [title, `The recording and its release info are kept. ${quicker}`];
  if (!made) return [title, `No files were made. ${quicker}`];
  const left = total - kept;
  return [title, `${made} of ${total} ${total === 1 ? "was" : "were"} finished. ${!kept || !left ? quicker
    : `“Try again” makes the other ${left === 1 ? "one" : left}.`}`];
}

/** What going on with a make that was stopped makes: the tracks not made; or all of them, when the review or a file has
 * changed since (`kept`: how many it needn't make again). `all`: what they come to, "4 MP3s". */
export function goOnLabel(made: number, kept: number, total: number, all: string): string {
  if (!made) return `Make ${all}`;
  if (!kept) return total === 1 ? "Make it again" : `Make all ${total} again`;
  if (kept === total) return "Finish";                  // (stopped at the whole rip as one file, and that's been switched off)
  return total - kept === 1 ? "Make the other one" : `Make the other ${total - kept}`;
}
