import { expect, test } from "vitest";
import type { PlanTrack } from "./api";
import { closeUp, edgesOf, endingView, hearing, step } from "./edges";
import type { EdgeRef } from "./Waveform";

const tracks = [0, 1, 2].map((index) => ({ index })) as PlanTrack[];

test("K goes through every start and end in order, and stops at the last; J comes back", () => {
  const go = (by: 1 | -1) => {
    const seen: EdgeRef[] = [];
    for (let at = by === 1 ? null : { track: 2, edge: "end" } as EdgeRef | null, i = 0; i < 8; i++) seen.push(at = step(at, 3, by)!);
    return seen;
  };
  const all = edgesOf(tracks);
  expect(all).toHaveLength(6);
  expect(go(1)).toEqual([...all, all[5], all[5]]);
  expect(go(-1)).toEqual([...all.slice(0, 5).reverse(), all[0], all[0], all[0]]);
});

test("with none selected both start at the first, and with no tracks there's nowhere to go", () => {
  expect(step(null, 3, -1)).toEqual({ track: 0, edge: "start" });
  expect(step(null, 0, 1)).toBe(null);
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
