import { expect, test } from "vitest";
import type { OutputSettings } from "./api";
import { losslessRate, makesText } from "./makes";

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
