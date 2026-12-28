import { expect, test } from "vitest";
import type { OutputSettings } from "./api";
import { losslessRate, makesText, outputText, sameOutput, stayIn } from "./makes";

const out = { formats: ["mp3"], mp3: "320", bits: 24, rate: "max48" } as const satisfies Partial<OutputSettings>;

test.each<[Partial<OutputSettings>, string]>([
  [{}, "MP3 · 320 kbps"],
  [{ mp3: "v0" }, "MP3 · V0"],
  [{ formats: ["aiff"] }, "AIFF · 24-bit · 48 kHz"],
  [{ formats: ["flac"], bits: 16, rate: "44100" }, "FLAC · 16-bit · 44.1 kHz"],
  [{ formats: ["wav"], rate: "source" }, "WAV · 24-bit · 96 kHz"],
  [{ formats: ["aiff", "mp3"] }, "AIFF + MP3"],
])("%o of a 96 kHz recording is %s", (change, said) => {
  expect(makesText({ ...out, ...change }, 96_000)).toBe(said);
});

test.each([
  [44_100, 44_100], [48_000, 48_000], [22_050, 22_050],            // at 48 or under, it stays
  [88_200, 44_100], [176_400, 44_100], [96_000, 48_000], [192_000, 48_000],
])("up to 48 kHz, a recording at %d Hz makes files at %d", (recorded, made) => {
  expect(losslessRate("max48", recorded)).toBe(made);
});

const whole: OutputSettings = { formats: ["mp3"], mp3: "320", bits: 24, rate: "source", archive: false, one_file: false, level: "peak", name: "{artist} - {title}", folder: "{album}" };

test("the line at the foot of the inspector says when there's a cue sheet too, and one file", () => {
  expect(outputText(whole, 48_000)).toBe("MP3 · 320 kbps");
  expect(outputText({ ...whole, archive: true }, 48_000)).toBe("MP3 · 320 kbps + cue sheet");
  expect(outputText({ ...whole, one_file: true }, 48_000)).toBe("MP3 · 320 kbps + one file");
  expect(outputText({ ...whole, archive: true, one_file: true }, 48_000)).toBe("MP3 · 320 kbps + cue sheet + one file");
});

test("a track that's left out and in the one file all the same is named", () => {
  expect(stayIn([])).toBe("");
  expect(stayIn(["Second"])).toBe("“Second” is left out, but stays in it: it's between two that aren't.");
  expect(stayIn(["Second", "Third", "Fourth"])).toBe("“Second”, “Third” and “Fourth” are left out, but stay in it: they're between tracks that aren't.");
});

test("a rip's output is what new rips get, or it isn't: the volume doesn't count", () => {
  expect(sameOutput(whole, { ...whole, level: "as-recorded" })).toBe(true);
  for (const change of [{ archive: true }, { one_file: true }, { mp3: "v0" }, { name: "{title}" }] as Partial<OutputSettings>[]) {
    expect(sameOutput(whole, { ...whole, ...change })).toBe(false);
  }
});
