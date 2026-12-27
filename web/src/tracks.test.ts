import { expect, test } from "vitest";
import type { Plan, PlanTrack } from "./api";
import { artistsDiffer, countsText, filesText } from "./tracks";

const plan = (tracks: Partial<PlanTrack>[], releases = [{ id: "A", artist: "Halden Ross" }]) =>
  ({ tracks: tracks.map((t) => ({ release: "A", artist: "Halden Ross", make: true, ...t })), releases }) as unknown as Plan;

test("the Artist column is there only when a track's artist isn't its release's", () => {
  expect(artistsDiffer(plan([{}, {}]))).toBe(false);
  expect(artistsDiffer(plan([{}, { artist: "Ines Orrin" }]))).toBe(true);
  // Two releases by two artists: each track is by its own release's, so there's nothing to say.
  const two = [{ id: "A", artist: "Halden Ross" }, { id: "B", artist: "Ines Orrin" }];
  expect(artistsDiffer(plan([{}, { release: "B", artist: "Ines Orrin" }], two))).toBe(false);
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
