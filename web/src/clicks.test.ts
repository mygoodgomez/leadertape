import { expect, test } from "vitest";
import { clickCount, stretches } from "./clicks";

test("a track is looked through in even stretches of two minutes at most", () => {
  expect(stretches(10, 100)).toEqual([[10, 100]]);
  expect(stretches(0, 240)).toEqual([[0, 120], [120, 240]]);
  const long = stretches(5, 5 + 367);
  expect(long).toHaveLength(4);
  expect(long[0][0]).toBe(5);
  expect(long.at(-1)![1]).toBe(372);
  expect(long.every(([a, b]) => b - a <= 120)).toBe(true);
});

test("a click marked by hand counts once, and one that wasn't found not at all", () => {
  expect(clickCount([1, 2, 3], [{ found: 2.001 }, { found: 5 }, { found: null }])).toBe(4);
  expect(clickCount([], [])).toBe(0);
});
