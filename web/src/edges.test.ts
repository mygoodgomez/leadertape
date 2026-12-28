import { expect, test } from "vitest";
import type { PlanTrack } from "./api";
import { changeAt, closeUp, edgeRange, edgesOf, endingView, hearing, pushed, runs, step, theEdge, withEdgeAt, type EdgeRef } from "./edges";

const tracks = [0, 1, 2].map((index) => ({ index })) as PlanTrack[];

test("K goes through every start and end in order, and stops at the last; J comes back", () => {
  const go = (by: 1 | -1) => {
    const seen: EdgeRef[] = [];
    for (let at = by === 1 ? null : { track: 2, edge: "end" } as EdgeRef | null, i = 0; i < 8; i++) seen.push(at = step(at, tracks, by)!);
    return seen;
  };
  const all = edgesOf(tracks);
  expect(all).toHaveLength(6);
  expect(go(1)).toEqual([...all, all[5], all[5]]);
  expect(go(-1)).toEqual([...all.slice(0, 5).reverse(), all[0], all[0], all[0]]);
});

test("with none selected both start at the first, and with no tracks there's nowhere to go", () => {
  expect(step(null, tracks, -1)).toEqual({ track: 0, edge: "start" });
  expect(step(null, [], 1)).toBe(null);
});

test("a close-up has its edge in the middle, wherever that is", () => {
  expect(closeUp(100)).toEqual({ t0: 95, t1: 105 });
  expect(closeUp(2)).toEqual({ t0: -3, t1: 7 });
});

test("an edge is heard a couple of seconds either side, within the recording", () => {
  expect(hearing(100, 300)).toEqual([98, 102]);
  expect([hearing(1, 300), hearing(299, 300)]).toEqual([[0, 3], [297, 300]]);
});

test("an ending is shown with where the release has it, whichever comes first", () => {
  const { t0, t1 } = endingView(1520, 1467, 1546);
  expect(t0).toBeLessThan(1467);
  expect(t1).toBeGreaterThan(1520);
  expect(t1).toBeLessThanOrEqual(1546);
  expect(endingView(1467, 1520, 1600)).toEqual(endingView(1520, 1467, 1600));
});

// Two tracks with music at 10–100 and 104–200 s, a little kept around each, and between them the split, at 102.
const split = { index: 0 } as PlanTrack["split_after"];
const pair = [
  { index: 0, starts_at: 9.8, ends_at: 100.2, music_start: 10, music_end: 100, min_start: 0, max_end: 102, split_after: split },
  { index: 1, starts_at: 103.8, ends_at: 200.2, music_start: 104, music_end: 200, min_start: 102, max_end: 210, split_after: null },
] as PlanTrack[];

test("one track changes to the next halfway between the two", () => {
  expect(changeAt(pair, 0)).toBe(102);
});

test("a start or end stays a second from the track's other one, and inside the recording", () => {
  expect(edgeRange(pair, 0, "start")).toEqual([0, 99.2]);
  expect(edgeRange(pair, 1, "end")).toEqual([104.8, 210]);
});

test("a start or end can go past the split beside it, as far as leaves the other track a second", () => {
  expect(edgeRange(pair, 0, "end")).toEqual([10.8, 200 - 1.05]);
  expect(edgeRange(pair, 1, "start")).toEqual([10 + 1.05, 199.2]);
});

test("an end put past the split takes it along, and the next track's start too once it's reached", () => {
  expect(pushed(pair, 0, "end", 101)).toBe(null);
  expect(pushed(pair, 0, "end", 103)).toEqual({ split: 0, neighbour: 1, edge: "start", moves: false });
  expect(pushed(pair, 0, "end", 110)).toEqual({ split: 0, neighbour: 1, edge: "start", moves: true });
});

test("a start put before the split takes it along, and the last track's end too once it's reached", () => {
  expect(pushed(pair, 1, "start", 103)).toBe(null);
  expect(pushed(pair, 1, "start", 101)).toEqual({ split: 0, neighbour: 0, edge: "end", moves: false });
  expect(pushed(pair, 1, "start", 90)).toEqual({ split: 0, neighbour: 0, edge: "end", moves: true });
});

test("the first track's start and the last one's end push nothing", () => {
  expect(pushed(pair, 0, "start", 1)).toBe(null);
  expect(pushed(pair, 1, "end", 209)).toBe(null);
});

// The same two with the first running straight into the second, at 102, and a third after them.
const onward = [
  { ...pair[0], ends_at: 102, music_end: 102, runs_on: true }, { ...pair[1], starts_at: 102, music_start: 102 },
  { index: 2, starts_at: 220, ends_at: 300 },
] as PlanTrack[];

test("where one track runs straight into the next is one place, the next one's start, and one stop for J and K", () => {
  expect(theEdge(onward, { track: 0, edge: "end" })).toEqual({ track: 1, edge: "start" });
  expect(theEdge(onward, { track: 1, edge: "end" })).toEqual({ track: 1, edge: "end" });
  expect(edgesOf(onward).map((e) => `${e.track} ${e.edge}`)).toEqual(["0 start", "1 start", "1 end", "2 start", "2 end"]);
  expect(step({ track: 0, edge: "start" }, onward, 1)).toEqual({ track: 1, edge: "start" });
  expect(step({ track: 0, edge: "end" }, onward, 1)).toEqual({ track: 1, edge: "end" });
  expect(step({ track: 1, edge: "start" }, onward, -1)).toEqual({ track: 0, edge: "start" });
  expect(runs(onward).map((r) => r.map((tr) => tr.index))).toEqual([[0, 1], [2]]);
});

test("moving that place moves both, whichever way it goes", () => {
  for (const at of [90, 110]) {
    const [one, two, three] = withEdgeAt(onward, { track: 1, edge: "start" }, at);
    expect([one.ends_at, two.starts_at]).toEqual([at, at]);
    expect(withEdgeAt(onward, { track: 0, edge: "end" }, at)).toEqual([one, two, three]);
  }
  expect(withEdgeAt(pair, { track: 1, edge: "start" }, 105)[0].ends_at).toBe(100.2);
  // Before the split, it takes that along; the first one's end isn't sent too, as it's where the second starts.
  expect(pushed(onward, 1, "start", 90)).toEqual({ split: 0, neighbour: 0, edge: "end", moves: false });
});
