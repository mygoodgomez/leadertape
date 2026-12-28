// What a new rip will make: as Settings says, but for what's chosen for it on New rip. The words of each choice, and what
// goes to the engine with Record or a file.

import type { AppSettings, Format, OutputSettings, Preset, RecordStart } from "./api";
import { LEVEL_NAMES, levelText } from "./levels";
import { FORMAT_NAMES } from "./makes";

export type Volume = OutputSettings["level"] | "loudness";

/** What a rip makes, as Record and a file both give it (schemas.RipChoices). */
export type RipChoices = Pick<RecordStart, "clean" | "derumble" | "mono_bass" | "loud" | "loud_target" | "loud_max_gr_db" | "output">;

/** What was chosen for this rip; what's left out is as Settings says. */
export interface Chosen { format?: Format; clean?: Preset; volume?: Volume }

type Shown<T> = { value: T | "own"; label: string; does: string }[];

const FORMAT_DOES: Record<Format, string> = {
  mp3: "Plays everywhere.",
  aiff: "Lossless, with tags every DJ app reads.",
  wav: "Lossless. Some apps don't read its tags.",
  flac: "Lossless, and the smallest. Music.app doesn't import it.",
  alac: "Lossless, for Music.app and iPhones.",
};
const FORMATS: Format[] = ["mp3", "aiff", "wav", "flac", "alac"];
const LEVELS: Preset[] = ["none", "light", "standard", "heavy"];

/** "MP3, 320 kbps", "AIFF, 24-bit", and with several formats their names alone, "AIFF + MP3". */
export function formatText(output: Pick<OutputSettings, "formats" | "mp3" | "bits">): string {
  if (output.formats.length !== 1) return output.formats.map((f) => FORMAT_NAMES[f]).join(" + ");
  const [format] = output.formats;
  if (format === "mp3") return `MP3, ${output.mp3 === "v0" ? "V0" : `${output.mp3} kbps`}`;
  return `${FORMAT_NAMES[format]}, ${output.bits}-bit`;
}

/** Settings' cleanup, or "own" when its rumble filter isn't as its level has it. */
function levelOf(s: AppSettings): Preset | "own" {
  return s.derumble === null || s.derumble === (s.clean !== "none") ? s.clean : "own";
}

/** Settings' format, or "own" when it makes several. */
function formatOf(s: AppSettings): Format | "own" {
  return s.output.formats.length === 1 ? s.output.formats[0] : "own";
}

/** Settings' volume: the loudness target when it's on, and otherwise the output's level. */
function volumeOf(s: AppSettings): Volume {
  return s.loud ? "loudness" : s.output.level;
}

const AS_SETTINGS = "As Settings has it.";

/** The formats there are, each as it would be made, and first what Settings makes when that's none of them. */
export function formats(s: AppSettings): Shown<Format> {
  return [
    ...(formatOf(s) === "own" ? [{ value: "own" as const, label: formatText(s.output), does: AS_SETTINGS }] : []),
    ...FORMATS.map((f) => ({ value: f, label: formatText({ ...s.output, formats: [f] }), does: FORMAT_DOES[f] })),
  ];
}

/** The cleanup's levels, and first Settings' own mix when it isn't one of them. */
export function cleanups(s: AppSettings): Shown<Preset> {
  return [
    ...(levelOf(s) === "own" ? [{ value: "own" as const, label: `${LEVEL_NAMES[s.clean]}, rumble filter ${s.derumble ? "on" : "off"}`, does: AS_SETTINGS }] : []),
    ...LEVELS.map((l) => ({ value: l, label: LEVEL_NAMES[l], does: levelText(l) })),
  ];
}

export function volumes(s: AppSettings): { value: Volume; label: string; does: string }[] {
  const target = `${String(s.loud_target).replace("-", "−")} LUFS`;
  return [
    { value: "peak", label: "Peak −1 dB", does: "Each track's loudest peak at −1 dB." },
    { value: "as-recorded", label: "As recorded", does: "No gain, to master elsewhere." },
    { value: "loudness", label: target, does: `As loud as other files, with at most ${s.loud_max_gr_db} dB of limiting.` },
  ];
}

/** What this rip will make: what was chosen for it, and otherwise what Settings says. */
export function willMake(s: AppSettings, chosen: Chosen) {
  return { format: chosen.format ?? formatOf(s), clean: chosen.clean ?? levelOf(s), volume: chosen.volume ?? volumeOf(s) };
}

/** `chosen`, with one choice made. Settings' own value isn't kept as a choice. */
export function choose(s: AppSettings, chosen: Chosen, choice: { [K in keyof Chosen]: Chosen[K] | "own" }): Chosen {
  const all = { ...chosen, ...choice }, asIs = willMake(s, {});
  return Object.fromEntries(Object.entries(all).filter(([key, value]) => value !== asIs[key as keyof Chosen] && value !== "own"));
}

/** What goes to the engine: only what was chosen, so the rest is Settings' as the rip starts. */
export function choices(s: AppSettings, { format, clean, volume }: Chosen): RipChoices {
  return {
    ...(clean && { clean, derumble: null }),                    // (the level's own rumble filter)
    ...(volume && { loud: volume === "loudness" }),
    ...((format || (volume && volume !== "loudness")) && { output: {
      ...s.output,
      ...(format && { formats: [format] }),
      ...(volume && volume !== "loudness" && { level: volume }),
    } }),
  };
}
