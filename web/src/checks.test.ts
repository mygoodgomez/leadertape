import { expect, test } from "vitest";
import type { PlanCheck, PlanRelease, PlanTrack } from "./api";
import { dismissWord, edgeOf, inShort, placeChecks, said, toCheckText, unchecked, uncheckedText } from "./checks";

const check = (c: Partial<PlanCheck>): PlanCheck =>
  ({ id: "x", text: "Something.", kind: "other", track: null, at: null, release: null, about: "", fix: null, ...c });
const track = (index: number, t: Partial<PlanTrack> = {}): PlanTrack =>
  ({ index, title: `T${index + 1}`, starts_at: index * 100, ends_at: index * 100 + 90, make: true, split_after: null, ...t }) as PlanTrack;
const release = (id: string) => ({ id }) as PlanRelease;
const plan = (checks: PlanCheck[], tracks = [track(0), track(1)], releases = [release("A"), release("B")]) => ({ checks, tracks, releases });

test("each check goes in one place: its track, its release, or above the recording", () => {
  const hum = check({ id: "hum", kind: "hum" }), long = check({ id: "long", kind: "cut_off", track: 1 });
  const genre = check({ id: "genre", kind: "release", release: "B", about: "genre" });
  expect(placeChecks(plan([hum, long, genre]))).toEqual({ whole: [hum], releases: { B: [genre] }, tracks: { 1: [long] } });
});

test("a release's check that names none is the only release's, if there's one", () => {
  const cover = check({ kind: "art" });
  expect(placeChecks(plan([cover], undefined, [release("A")])).releases).toEqual({ A: [cover] });
  expect(placeChecks(plan([cover])).whole).toEqual([cover]);
});

test("a track change is on the track before it, or on the one after when that's left out", () => {
  const change = check({ kind: "split", track: 0 });
  expect(placeChecks(plan([change])).tracks).toEqual({ 0: [change] });
  expect(placeChecks(plan([change], [track(0, { make: false }), track(1)])).tracks).toEqual({ 1: [change] });
  expect(edgeOf(change, track(0))).toBe("end");
  expect(edgeOf(change, track(1))).toBe("start");
});

test("which close-up a check marks", () => {
  expect(edgeOf(check({ kind: "cut_off", track: 0 }), track(0))).toBe("end");
  expect(edgeOf(check({ kind: "not_found", track: 0 }), track(0))).toBe("start");
  expect(edgeOf(check({ kind: "clipping", track: 0, at: 87 }), track(0))).toBe("end");
  expect(edgeOf(check({ kind: "clipping", track: 0, at: 3 }), track(0))).toBe("start");
  expect(edgeOf(check({ kind: "clipping", track: 0, at: 45 }), track(0))).toBe(null);
  expect(edgeOf(check({ kind: "loudness", track: 0 }), track(0))).toBe(null);
});

test("a row says what's wrong without the title it has already, or the full stop of a sentence", () => {
  const tracks = [track(0, { title: "Gaze" })];
  const saying = (text: string, c: Partial<PlanCheck> = {}) => said(check({ text, track: 0, ...c }), tracks);
  expect(saying("“Gaze”: 53 s longer than the release.")).toBe("53 s longer than the release");
  expect(saying("“Gaze” reached the cap. Fine to leave.")).toBe("Reached the cap. Fine to leave.");
  expect(saying("“Gaze”: stops abruptly, 7 s shorter than the release.")).toBe("Stops abruptly, 7 s shorter than the release");
  expect(said(check({ text: "A mains hum at 50 Hz." }), tracks)).toBe("A mains hum at 50 Hz");
});

test("a track change says why it's doubted", () => {
  const split_after = { reasons: ["no clear gap here", "the next track's preview is close"] } as PlanTrack["split_after"];
  expect(said(check({ kind: "split", track: 0, text: "Not sure." }), [track(0, { split_after })]))
    .toBe("No clear gap here; the next track's preview is close");
  expect(said(check({ kind: "split", track: 0, text: "Not sure." }), [track(0)])).toBe("Not sure");
});

test("short of room, a length difference leaves out what it's against", () => {
  expect(inShort("53 s longer than the release")).toEqual(["53 s longer", " than the release"]);
  expect(inShort("Stops abruptly, so check it isn't cut off")).toEqual(["Stops abruptly, so check it isn't cut off", ""]);
});

test("what's heard to be fine looks right; the rest is dismissed", () => {
  expect(["split", "cut_off", "not_found", "preview"].map((k) => dismissWord(k as PlanCheck["kind"]))).toEqual(Array(4).fill("Looks right"));
  expect(["hum", "clipping", "release"].map((k) => dismissWord(k as PlanCheck["kind"]))).toEqual(Array(3).fill("Dismiss"));
});

test("what's left to check", () => {
  expect([toCheckText(0), toCheckText(1), toCheckText(12)]).toEqual(["Nothing left to check", "1 to check", "12 to check"]);
});

test("what went through unchecked, a sentence each, as its row says it", () => {
  const tracks = [track(0, { position: "B1", title: "Quiet Hours" }), track(1, { position: "", title: "Gaze" }), track(2, { make: false })];
  const things = (...checks: PlanCheck[]) => unchecked(plan(checks, tracks, [release("A")]));
  expect(things(check({ kind: "release", about: "genre", text: "No genre for TEST EP: set one under Edit release info, or add a Genre: line." }))).toEqual(["No genre."]);
  expect(things(check({ kind: "art", text: "No cover found for TEST EP: choose one under Edit release info." }))).toEqual(["No cover."]);
  expect(things(check({ kind: "hum", text: "There's a 50.1 Hz hum. Check the ground wire." }))).toEqual(["There's a 50.1 Hz hum."]);
  expect(things(check({ kind: "cut_off", track: 0, text: "“Quiet Hours”: 53 s longer than the release." }))).toEqual(["B1 is 53 s longer than the release."]);
  expect(things(check({ kind: "limit_cap", track: 1, text: "“Gaze” reached the cap." }))).toEqual(["“Gaze” reached the cap."]);
  expect(things(check({ kind: "cut_off", track: 0, text: "“Quiet Hours”: It stops without fading out." }))).toEqual(["B1: it stops without fading out."]);
  expect(things(check({ kind: "split", track: 0, text: "Check the change…" }))[0]).toMatch(/^B1: /);
  expect(things(check({ kind: "cut_off", track: 2, text: "“T3”: 53 s longer than the release." }))).toEqual([]);           // not made
  // A track change before a track left out is about where the next one starts; with neither made, it's about nothing.
  expect(things(check({ kind: "split", track: 2 }))).toEqual([]);
});

test("they go on a line, three at most", () => {
  expect(uncheckedText(["No genre."])).toBe("No genre.");
  expect(uncheckedText(["A.", "B.", "C."])).toBe("A. B. C.");
  expect(uncheckedText(["A.", "B.", "C.", "D.", "E."])).toBe("A. B. C. And 2 more.");
});
