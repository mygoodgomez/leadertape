// What a run (ID'ing tracks, or making files) has said so far, read from its events: its steps, the tracks it has
// found, and what a rip waiting its turn waits for.

import type { FoundTrack, Job, ProgressEvent } from "./api";
import { duration } from "./ui";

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
