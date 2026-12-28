import { describe, expect, test } from "vitest";
import type { AppSettings } from "./api";
import { choices, choose, cleanups, formats, formatText, volumes, willMake } from "./choices";

const OUTPUT = { formats: ["mp3"], mp3: "320", bits: 24, rate: "source", level: "peak", name: "{title}", folder: "{album}", archive: false, one_file: false };
const settings = (over: object = {}, output: object = {}) =>
  ({ clean: "none", derumble: null, mono_bass: null, loud: false, loud_target: -9.5, loud_max_gr_db: 4, ...over, output: { ...OUTPUT, ...output } }) as unknown as AppSettings;

describe("what a new rip will make", () => {
  test("as Settings says, until something's chosen", () => {
    expect(willMake(settings(), {})).toEqual({ format: "mp3", clean: "none", volume: "peak" });
    expect(willMake(settings({ clean: "heavy", loud: true }, { formats: ["aiff"] }), {})).toEqual({ format: "aiff", clean: "heavy", volume: "loudness" });
    expect(willMake(settings(), { format: "wav", volume: "as-recorded" })).toEqual({ format: "wav", clean: "none", volume: "as-recorded" });
  });

  test("Settings' own value, chosen again, is no choice", () => {
    const s = settings({ clean: "light" });
    const once = choose(s, {}, { clean: "heavy" });
    expect(once).toEqual({ clean: "heavy" });
    expect(choose(s, { ...once, format: "wav" }, { clean: "light" })).toEqual({ format: "wav" });
  });

  test("only what was chosen goes with the rip", () => {
    const s = settings({ loud: true }, { name: "{number} {title}" });
    expect(choices(s, {})).toEqual({});
    expect(choices(s, { clean: "standard" })).toEqual({ clean: "standard", derumble: null });
    expect(choices(s, { format: "wav" })).toEqual({ output: { ...OUTPUT, name: "{number} {title}", formats: ["wav"] } });
    expect(choices(s, { volume: "as-recorded" })).toEqual({ loud: false, output: { ...OUTPUT, name: "{number} {title}", level: "as-recorded" } });
    expect(choices(settings(), { volume: "loudness" })).toEqual({ loud: true });
  });

  test("a cleanup of one's own, or several formats, are in the menu as Settings has them", () => {
    const own = settings({ clean: "standard", derumble: false });
    expect(willMake(own, {}).clean).toBe("own");
    expect(cleanups(own)[0]).toEqual({ value: "own", label: "Normal, rumble filter off", does: "As Settings has it." });
    expect(choose(own, { clean: "light" }, { clean: "own" })).toEqual({});
    expect(cleanups(settings({ clean: "standard", derumble: true })).map((c) => c.value)).toEqual(["none", "light", "standard", "heavy"]);
    const both = settings({}, { formats: ["aiff", "mp3"] });
    expect(formats(both)[0]).toMatchObject({ value: "own", label: "AIFF + MP3" });
    expect(formats(settings())).toHaveLength(5);
  });

  test("the words", () => {
    expect(formatText({ formats: ["mp3"], mp3: "320", bits: 24 })).toBe("MP3, 320 kbps");
    expect(formatText({ formats: ["mp3"], mp3: "v0", bits: 24 })).toBe("MP3, V0");
    expect(formatText({ formats: ["aiff"], mp3: "320", bits: 16 })).toBe("AIFF, 16-bit");
    expect(volumes(settings({ loud_target: -8 })).map((v) => v.label)).toEqual(["Peak −1 dB", "As recorded", "−8 LUFS"]);
  });
});
