// What a rip makes: the formats, their bit depth and sample rate, the cue sheet, the whole rip as one file too, and what the files and folders
// are called (NameFields.tsx): for new rips in Settings (its Files & Output pane), and for each rip in its review's inspector.
// The level is set with the cleanup, in Settings and in each rip's Cleanup.

import { useEffect, useState } from "react";
import { api, problem, type Format, type OutputSettings, type Plan, type PlanOneFile } from "./api";
import { pathText } from "./format";
import { FORMAT_NAMES, outputText, sameOutput, stayIn } from "./makes";
import { Names } from "./NameFields";
import { Select } from "./Select";
import { BRACKETED, Brackets, cx, help, Icon, Row, Segmented, Switch, Tip, Warn } from "./ui";

// As output.FORMATS has them, with what the page says about each.
const FORMATS: { value: Format; label: string; lossless: boolean; hint: string }[] = [
  { value: "aiff", label: FORMAT_NAMES.aiff, lossless: true, hint: "Lossless. rekordbox, Serato and Traktor all read its tags and cover: the obvious lossless choice for DJs on a Mac." },
  { value: "wav", label: FORMAT_NAMES.wav, lossless: true, hint: "Lossless. Apps read WAV tags inconsistently: AIFF holds the same audio with tags every DJ app reads." },
  { value: "flac", label: FORMAT_NAMES.flac, lossless: true, hint: "The smallest lossless file. Music.app doesn't import it." },
  { value: "alac", label: FORMAT_NAMES.alac, lossless: true, hint: "Apple Lossless (.m4a): lossless that Music.app and iPhones play." },
  { value: "mp3", label: FORMAT_NAMES.mp3, lossless: false, hint: "Plays everywhere. At most 48 kHz." },
];

/** A rip's output, at the foot of its review's inspector, level with the action bar: one line that says what's made, with
 * a small square when that isn't what new rips get. Pressed, its fields come up over the cleanup, and Escape or another
 * press folds them. It's folded each time a review opens. */
export function OutputFoot({ plan, onChange, onError }: {
  plan: Plan; onChange: (next: OutputSettings) => Promise<boolean>; onError: (message: string) => void;
}) {
  const out = plan.settings.output;
  const [open, setOpen] = useState(false);
  const [names, setNames] = useState(false);
  // New rips' output, from Settings: to say when this rip's isn't that, to go back to it, and to change it. The volume
  // is the cleanup's (it's set there), so it stays as it is.
  const [defaults, setDefaults] = useState<OutputSettings | null>(null);
  const [given, setGiven] = useState<OutputSettings | null>(null);       // what new rips were just told to get from here
  useEffect(() => {
    api.settings().then((s) => setDefaults(s.output)).catch(() => {});
  }, []);
  const changed = !!defaults && !sameOutput(out, defaults);
  const text = outputText(out, plan.sample_rate);
  const useForNew = () => api.settings()
    .then((s) => api.saveSettings({ output: { ...out, level: s.output.level } }))
    .then((s) => { setDefaults(s.output); setGiven(s.output); })
    .catch((e) => { const said = problem(e); if (said) onError(said); });

  useEffect(() => {
    if (!open) return;
    // (An Escape a list or a field here has used isn't this one's.)
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !e.defaultPrevented && !(e.target as Element | null)?.closest?.("input, [role=listbox]")) setOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  return (
    <div id="output" className="border-t border-ink bg-panel">
      {open && (
        <div id="output-fields" className="max-h-[calc(100vh-180px)] overflow-y-auto border-b border-line px-4 pt-3 pb-3">
          <OutputLines value={out} onChange={onChange} whole={plan.one_file} />
          <div className="mt-3 text-sm">
            <button type="button" className={cx(BRACKETED, "-ml-1.5 px-1.5")} aria-expanded={names} onClick={() => setNames(!names)}>
              <Brackets>{names ? "Done" : "Names and folder"}</Brackets>
            </button>
          </div>
          <div className="mt-2">
            {names ? <Names value={out} onChange={onChange} stacked made={plan.first_file} />
              : plan.first_file && <p className="text-xs break-words text-mute">First file: <span {...help(plan.first_file)}><Where path={plan.first_file} /></span></p>}
          </div>
          {changed && (
            <div className="-mx-1.5 mt-3 flex flex-wrap gap-x-1.5 gap-y-1 text-sm">
              <button type="button" className={cx(BRACKETED, "px-1.5")} onClick={useForNew}
                {...help("New rips get this output too, from now on. Change it back in Settings › Files & Output: ⌘Z doesn't.")}>
                <Brackets>Use for new rips</Brackets>
              </button>
              <button type="button" className={cx(BRACKETED, "px-1.5")} onClick={() => onChange({ ...defaults, level: out.level })}
                {...help("The output new rips get, as set in Settings")}>
                <Brackets>Back to the defaults</Brackets>
              </button>
            </div>
          )}
          {given && !changed && sameOutput(given, out) && (
            <p role="status" className="mt-3 text-xs text-mute">New rips get this too. Settings › Files &amp; Output has it.</p>
          )}
        </div>
      )}
      <button type="button" aria-expanded={open} aria-controls={open ? "output-fields" : undefined} onClick={() => setOpen(!open)}
        className="flex min-h-[52px] w-full items-center gap-3 px-4 text-left hover:bg-hover">
        <span className="caps mr-auto text-mute">Output</span>
        {/* (On two lines when there's a cue sheet or one file too, which still fits the bar.) */}
        <span className="line-clamp-2 min-w-0 text-right text-sm font-medium text-balance" {...help(out.archive || out.one_file || out.formats.length > 1 ? text : undefined)}>{text}</span>
        {changed && <span role="img" aria-label="Changed for this rip" {...help("Changed for this rip", true)} aria-description={undefined}
          className="size-[7px] shrink-0 bg-accent" />}
        <Icon name="chevron" className={cx("size-4 shrink-0", !open && "rotate-180")} />
      </button>
    </div>
  );
}

/** Where a file goes, its own name in ink. */
function Where({ path }: { path: string }) {
  const parts = pathText(path).split(" › "), name = parts.pop();
  return <>{parts.map((part) => `${part} › `).join("")}<span className="text-ink">{name}</span></>;
}

const FORMAT_TIP = "Hover over each for what it's good for.";
const WAV_WARNING = "Apps read WAV tags inconsistently, so some may show no title or cover. AIFF holds the same audio with tags every DJ app reads.";
const MP3_TIP = "320 kbps is the most an MP3 can have, at a constant rate; 256 and 192 kbps are constant too, and smaller (192 is about 60% of 320's size). V0 is the best variable rate: as good to most ears, and smaller than 320.";
const MP3_OPTIONS: { value: OutputSettings["mp3"]; label: string }[] = [
  { value: "320", label: "320 kbps" }, { value: "256", label: "256 kbps" }, { value: "192", label: "192 kbps" }, { value: "v0", label: "V0" },
];
const BITS_TIP = "24-bit keeps everything; the record's own noise is far above its last bit. 16-bit is CD quality, dithered.";
const BITS: { value: "16" | "24"; label: string }[] = [{ value: "24", label: "24-bit" }, { value: "16", label: "16-bit" }];
const RATE_TIP = "The sample rate is the recording's, or converted (with soxr); “Up to 48 kHz” takes 88.2 and 176.4 kHz to "
  + "44.1 kHz and 96 and 192 kHz to 48 kHz, by a whole factor, for players that play nothing higher.";
const RATES: { value: OutputSettings["rate"]; label: string }[] = [
  { value: "source", label: "Recording's" }, { value: "44100", label: "44.1 kHz" }, { value: "48000", label: "48 kHz" },
  { value: "max48", label: "Up to 48 kHz" },
];
const ARCHIVE_TIP = "Also writes a cue sheet of the tracks next to the recording, for players and editors that open one, and a file with exactly where each track starts and ends. The recording itself isn't copied or changed.";
const ONE_FILE_TIP = "Also makes the whole rip as one file, cleaned and levelled like the tracks, with each track's start marked in a cue sheet beside it. For a mix, or a side that plays through.";
const ONE_FILE_WHERE = "In the same folder, named after the album, with a cue sheet of the tracks.";
// A line of the inspector: its name, and a pop-up list as wide as the cleanup's.
const LINE = "grid grid-cols-[minmax(0,1fr)_128px] items-center gap-x-3";

const lossless = (value: OutputSettings) => FORMATS.some((f) => f.lossless && value.formats.includes(f.value));

/** The format and what goes with it, a name and a pop-up list a line each: for a rip, in its review's inspector. `whole`: the
 * whole rip as one file, when it's made too, for what there is to say of it. */
function OutputLines({ value, onChange, whole }: {
  value: OutputSettings; onChange: (next: OutputSettings) => void; whole: PlanOneFile | null;
}) {
  const set = (change: Partial<OutputSettings>) => onChange({ ...value, ...change });
  return (
    <div className="space-y-1 text-sm">
      {/* One format from here (a rip saved with several, from the CLI, makes the rest too until it's changed: the line
          at the foot says so). */}
      <div className={LINE}>
        <Tip tip={FORMATS.map((f) => `${f.label}: ${f.hint}`).join(" ")}>Format</Tip>
        <Select label="Format" value={value.formats[0]} options={FORMATS} onChange={(f) => set({ formats: [f] })} />
      </div>
      {value.formats.includes("wav") && <p className="py-1 text-xs text-mute">{WAV_WARNING}</p>}
      {value.formats.includes("mp3") && (
        <div className={LINE}>
          <Tip tip={MP3_TIP}>MP3 quality</Tip>
          <Select label="MP3 quality" value={value.mp3} options={MP3_OPTIONS} onChange={(v) => set({ mp3: v })} />
        </div>
      )}
      {lossless(value) && <>
        <div className={LINE}>
          <Tip tip={BITS_TIP}>Bit depth</Tip>
          <Select label="Bit depth" value={String(value.bits) as "16" | "24"} options={BITS} onChange={(v) => set({ bits: Number(v) as 16 | 24 })} />
        </div>
        <div className={LINE}>
          <Tip tip={RATE_TIP}>Sample rate</Tip>
          <Select label="Sample rate" value={value.rate} options={RATES} onChange={(v) => set({ rate: v })} />
        </div>
      </>}
      <label className="flex min-h-control items-center justify-between gap-3">
        <Tip tip={ARCHIVE_TIP}>Cue sheet</Tip>
        <Switch label="Cue sheet beside the recording" checked={value.archive} onChange={(v) => set({ archive: v })} />
      </label>
      <label className="flex min-h-control items-center justify-between gap-3">
        <Tip tip={ONE_FILE_TIP}>Also as one file</Tip>
        <Switch label="Also make the whole rip as one file" checked={value.one_file} onChange={(v) => set({ one_file: v })} />
      </label>
      {value.one_file && <p className="pb-1 text-xs text-mute">{[ONE_FILE_WHERE, stayIn(whole?.left_in ?? [])].filter(Boolean).join(" ")}</p>}
      {whole?.why_not && <Warn small className="pb-1">{whole.why_not}</Warn>}
    </div>
  );
}

/** The same for new rips, in Settings: a row each, with buttons to choose from. `labels` sizes the column of row names,
 * as the page around it does. */
export function OutputFields({ value, onChange, labels = "gap-y-4 sm:grid-cols-[6.5rem_1fr]" }: {
  value: OutputSettings; onChange: (next: OutputSettings) => void; labels?: string;
}) {
  const set = (change: Partial<OutputSettings>) => onChange({ ...value, ...change });
  return (
    <div className={cx("grid sm:items-center sm:gap-x-2", labels)}>
      {/* One format here (the CLI's --format can make several, each in its own folder). */}
      <Row label="Format" tip={FORMAT_TIP}>
        <Segmented label="Format" value={value.formats[0]} options={FORMATS} onChange={(f) => set({ formats: [f] })} />
      </Row>
      {value.formats.includes("mp3") && (
        <Row label="MP3" tip={MP3_TIP}><Segmented label="MP3 quality" value={value.mp3} options={MP3_OPTIONS} onChange={(v) => set({ mp3: v })} /></Row>
      )}
      {lossless(value) && (
        <Row label="Lossless" tip={BITS_TIP + " " + RATE_TIP}>
          <div className="flex flex-wrap items-center gap-3">
            <Segmented label="Bit depth" value={String(value.bits) as "16" | "24"} options={BITS} onChange={(v) => set({ bits: Number(v) as 16 | 24 })} />
            <Segmented label="Sample rate" value={value.rate} options={RATES} onChange={(v) => set({ rate: v })} />
          </div>
          {value.formats.includes("wav") && <p className="mt-2 max-w-xl text-xs text-mute">{WAV_WARNING}</p>}
        </Row>
      )}
      <Row label="Cue sheet" tip={ARCHIVE_TIP}>
        <label className="flex min-h-control items-center gap-2 text-sm">
          <Switch label="Cue sheet beside the recording" checked={value.archive} onChange={(v) => set({ archive: v })} />
          Write one beside the recording
        </label>
      </Row>
      <Row label="One file" tip={ONE_FILE_TIP}>
        <label className="flex min-h-control items-center gap-2 text-sm">
          <Switch label="Also make the whole rip as one file" checked={value.one_file} onChange={(v) => set({ one_file: v })} />
          Also make the whole rip as one file
        </label>
        {value.one_file && <p className="mt-1 max-w-xl text-xs text-mute">{ONE_FILE_WHERE}</p>}
      </Row>
    </div>
  );
}

/** The level: the peak at −1 dB, as recorded, or towards a loudness target (`loud`, which overrides the
 * output's level when it's set). */
export type LevelChoice = "peak" | "as-recorded" | "loudness";
export function levelOf(loud: unknown, output: OutputSettings): LevelChoice {
  return loud ? "loudness" : output.level;
}
export const LEVEL_OPTIONS: { value: LevelChoice; label: string; hint: string }[] = [
  { value: "peak", label: "Peak −1 dB", hint: "Each track is turned up until its loudest peak is at −1 dB." },
  { value: "as-recorded", label: "As recorded", hint: "No gain: for an archive, or to master elsewhere. A track the EQ or cleanup takes over 0 dB is turned down just enough." },
  { value: "loudness", label: "Loudness", hint: "Each track is raised towards a loudness target, with a limiter on the peaks." },
];
