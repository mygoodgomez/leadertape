import { describe, expect, it } from "vitest";
import type { CleanSettings, CleanupLevel, Plan } from "./api";
import { asItWas, atLevel, levelNow, levelText, takesOut } from "./levels";

const LEVELS: CleanupLevel[] = [
  { level: "none", derumble: false, declick: null, decrackle: null, dehiss: null },
  { level: "light", derumble: true, declick: "gentle", decrackle: null, dehiss: null },
  { level: "standard", derumble: true, declick: "normal", decrackle: null, dehiss: null },
  { level: "heavy", derumble: true, declick: "normal", decrackle: "gentle", dehiss: 6 },
];
const OFF: CleanSettings = { derumble: false, declick: null, decrackle: null, dehiss: null, mono_bass: null, tracks: null };

describe("the cleanup's levels", () => {
  it("is at the level whose settings it has", () => {
    for (const l of LEVELS) expect(levelNow(atLevel(OFF, l), LEVELS)).toBe(l.level);
  });
  it("is at none once one setting is changed, and at it again once that's put back", () => {
    const normal = atLevel(OFF, LEVELS[2]);
    for (const change of [{ declick: "strong" }, { declick: "marked" }, { decrackle: "gentle" }, { dehiss: 4 }, { derumble: false }] as Partial<CleanSettings>[]) {
      expect(levelNow({ ...normal, ...change }, LEVELS)).toBeNull();
    }
    expect(levelNow({ ...normal, declick: "normal" }, LEVELS)).toBe("standard");
  });
  it("leaves mono bass, and which tracks are cleaned, as they were", () => {
    const own = { ...OFF, mono_bass: 100, tracks: [2] };
    expect(atLevel(own, LEVELS[3])).toEqual({ derumble: true, declick: "normal", decrackle: "gentle", dehiss: 6, mono_bass: 100, tracks: [2] });
    expect(levelNow(own, LEVELS)).toBe("none");
  });
  it("lists what a level takes out, with the rumble filter as it's set beside it", () => {
    expect(takesOut("none", null)).toEqual(["Nothing taken out"]);
    expect(takesOut("light", null)).toEqual(["Loud clicks", "Rumble"]);
    expect(takesOut("standard", null)).toEqual(["Clicks", "Rumble"]);
    expect(takesOut("heavy", null)).toEqual(["Clicks", "Rumble", "Some crackle", "Some hiss"]);
    expect(takesOut("standard", false)).toEqual(["Clicks"]);
    expect(takesOut("none", true)).toEqual(["Rumble"]);
    expect(takesOut("none", false)).toEqual(["Nothing taken out"]);
  });
  it("says what the level does, or only that it's your own", () => {
    expect(levelText("standard")).toBe("Clicks and turntable rumble.");
    expect(levelText(null)).toBe("Your own mix.");
  });
});

const NOW = { derumble: true, declick: "normal", decrackle: null, dehiss: null, mono_bass: 100, tracks: [1, 2] };
const OUTPUT = { formats: ["mp3"], level: "peak" };
const plan = (loud: object | null = null) =>
  ({ settings: { clean: NOW, loud, output: OUTPUT, wow: { on: true }, speed: { on: false } } }) as unknown as Plan;

describe("asItWas: the edit that undoes one from the cleanup box", () => {
  it("sets back only what the edit sets", () => {
    expect(asItWas(plan(), { cleanup: { ...NOW, declick: "strong" } } as never)).toEqual({ cleanup: NOW });
    expect(asItWas(plan(), { wow: false })).toEqual({ wow: true });
    expect(asItWas(plan(), { speed: true })).toEqual({ speed: false });
  });
  it("puts the volume back, to and from Loudness", () => {
    expect(asItWas(plan(), { loud: { target_lufs: -9.5, max_gr_db: 4 } })).toEqual({ loud: null });
    expect(asItWas(plan({ target_lufs: -11, max_gr_db: 2, more: 1 }), { loud: null, output: { ...OUTPUT, level: "as-recorded" } } as never))
      .toEqual({ loud: { target_lufs: -11, max_gr_db: 2 }, output: OUTPUT });
  });
});
