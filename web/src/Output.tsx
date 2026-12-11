// What a rip makes: the formats, their bit depth and sample rate, what the files and folders are called, and
// whether the whole recording is kept too: for new rips in Settings, and for each rip in its review's inspector.
// The level is set with the cleanup, in Settings and in each rip's Cleanup.

import { useEffect, useState, type ReactNode } from "react";
import { api, type Format, type NameExampleResult, type OutputSettings, type Plan } from "./api";
import { BRACKETED, Brackets, Group, Label, Row, Segmented, Select, Switch, Tip, cx } from "./ui";

// As output.FORMATS has them, with what the page says about each.
const FORMATS: { value: Format; label: string; lossless: boolean; hint: string }[] = [
  { value: "aiff", label: "AIFF", lossless: true, hint: "Lossless. rekordbox, Serato and Traktor all read its tags and cover: the obvious lossless choice for DJs on a Mac." },
  { value: "wav", label: "WAV", lossless: true, hint: "Lossless. Apps read WAV tags inconsistently: AIFF holds the same audio with tags every DJ app reads." },
  { value: "flac", label: "FLAC", lossless: true, hint: "The smallest lossless file. Music.app doesn't import it." },
  { value: "alac", label: "ALAC", lossless: true, hint: "Apple Lossless (.m4a): lossless that Music.app and iPhones play." },
  { value: "mp3", label: "MP3", lossless: false, hint: "Plays everywhere. At most 48 kHz." },
];
const FIELDS = ["artist", "title", "album", "album_artist", "label", "catno", "year", "genre", "position", "number", "total", "date"];
const FIELDS_TIP = "Fields: " + FIELDS.map((f) => `{${f}}`).join(" ")
  + ". {position} is the side and track (A1), {number} the track number (01), {date} the recording's. A field with no value "
  + "drops out with the separator next to it.";

/** A format's name for people: "AIFF". */
export function formatName(format: Format) {
  return FORMATS.find((f) => f.value === format)!.label;
}

/** A rip's output, in its review's inspector, edited in place: the format and what goes with it, a line each;
 * what that makes; then the file and folder names, what they make of the first track, and the way back to the
 * defaults. */
export function OutputGroup({ plan, onChange }: { plan: Plan; onChange: (next: OutputSettings) => void }) {
  const out = plan.settings.output;
  // New rips' output, from Settings, for "Back to the defaults". The volume is the cleanup's (it's set there),
  // so it stays as it is.
  const [defaults, setDefaults] = useState<OutputSettings | null>(null);
  useEffect(() => {
    api.settings().then((s) => setDefaults(s.output)).catch(() => {});
  }, []);
  const isDefault = !defaults || JSON.stringify({ ...defaults, level: out.level }) === JSON.stringify(out);
  return (
    <Group legend="Output" id="output">
      <OutputFields value={out} onChange={onChange} layout="inspector" made={plan.first_file}
        making={plan.making + (out.archive ? ", and the whole recording as FLAC" : "")}>
        <button type="button" className={cx(BRACKETED, "px-1.5 disabled:text-faint")} disabled={isDefault}
          title="The output new rips get, as set in Settings" onClick={() => defaults && onChange({ ...defaults, level: out.level })}>
          <Brackets>Back to the defaults</Brackets>
        </button>
      </OutputFields>
    </Group>
  );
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
const ARCHIVE_TIP = "Also keeps the whole recording, as FLAC (about half the size), with a cue sheet of the tracks and exactly where each starts and ends. With it, you can delete the original and still split it differently later. The original is never changed.";
const CDJ_TIP = "For DJ players: AIFF, 24-bit, at the recording's rate or, above 48 kHz, 44.1 or 48 kHz. Older players, "
  + "such as the first CDJ-2000, play WAV and AIFF only up to 48 kHz, and not FLAC: check the player's manual.";
// A line of the inspector: its name, and a pop-up list as wide as the cleanup's.
const LINE = "grid grid-cols-[minmax(0,1fr)_8rem] items-center gap-x-3";

/** The formats and the rest, one component in two layouts. `rows`, for new rips in Settings: a row each, with
 * buttons to choose from; `labels` sizes the column of row names, as the page around it does. `inspector`, for a
 * rip in its review's inspector: a name and a pop-up list a line each, then what it all `making`s, the names
 * (with what they `made` of the first track), For CDJs and any other buttons (`children`). */
export function OutputFields({ value, onChange, labels = "sm:grid-cols-[6.5rem_1fr]", layout = "rows", made, making, children }: {
  value: OutputSettings; onChange: (next: OutputSettings) => void; labels?: string;
  layout?: "rows" | "inspector"; made?: string | null; making?: string; children?: ReactNode;
}) {
  const set = (change: Partial<OutputSettings>) => onChange({ ...value, ...change });
  // Bit depth and sample rate are for the lossless formats: any of them, of several.
  const lossless = FORMATS.some((f) => f.lossless && value.formats.includes(f.value));
  const cdj = value.formats.length === 1 && value.formats[0] === "aiff" && value.bits === 24 && value.rate === "max48";
  const inspector = layout === "inspector";
  /** A choice: buttons in a row, or a pop-up list in the inspector. */
  const choice = <T extends string>(label: string, v: T, options: { value: T; label: string; hint?: string }[], on: (v: T) => void) =>
    inspector ? <Select label={label} value={v} options={options} onChange={on} />
      : <Segmented label={label} value={v} options={options} onChange={on} />;
  const format = choice("Format", value.formats[0], FORMATS, (f) => set({ formats: [f] }));
  const mp3 = choice("MP3 quality", value.mp3, MP3_OPTIONS, (v) => set({ mp3: v }));
  const bits = choice("Bit depth", String(value.bits) as "16" | "24", BITS, (v) => set({ bits: Number(v) as 16 | 24 }));
  const rate = choice("Sample rate", value.rate, RATES, (v) => set({ rate: v }));
  const wav = value.formats.includes("wav")
    && <p className={cx("text-xs text-accent-ink", !inspector && "mt-1.5")}>{WAV_WARNING}</p>;
  const forCdjs = (
    <button type="button" className={cx(BRACKETED, inspector ? "px-1.5" : "text-sm", cdj && "text-mute")} disabled={cdj}
      title={CDJ_TIP} onClick={() => set({ formats: ["aiff"], bits: 24, rate: "max48" })}>
      <Brackets>{cdj ? "Set for CDJs" : "For CDJs"}</Brackets>
    </button>
  );

  if (inspector) {
    return (
      <>
        <div className="mt-1 space-y-2.5 text-sm">
          {/* One format from here (a rip saved with several, from the CLI, makes the rest too until it's changed:
              "Makes" says so). */}
          <div className={LINE}>
            <Tip tip={FORMATS.map((f) => `${f.label}: ${f.hint}`).join(" ")}>Format</Tip>
            {format}
          </div>
          {wav}
          {value.formats.includes("mp3") && <div className={LINE}><Tip tip={MP3_TIP}>MP3 quality</Tip>{mp3}</div>}
          {lossless && <>
            <div className={LINE}><Tip tip={BITS_TIP}>Bit depth</Tip>{bits}</div>
            <div className={LINE}><Tip tip={RATE_TIP}>Sample rate</Tip>{rate}</div>
          </>}
          <div>
            <label className="flex items-center justify-between gap-3">
              <Tip tip={ARCHIVE_TIP}>Keep the recording too</Tip>
              <Switch label="Keep the recording too" checked={value.archive} onChange={(v) => set({ archive: v })} />
            </label>
            <p className="mt-1.5 text-xs text-mute">As one FLAC with a cue sheet, next to the files.</p>
          </div>
          {making && <p className="text-xs text-mute">Makes: <span className="text-ink-2">{making}</span></p>}
        </div>
        <div className="mt-4 border-t border-dotted border-line-strong pt-3">
          <Names value={value} onChange={onChange} stacked made={made} />
          <div className="-mx-1.5 mt-3 flex flex-wrap gap-x-1.5 gap-y-1 text-sm">
            {forCdjs}
            {children}
          </div>
        </div>
      </>
    );
  }
  return (
    <div className={cx("grid gap-y-4 sm:items-center sm:gap-x-3", labels)}>
      {/* One format here (the CLI's --format can make several, each in its own folder). */}
      <Row label="Format" tip={FORMAT_TIP}>
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          {format}
          {forCdjs}
        </div>
        {wav}
      </Row>
      {value.formats.includes("mp3") && <Row label="MP3" tip={MP3_TIP}>{mp3}</Row>}
      {lossless && (
        <Row label="Lossless" tip={BITS_TIP + " " + RATE_TIP}>
          <div className="flex flex-wrap items-center gap-3">
            {bits}
            {rate}
          </div>
        </Row>
      )}
      <Names value={value} onChange={onChange} />
      <Row label="Archive" tip={ARCHIVE_TIP}>
        <label className="flex min-h-8 items-center gap-2 text-sm">
          <Switch label="Keep the recording as FLAC" checked={value.archive} onChange={(v) => set({ archive: v })} />
          Keep the whole recording as FLAC, with a cue sheet
        </label>
      </Row>
    </div>
  );
}

/** The file and folder name templates, saved when you leave the field, with an example as you type. */
function Names({ value, onChange, stacked = false, made }: {
  value: OutputSettings; onChange: (next: OutputSettings) => void;
  stacked?: boolean;          // labels over the fields, as in the review's inspector
  made?: string | null;       // what the saved names make of the rip's first track
}) {
  const [name, setName] = useState(value.name);
  const [folder, setFolder] = useState(value.folder);
  const [example, setExample] = useState<NameExampleResult | null>(null);
  useEffect(() => setName(value.name), [value.name]);
  useEffect(() => setFolder(value.folder), [value.folder]);
  const formats = value.formats.join();
  useEffect(() => {
    const t = setTimeout(() => api.nameExample({ ...value, name, folder }).then(setExample).catch(() => {}), 150);
    return () => clearTimeout(t);
  }, [name, folder, formats]); // eslint-disable-line react-hooks/exhaustive-deps
  // Left empty, a name goes back to the default (the server fills it in).
  const commit = () => {
    if (example?.problem) return;
    if (name.trim() !== value.name || folder.trim() !== value.folder) onChange({ ...value, name: name.trim(), folder: folder.trim() });
  };
  if (stacked) {
    const typed = name.trim() !== value.name || folder.trim() !== value.folder;
    return (
      <div className="space-y-3">
        <label className="block">
          <Label className="mb-1.5"><Tip tip={FIELDS_TIP}>File name</Tip></Label>
          <Template label="File name template" value={name} onChange={setName} onCommit={commit} />
        </label>
        <label className="block">
          <Label className="mb-1.5"><Tip tip={FIELDS_TIP + " A / makes subfolders, as in {album_artist}/{album} [{catno}]."}>Folder</Tip></Label>
          <Template label="Folder name template" value={folder} onChange={setFolder} onCommit={commit} />
        </label>
        <p className={cx("text-xs break-words", example?.problem ? "text-accent-ink" : "text-mute")} aria-live="polite">
          {example?.problem || (typed || !made ? example && <>For example: {example.path}</> : <>First file: {made}</>)}
        </p>
      </div>
    );
  }
  return (
    <>
      <Row label="File name" tip={FIELDS_TIP}>
        <Template label="File name template" value={name} onChange={setName} onCommit={commit} />
      </Row>
      <Row label="Folder" tip={FIELDS_TIP + " A / makes subfolders, as in {album_artist}/{album} [{catno}]."}>
        <Template label="Folder name template" value={folder} onChange={setFolder} onCommit={commit} />
        <p className={cx("mt-1.5 text-xs break-all", example?.problem ? "text-accent-ink" : "text-mute")} aria-live="polite"
          title={example?.problem || undefined}>
          {example?.problem || (example && <>For example <span className="font-mono">{example.path}</span></>)}
        </p>
      </Row>
    </>
  );
}

function Template({ label, value, onChange, onCommit }: {
  label: string; value: string; onChange: (v: string) => void; onCommit: () => void;
}) {
  return (
    <input value={value} onChange={(e) => onChange(e.target.value)} onBlur={onCommit} aria-label={label} spellCheck={false}
      onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
      className="h-8 w-full max-w-md border border-ink bg-panel px-2.5 font-mono text-xs focus:bg-paper focus:outline-none" />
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
