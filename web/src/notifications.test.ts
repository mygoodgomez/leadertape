import { describe, expect, it } from "vitest";
import { allOn, isOn, NOTICES, switchAll, switchOne } from "./notifications";

const all = switchAll(true), none = switchAll(false);

describe("the switch for all notifications", () => {
  it("turns all five on or off", () => {
    expect(all).toEqual({ on: true, review: true, made: true, failed: true, take_stopped: true, take_end: true });
    expect(none).toEqual({ on: false, review: false, made: false, failed: false, take_stopped: false, take_end: false });
    expect([allOn(all), allOn(none)]).toEqual([true, false]);
  });
  it("goes halfway as they change, then off with the last of them, and on with the first", () => {
    let now = all;
    const seen = NOTICES.map(({ kind }) => allOn(now = switchOne(now, kind, false)));
    expect(seen).toEqual(["some", "some", "some", "some", false]);
    expect(now.on).toBe(false);
    now = switchOne(now, "made", true);
    expect([allOn(now), now.on, now.made, now.review]).toEqual(["some", true, true, false]);
  });
  it("is off for settings that had them switched off, whatever was chosen, and one switched on is only that one", () => {
    const before = { ...all, on: false };
    expect(allOn(before)).toBe(false);
    expect(isOn(before, "review")).toBe(false);
    expect(switchOne(before, "failed", true)).toEqual({ ...none, on: true, failed: true });
  });
});
