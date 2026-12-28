import { expect, test, vi } from "vitest";
import type { Plan, PlanTrack } from "./api";
import { artistsDiffer, countsText, filesText, headingOver, releaseEnd, trackNumber, wellOff, whichItems } from "./tracks";

const plan = (tracks: Partial<PlanTrack>[], releases = [{ id: "A", artist: "Halden Ross" }]) =>
  ({ tracks: tracks.map((t) => ({ release: "A", artist: "Halden Ross", make: true, ...t })), releases }) as unknown as Plan;

test("the Artist column is there only when a track's artist isn't its release's", () => {
  expect(artistsDiffer(plan([{}, {}]))).toBe(false);
  expect(artistsDiffer(plan([{}, { artist: "Ines Orrin" }]))).toBe(true);
  // Two releases by two artists: each track is by its own release's, so there's nothing to say.
  const two = [{ id: "A", artist: "Halden Ross" }, { id: "B", artist: "Ines Orrin" }];
  expect(artistsDiffer(plan([{}, { release: "B", artist: "Ines Orrin" }], two))).toBe(false);
});

test("a release has one heading, and is named again where its tracks go on after another's", () => {
  const over = (...of: string[]) => of.map((_, i) => headingOver(of.map((r) => ({ release: r })), i) ?? "");
  expect(over("A", "A", "A")).toEqual(["heading", "", ""]);
  expect(over("A", "A", "B", "B")).toEqual(["heading", "", "heading", ""]);
  expect(over("A", "B", "A", "A", "C", "B")).toEqual(["heading", "heading", "again", "", "heading", "again"]);
});

test("how many tracks there are, and how many are left out", () => {
  expect(countsText(plan([{}]))).toBe("1 track");
  expect(countsText(plan([{}, {}, { make: false }]))).toBe("3 tracks · 1 left out");
  expect(countsText(plan([{}, {}], [{ id: "A", artist: "" }, { id: "B", artist: "" }]))).toBe("2 releases · 2 tracks");
});

test.each([
  [[true, true, true, true], 1, "MP3s", "4 MP3s"],
  [[true, false, true, true], 1, "MP3s", "3 MP3s"],
  [[true, false], 1, "MP3s", "1 MP3"],
  [[true], 1, "ALAC files", "1 ALAC file"],
  [[true, true], 2, "files", "4 files"],
  [[false], 1, "MP3s", "0 MP3s"],
] as const)("what the button makes: %j in %d formats of %s is %s", (make, formats, word, says) => {
  expect(filesText(make.map((m) => ({ make: m })), formats, word)).toBe(says);
});

test("a track goes by its place on the record, then its number, then where it is in the recording", () => {
  const of = (t: object) => trackNumber({ position: "", number: null, called: "3", ...t } as unknown as PlanTrack);
  expect([of({ position: "A1", number: 1 }), of({ number: 7 }), of({})]).toEqual(["A1", 7, "3"]);
});

test("a track more than six seconds longer or shorter than the release says is well off it", () => {
  expect([6.1, -6.1, 53].every(wellOff)).toBe(true);
  expect([0, 6, -6, null].some(wellOff)).toBe(false);          // null: the release doesn't say how long it is
});

test("where the release has a track end, which its corrected speed moves with it", () => {
  const t = { starts_at: 100, ends_at: 200, length: 100, vs_release: 20 };
  expect(releaseEnd(t)).toBe(180);
  expect(releaseEnd({ ...t, length: 50, vs_release: 10 })).toBe(180);      // played at half its speed
  expect(releaseEnd({ ...t, vs_release: null })).toBe(null);
});

test("which of the release's tracks a track is: a tick on the one it is, and picking that one changes nothing", () => {
  const pick = vi.fn();
  const tracks = [{ position: "A1", number: 1, title: "First", length: 35 }, { position: "", number: 2, title: "Second", length: null },
    { position: "", number: 0, title: "Third", length: null }];
  const items = whichItems(tracks, 1, pick);
  expect(items.map((i) => i.label)).toEqual(["A1 First", "2 Second", "Third", "Not on the release"]);
  expect(items.map((i) => "now" in i && i.now)).toEqual([false, true, false, false]);
  expect(items.map((i) => !!i.apart)).toEqual([false, false, false, true]);
  items.forEach((i) => i.run());
  expect(pick.mock.calls).toEqual([[0], [2], [null]]);
  expect(whichItems(tracks, null, pick).map((i) => "now" in i && i.now)).toEqual([false, false, false, true]);
});
