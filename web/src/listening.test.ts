import { expect, test } from "vitest";
import { stoppedAtOnce } from "./listening";

const error = "The interface, “Test input”, stopped at 0:00: was it unplugged or switched off, or did the Mac go to sleep?";

test("a check that stopped by itself with next to nothing heard did so at once", () => {
  expect(stoppedAtOnce({ error, seconds: 0 })).toBe(true);
  expect(stoppedAtOnce({ error, seconds: 4.9 })).toBe(true);
});

test("one that had listened a while didn't, nor one that stopped when it was asked to", () => {
  expect(stoppedAtOnce({ error, seconds: 5 })).toBe(false);
  expect(stoppedAtOnce({ error: null, seconds: 0 })).toBe(false);
});
