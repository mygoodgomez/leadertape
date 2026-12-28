// What a rip's files will be, in a few words.

import type { Format, OutputSettings } from "./api";

export const FORMAT_NAMES: Record<Format, string> = { aiff: "AIFF", wav: "WAV", flac: "FLAC", alac: "ALAC", mp3: "MP3" };

/** The sample rate the lossless files will have, for a recording at `recorded` Hz: `lossless_rate` in the engine's
 * output.py, whose words "Up to 48 kHz" don't say which. */
export function losslessRate(rate: OutputSettings["rate"], recorded: number): number {
  if (rate === "source" || (rate === "max48" && recorded <= 48_000)) return recorded;
  if (rate === "max48") return recorded % 11_025 === 0 ? 44_100 : 48_000;
  return Number(rate);
}

/** What a rip makes, in the line at the foot of its inspector: with "+ cue sheet" and "+ one file" at its end when they're
 * made too. */
export function outputText(out: OutputSettings, recorded: number): string {
  return makesText(out, recorded) + (out.archive ? " + cue sheet" : "") + (out.one_file ? " + one file" : "");
}

/** That the tracks left out are in the whole rip as one file all the same: “Second” stays in it, … ("" for none). */
export function stayIn(titles: string[]): string {
  if (!titles.length) return "";
  const names = titles.map((t) => `“${t}”`);
  const list = names.length > 1 ? `${names.slice(0, -1).join(", ")} and ${names.at(-1)}` : names[0];
  return names.length > 1 ? `${list} are left out, but stay in it: they're between tracks that aren't.`
    : `${list} is left out, but stays in it: it's between two that aren't.`;
}

/** Whether a rip's output is what new rips get. The volume is the cleanup's, so it doesn't count. */
export function sameOutput(a: OutputSettings, b: OutputSettings): boolean {
  return JSON.stringify({ ...a, level: "" }) === JSON.stringify({ ...b, level: "" });
}

/** "MP3 · 320 kbps", "MP3 · V0", "AIFF · 24-bit · 48 kHz", and with several formats their names alone, "AIFF + MP3". */
export function makesText(out: Pick<OutputSettings, "formats" | "mp3" | "bits" | "rate">, recorded: number): string {
  if (out.formats.length !== 1) return out.formats.map((f) => FORMAT_NAMES[f]).join(" + ");
  const [format] = out.formats;
  if (format === "mp3") return `MP3 · ${out.mp3 === "v0" ? "V0" : `${out.mp3} kbps`}`;
  return `${FORMAT_NAMES[format]} · ${out.bits}-bit · ${losslessRate(out.rate, recorded) / 1000} kHz`;
}
