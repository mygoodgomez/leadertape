import { describe, expect, test } from "vitest";
import { keptWords, toChangeFrom, whyNotAgain, willDo, willFit, wouldKeep } from "./again";
import type { Plan, PlanTrack } from "./api";

const track = (t: Partial<PlanTrack> = {}) => ({ start_set: false, end_set: false, split_off: false, split_after: null, make: true, ...t }) as PlanTrack;
const plan = (...tracks: Partial<PlanTrack>[]) => ({ tracks: [track(), ...tracks.map(track)] }) as Plan;
const release = { artist: "Halden Ross", album: "Night Shift EP", source: "discogs" };

describe("what Change release… opens with", () => {
  test("a search for the release, when it came from a link, or isn't known", () => {
    expect(toChangeFrom("https://www.discogs.com/release/1\n", release)).toBe("Halden Ross Night Shift EP");
    expect(toChangeFrom(null, { ...release, album: "" })).toBe("Halden Ross");
  });
  test("the tracks as they were typed, or the links, when there are several lines", () => {
    expect(toChangeFrom("Halden Ross – Night Shift EP\nA1  Track 1\n", release)).toBe("Halden Ross – Night Shift EP\nA1  Track 1");
  });
  test("a search for the artist and album typed since, for a record that wasn't released", () => {
    expect(toChangeFrom("Lookup: none\nCount: 4\n", { ...release, source: "none" })).toBe("Halden Ross Night Shift EP");
    expect(toChangeFrom("Lookup: none\nCount: 4\n", { artist: "", album: "", source: "none" })).toBe("");
  });
});

describe("what's kept", () => {
  test("each half is said only when there's something of it", () => {
    expect(keptWords({ kept_edges: true, kept_left_out: true })).toBe("the start/end points you set and the tracks you left out");
    expect(keptWords({ kept_edges: true, kept_left_out: false })).toBe("the start/end points you set");
    expect(keptWords({ kept_edges: false, kept_left_out: true })).toBe("the tracks you left out");
    expect(keptWords({ kept_edges: false, kept_left_out: false })).toBe("");
  });
  test("a start, an end, a change moved or a split is a point that was set", () => {
    const edges = (t: Partial<PlanTrack>) => wouldKeep(plan(t)).kept_edges;
    expect(edges({})).toBe(false);
    expect([edges({ start_set: true }), edges({ end_set: true }), edges({ split_off: true })]).toEqual([true, true, true]);
    expect(edges({ split_after: { moved: true } as PlanTrack["split_after"] })).toBe(true);
    expect(wouldKeep(plan({ make: false }))).toEqual({ kept_edges: false, kept_left_out: true });
  });
  test("what the run will do", () => {
    expect(willDo({ kept_edges: true, kept_left_out: false }, "https://www.discogs.com/release/1"))
      .toBe("will work the tracks out for this pressing. It will keep the start/end points you set.");
    const nothing = { kept_edges: false, kept_left_out: false };
    expect(willDo(nothing, "Halden Ross – Night Shift EP\nA1  Track 1")).toBe("will work the tracks out for this release info.");
    expect(willDo({ ...nothing, kept_edges: true }, "Lookup: none\nCount: 5")).toBe("will look for 5 tracks. It will keep the start/end points you set.");
    expect(willDo(nothing, "Lookup: none")).toBe("will work out how many tracks there are from the gaps.");
  });
});

test("what the run will do once the recordings have changed", () => {
  const nothing = { kept_edges: false, kept_left_out: false };
  expect(willFit({ ...nothing, kept_edges: true }, 2, "https://www.discogs.com/release/1"))
    .toBe("will fit the release across the 2 recordings, in order. It will keep the start/end points you set.");
  expect(willFit(nothing, 1, "Halden Ross – Night Shift EP\nA1  Track 1")).toBe("will fit the release to the recording.");
  expect(willFit(nothing, 3, "Lookup: none\nCount: 5")).toBe("will look for the tracks on the 3 recordings, in order.");
});

test("why the tracks can't be ID'd again", () => {
  const job = { missing: false, not_allowed: null }, fit = (state: "checking" | "fits" | "misfit" | "kept", speed = false) => ({ state, speed });
  expect(whyNotAgain(job, null, true)).toBeNull();
  expect([whyNotAgain(job, fit("fits"), true), whyNotAgain(job, fit("kept"), true)]).toEqual([null, null]);
  expect([whyNotAgain(job, null, false), whyNotAgain(job, fit("checking"), true)]).toEqual(["", ""]);
  expect(whyNotAgain(job, fit("misfit"), true)).toBe("Pick one that fits, or keep this one.");
  expect(whyNotAgain(job, fit("misfit", true), true)).toBe("Record it again at the right speed, or keep this one.");
  expect(whyNotAgain({ ...job, missing: true }, fit("fits"), true)).toBe("The recording can't be read, so its tracks can't be ID'd again.");
});
