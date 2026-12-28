// While a record's recorded: which side is playing, which of its tracks, about how long until it's over, and what the
// Recording page says about it. From what the recorder hears (each needle drop, and when the music started after it and
// after each gap: live.py) and the release's own sides and lengths. All of it's an estimate, as a release's lengths can
// be wrong: it says "about", it's put right at each gap heard, and it says less when it can't tell.

import type { LiveState, RecordDrop } from "./api";

/** A track as a list has it: a typed one's, or a release's once it's been read. */
export interface Listed { position: string; title: string; time: string }

export interface SideTrack { position: string; title: string; seconds: number | null; at: number | null }   // at: (s) from the side's start

/** A side of the release. `seconds`: how long its tracks are together, null when it doesn't say one's. */
export interface Side { name: string; tracks: SideTrack[]; seconds: number | null }

/** The release's sides, or why there are none: no release info, still being read, none that says its sides, or a record that
 * isn't released. */
export type Sides = Side[] | "none" | "reading" | "unsaid" | "unreleased";

/** What the recorder has heard. */
export interface Heard { state: LiveState | null; seconds: number; drops: RecordDrop[]; locked: boolean }

const MOST = 0.7;          // of a side's length heard, and the needle dropped again is on the next side; under it, it was
                           // lifted to hear something again
const UNKNOWN_S = 5 * 60;  // (s) and with no lengths to go by, this much
const NEAR_S = 20;         // (s) a gap this near a track's start is that start; music this long past the last track isn't it

const seconds = (time: string) => (/^\d+(:\d+)+$/.test(time) ? time.split(":").reduce((t, n) => 60 * t + Number(n), 0) : null);

/** A track's side, from its position: "B" for "B2", "AA" for "AA1", and "" for one that doesn't say ("7", "CD1-3"). */
export function sideOf(position: string): string {
  return /^\s*([A-Z]|AA)(?![A-Z])/i.exec(position)?.[1].toUpperCase() ?? "";
}

/** A release's sides, in its own order, from its tracks' positions; null when one of them doesn't say its side. */
export function sidesOf(listed: Listed[]): Side[] | null {
  const sides: Side[] = [];
  for (const { position, title, time } of listed) {
    const name = sideOf(position);
    if (!name) return null;
    let side = sides.find((s) => s.name === name);
    if (!side) sides.push(side = { name, tracks: [], seconds: 0 });
    const long = seconds(time);
    side.tracks.push({ position, title, seconds: long, at: side.seconds });
    side.seconds = side.seconds === null || long === null ? null : side.seconds + long;
  }
  return sides.length ? sides : null;
}

/** The side being played: which of the release's it is, the needle drops on it, and whether it's been heard (most of its
 * length, or up to its run-out). A needle dropped after that is on the next side. */
export function sideNow(drops: RecordDrop[], sides: Side[] | null): { side: number; on: RecordDrop[]; heard: boolean } {
  let side = 0, on: RecordDrop[] = [];
  const heard = () => {
    const enough = sides?.[side]?.seconds ? MOST * sides[side].seconds! : UNKNOWN_S;
    return !!on.at(-1)?.ended || on.reduce((t, d) => t + (d.until === null ? 0 : d.until - d.starts[0]), 0) >= enough;
  };
  for (const d of drops) {
    if (heard()) [side, on] = [side + 1, []];
    on.push(d);
  }
  return { side, on, heard: heard() };
}

/** The side being played, with those `before` this recording counted in: number `n` of the record's (0: the first), and the one
 * after it. */
export function playing(drops: RecordDrop[], sides: Side[] | null, before = 0) {
  const { side, on, heard } = sideNow(drops, sides && sides.slice(before));
  const n = before + side;
  return { n, side: sides?.[n], next: sides?.[n + 1], on, heard, here: side };
}

/** How far into the side it is (s), from the music's start: the release's lengths added up, moved to the track start
 * nearest each gap heard, when one's near. A needle put back is taken to be at the start of the track it was lifted from.
 * Null before any music, and when the release doesn't say how long the side's tracks are. */
export function into(side: Side | undefined, on: RecordDrop[], now: number): number | null {
  if (!side?.seconds) return null;
  let from = 0, at: number | null = null;                 // it was `at` into the side `from` into the recording
  let lifted = 0;                                         // how far into the side the needle was lifted
  for (const d of on) {
    for (const [k, start] of d.starts.entries()) {
      if (at === null) [from, at] = [start, 0];
      else if (!k) [from, at] = [start, trackAt(side, lifted).at!];
      else {
        const here: number = at + start - from;
        const near = side.tracks.filter((t) => t.at! > at! && Math.abs(t.at! - here) <= NEAR_S)
          .sort((a, b) => Math.abs(a.at! - here) - Math.abs(b.at! - here))[0];
        if (near) [from, at] = [start, near.at!];
      }
    }
    if (at !== null && d.until !== null) lifted = at + d.until - from;
  }
  if (at !== null && !on.at(-1)!.starts.length) return trackAt(side, lifted).at;      // put back, and no music yet
  return at === null ? null : at + Math.max(0, now - from);
}

/** The track `t` seconds into the side. */
function trackAt(side: Side, t: number): SideTrack {
  return side.tracks.filter((track) => track.at! <= t).at(-1) ?? side.tracks[0];
}

/** What the page says. */
export interface Said {
  words: string;                     // what's happening, the biggest words on the page
  track: string;                     // the track that's playing (or next), in bold before...
  line: string;                      // ...the line under them
  sign: "live" | "flip" | "done" | null;
  turned: boolean;                   // the side's over: the panel's turned over, to be seen from across the room
  over: boolean;                     // and with it the record, as far as can be told
  name: string;                      // the side's letter; "" while nothing says which it is: the first, with no release info
  last: boolean;                     // the release has no side after it
  strip: { next: boolean; side: Side; at: number | null; state: "ahead" | "playing" | "over" } | null;    // the side's tracks (the next side's, between sides)
}

const letter = (n: number) => String.fromCharCode(65 + (n % 26));
const label = (t: SideTrack) => `${t.position} ${t.title}`;
const left = (s: number) => (s < 45 ? "less than a minute" : `about ${Math.round(s / 60)} min`);

/** `before`: how many of the record's sides are recorded already, on recordings before this one. */
export function said({ state, seconds: now, drops, locked }: Heard, known: Sides, before = 0): Said {
  const sides = typeof known === "string" ? null : known;
  const { side, next, n, on, heard } = playing(drops, sides, before);
  const name = side?.name ?? (sides || n ? letter(n) : "");          // (one side alone could be any: its files aren't called A1 either)
  const ending = `${name ? `Side ${name}` : "The side"} has ended`;
  const last = !!sides && n >= sides.length - 1;
  const music = on.at(-1)?.starts.length ? on.at(-1)!.until! : null;       // when there was last music, since the needle was dropped
  const quiet = state !== "playing" && music !== null;
  // (Playing, but not for long enough to be sure it's music: the start of the side.)
  const at = into(side, on, quiet ? music! : now) ?? (state === "playing" && side?.seconds ? 0 : null);
  const say = (words: string, line: string, more: Partial<Said> = {}): Said => ({
    words, line, track: "", sign: null, turned: false, over: false, name, last,
    strip: side ? { next: false, side, at, state: at === null ? "ahead" : "playing" } : null, ...more,
  });
  // The side's over: the next one's tracks are shown, or (the last) its own, all of them played.
  const ended = {
    turned: true, over: last || !sides,
    strip: next ? { next: true, side: next, at: null, state: "ahead" as const } : side ? { next: false, side, at: null, state: "over" as const } : null,
  };
  const unsaid = known === "none" ? "Release info would say which track, and how long is left."
    : known === "reading" ? "Reading the release info."
    : known === "unsaid" ? "The release info doesn't say which side each track is on."
    : known === "unreleased" ? "ID tracks finds the tracks from the gaps, once it's recorded."
    : !side ? `The release info has no side ${name}.`
    : "The release info doesn't say how long this side's tracks are.";
  const flip = !sides ? "Flip the record, or press “Stop” if that's all of it."
    : `${n % 2 ? `Put side ${next?.name} on.` : "Flip the record."} It keeps recording, so there's nothing to press.`;

  if (state === "needle_up" || (state === "waiting" && drops.length)) {
    if (!drops.some((d) => d.starts.length)) return say("Drop the needle", "On the smooth edge, before the music starts.");
    if (heard && last) return say(ending, "That's the whole record. Press “Stop”.", { ...ended, sign: "done" });
    if (heard) return say("Needle's up", next ? `Drop it on side ${next.name}.` : "Drop it on the next side, or press “Stop” if that's all of it.",
      { ...ended, sign: "flip" });
    return say("Needle's up", on.some((d) => d.starts.length) ? "Drop it again to carry on." : `Drop it on side ${name}.`);
  }
  if (state === null || state === "waiting") return say("Drop the needle", "On the smooth edge, before the music starts.");
  if (state === "lead_in") return say("Lead-in", "The music's about to start.", { sign: "live" });

  const gone = at !== null && side!.seconds! - at <= NEAR_S;               // the side's last track is over, if the music is
  // Only the groove's noise for a while: the side's over. (A quiet passage can sound the same, so when the release says
  // there's a minute of the side or more to come, it takes a minute of nothing, or the needle going round.)
  if (state === "run_out" && (locked || at === null || side!.seconds! - at < 60 || now - music! >= 60)) {
    return last ? say(ending, "That's the whole record. Press “Stop”.", { ...ended, sign: "done" })
      : say(ending, flip, { ...ended, sign: "flip" });
  }
  if (state === "playing") {
    if (at === null) return say("Playing", unsaid, { sign: "live" });
    const track = trackAt(side!, at);
    // Past the end of the last track by more than its length can be out: how long is left can't be told.
    if (at > side!.seconds! + NEAR_S) return say("Playing", "", { sign: "live", track: label(track) });
    return say("Playing", `, ${left(side!.seconds! - at)} left on side ${name}`, { sign: "live", track: label(track) });
  }
  if (gone) return say("Run-out", `That was the last track on side ${name}.`, { sign: "live" });
  if (at === null) return say("Between tracks", unsaid, { sign: "live" });
  // The track that's coming: the one starting nearest here, or, with none near, still the one that was playing.
  const coming = side!.tracks.find((t) => Math.abs(t.at! - at) <= NEAR_S && t.at! > 0) ?? trackAt(side!, at);
  return say("Between tracks", `, ${left(side!.seconds! - Math.max(at, coming.at!))} left on side ${name}`, { sign: "live", track: label(coming) });
}

/** How much of each track on the strip has played, 0 to 1, and which is playing (-1: none). */
export function played(strip: NonNullable<Said["strip"]>): { parts: number[]; playing: number } {
  const { side, at, state } = strip;
  if (state === "over") return { parts: side.tracks.map(() => 1), playing: -1 };
  if (at === null) return { parts: side.tracks.map(() => 0), playing: -1 };
  const parts = side.tracks.map((t) => Math.min(1, Math.max(0, (at - t.at!) / Math.max(t.seconds!, 1))));
  return { parts, playing: side.tracks.indexOf(trackAt(side, at)) };
}
