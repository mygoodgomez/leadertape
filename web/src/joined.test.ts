import { expect, test } from "vitest";
import { bySide, goneOf, joins, movedUp, recordingsSaid, sidesBefore, startsOf, withGone, without } from "./joined";
import type { Job } from "./api";

const recording = (sides = 1, length: number | null = 1200) => ({ sides, length }) as Job["recordings"][number];

test("how many there are, and how long they are together", () => {
  expect(recordingsSaid({ recordings: [recording(), recording()], length: 2772 })).toBe("2 recordings // 46:12");
  expect(recordingsSaid({ recordings: [recording(), recording(), recording()], length: null })).toBe("3 recordings");
});

test("where one ends and the next begins", () => {
  expect(joins([{ at: 0 }])).toEqual([]);
  expect(joins([{ at: 0 }, { at: 1200 }, { at: 2410 }])).toEqual([1200, 2410]);
  expect(startsOf([recording(1, 1200), recording(1, 1210), recording(1, 900)])).toEqual([0, 1200, 2410]);
  expect(startsOf([recording(1, 1200), recording(1, null)])).toBeNull();
});

test("the sides that are recorded already", () => {
  expect(sidesBefore({ recordings: [recording(2)], next_side: false })).toBe(0);
  expect(sidesBefore({ recordings: [recording(), recording(1, null)], next_side: true })).toBe(1);
  expect(sidesBefore({ recordings: [recording(2), recording(), recording(1, null)], next_side: true })).toBe(3);      // (this one isn't in yet)
});

test("another order, and one fewer", () => {
  expect(movedUp(["a", "b", "c"], 2)).toEqual(["a", "c", "b"]);
  expect(movedUp(["a", "b"], 0)).toEqual(["a", "b"]);
  expect(without(["a", "b", "c"], 1)).toEqual(["a", "c"]);
});

test("files dropped together go by their names", () => {
  expect(bySide(["side 10.wav", "Side 2.wav", "side 1.wav"].map((name) => ({ name }))).map((f) => f.name)).toEqual(["side 1.wav", "Side 2.wav", "side 10.wav"]);
});

test("which are missing, one put back and another gone", () => {
  const both = [{ path: "a", missing: false }, { path: "b", missing: true }];
  expect(goneOf(both)).toEqual(["b"]);
  expect(goneOf(withGone(both, ["a"]))).toEqual(["a"]);
  expect(goneOf(withGone(both, []))).toEqual([]);
});
