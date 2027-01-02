import { expect, test } from "vitest";
import { checkKey, microphoneRefusal, stoppedAtOnce } from "./listening";

test("only a refusal stops the meter and Record, leaving the first question and the browser alone", () => {
  expect(microphoneRefusal(null)).toBeNull();
  expect(microphoneRefusal("unasked")).toBeNull();
  expect(microphoneRefusal("allowed")).toBeNull();
  for (const reason of ["denied", "restricted", "reopen"] as const) {
    expect(microphoneRefusal(reason)).toBe(reason);
  }
});

test("keeping the default input leaves the check alone, changing the interface or inputs starts another", () => {
  const dev = { name: "Test input", hostapi: "Test" };
  const implicit = { device: null, hostapi: null, first: 1 };
  const kept = { device: dev.name, hostapi: dev.hostapi, first: 1 };
  const key = checkKey(dev, implicit);
  expect(checkKey(dev, kept)).toBe(key);
  expect(checkKey({ ...dev, name: "Other" }, implicit)).not.toBe(key);
  expect(checkKey({ ...dev, hostapi: "Other" }, implicit)).not.toBe(key);
  expect(checkKey(dev, { ...kept, first: 3 })).not.toBe(key);
});

const error = "The interface, “Test input”, stopped at 0:00: was it unplugged or switched off, or did the Mac go to sleep?";

test("a check that stopped by itself with next to nothing heard did so at once", () => {
  expect(stoppedAtOnce({ error, seconds: 0 })).toBe(true);
  expect(stoppedAtOnce({ error, seconds: 4.9 })).toBe(true);
});

test("one that had listened a while didn't, nor one that stopped when it was asked to", () => {
  expect(stoppedAtOnce({ error, seconds: 5 })).toBe(false);
  expect(stoppedAtOnce({ error: null, seconds: 0 })).toBe(false);
});
