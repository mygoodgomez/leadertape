// The things to check: where on the page each is written (once: above the recording, on its release's heading, or on
// its track's row), and what it says there.

import type { CheckKind, Plan, PlanCheck, PlanRelease, PlanTrack } from "./api";
import type { Edge } from "./edges";

/** Where each thing to check goes. One about a track is on its row; one about a release, on its heading; anything else
 * is about the whole recording, and goes above it. */
export interface Placed {
  whole: PlanCheck[];
  releases: Record<string, PlanCheck[]>;     // by the release's id
  tracks: Record<number, PlanCheck[]>;       // by the track's place in the list
}

export function placeChecks(plan: Pick<Plan, "checks" | "tracks" | "releases">): Placed {
  const out: Placed = { whole: [], releases: {}, tracks: {} };
  for (const c of plan.checks) {
    const track = trackOf(c, plan.tracks);
    if (track !== null) (out.tracks[track] ??= []).push(c);
    else {
      const release = releaseOf(c, plan.releases);
      if (release !== null) (out.releases[release] ??= []).push(c);
      else out.whole.push(c);
    }
  }
  return out;
}

/** The release a check is about, by its id: with only one, what's said about a release's info or cover is about that. */
function releaseOf(c: PlanCheck, releases: PlanRelease[]): string | null {
  if (releases.some((r) => r.id === c.release)) return c.release;
  return releases.length === 1 && (c.kind === "release" || c.kind === "art") ? releases[0].id : null;
}

/** The track a check is written on. A track change is between two, and is written on the one before it, unless that
 * one's left out: then only where the next one starts matters. */
function trackOf(c: PlanCheck, tracks: PlanTrack[]): number | null {
  if (c.track === null || !tracks[c.track]) return null;
  return c.kind === "split" && !tracks[c.track].make && tracks[c.track + 1] ? c.track + 1 : c.track;
}

const START: CheckKind[] = ["not_found", "preview"];       // whether it's the right track at all: heard at its start
const NEAR_S = 5;                                          // as far either side of an edge as its close-up shows

/** Which of a track's two edges a check on it is about, so its close-up can be marked; null for neither. */
export function edgeOf(c: PlanCheck, track: PlanTrack): Edge | null {
  if (c.kind === "split") return c.track === track.index ? "end" : "start";
  if (c.kind === "cut_off" || c.kind === "overlap") return "end";
  if (START.includes(c.kind)) return "start";
  if (c.at === null) return null;
  if (Math.abs(c.at - track.ends_at) <= NEAR_S) return "end";
  return Math.abs(c.at - track.starts_at) <= NEAR_S ? "start" : null;
}

/** What a check says on its track's row, without what the row says already: the track's title, and a full stop.
 * "“Gaze”: 53 s longer than the release." reads "53 s longer than the release", "“Gaze” reached the cap…" "Reached the
 * cap…". A track change says why it's doubted. */
export function said(c: PlanCheck, tracks: PlanTrack[]): string {
  const t = c.track !== null ? tracks[c.track] : undefined;
  let text = c.text.replace("(listen to the removed file)", "(listen with Removed, under the waveform)");      // the CLI's words
  if (c.kind === "split") {
    const why = t?.split_after?.reasons ?? [];
    if (why.length) text = why.join("; ");
  } else if (t && text.startsWith(`“${t.title}”`)) {
    text = text.slice(t.title.length + 2).replace(/^:?\s+/, "") || c.text;
  }
  text = text[0].toUpperCase() + text.slice(1);
  return /[.!?]\s/.test(text) ? text : text.replace(/\.$/, "");       // one sentence is a label: no full stop
}

const THAN = / than the release$/;

/** A row's problem in two parts: what's always said, and what only is where there's room for it ("53 s longer",
 * " than the release"). */
export function inShort(text: string): [string, string] {
  const than = text.match(THAN)?.[0] ?? "";
  return [text.slice(0, text.length - than.length), than];
}

/** "Looks right" for something heard to be fine; anything else is only taken off the list. */
export function dismissWord(kind: CheckKind): "Looks right" | "Dismiss" {
  return kind === "split" || kind === "cut_off" || START.includes(kind) ? "Looks right" : "Dismiss";
}

/** What was still to check when the files were made, a sentence each, as Review's rows say it, without what to do about
 * it: "No genre.", "B2 is 53 s longer than the release." Not about a track that wasn't made. */
export function unchecked(plan: Pick<Plan, "checks" | "tracks" | "releases">): string[] {
  return plan.checks.flatMap((c) => {
    const track = c.track === null ? null : plan.tracks[trackOf(c, plan.tracks)!];
    if (track && !track.make) return [];
    const text = said(c, plan.tracks);
    const stop = (s: string) => `${s.replace(/([.!?])\s+[A-Z“].*$/, "$1").replace(/[.!?]$/, "")}.`;        // (its first sentence)
    if (!track) return [c.kind === "release" && c.about === "genre" ? "No genre." : c.kind === "art" && c.about !== "line" ? "No cover." : stop(text)];
    const who = track.position || `“${track.title}”`;
    if (/^\d/.test(text)) return [stop(`${who} is ${text}`)];                   // a length: "53 s longer than the release"
    // What said that started with the track's name says it about its position: "“Gaze” reached the cap": "B2 reached the cap".
    return [stop(c.kind !== "split" && c.text.startsWith(`“${track.title}” `) ? who + c.text.slice(track.title.length + 2) : `${who}: ${text[0].toLowerCase()}${text.slice(1)}`)];
  });
}

/** Those in a line: three at most, and how many more there are. */
export function uncheckedText(things: string[]): string {
  return things.slice(0, 3).join(" ") + (things.length > 3 ? ` And ${things.length - 3} more.` : "");
}

/** The line beside the main button: what's left to check. */
export function toCheckText(n: number): string {
  return n ? `${n} to check` : "Nothing left to check";
}
