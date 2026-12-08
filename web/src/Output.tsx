// What a rip makes: the formats, their bit depth and sample rate, what the files and folders are called, and
// whether the whole recording is kept too: for new rips in Settings, and for each rip in its review's Output box.
// The level is set with the cleanup, in Settings and in each rip's Cleanup.

import { useEffect, useState } from "react";
import { api, type Format, type NameExampleResult, type OutputSettings, type Plan } from "./api";
import { BRACKETED, Brackets, Group, Row, Segmented, Switch, cx } from "./ui";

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

/** A rip's output, at the foot of its review: closed, a line saying what's made and the first track's file as
 * it'll be named; open, the fields to change them, for this rip only. */
export function OutputBox({ plan, onChange }: { plan: Plan; onChange: (next: OutputSettings) => void }) {
  const [open, setOpen] = useState(false);
  const out = plan.settings.output;
  return (
    <Group legend="Output" id="output" className="lg:col-span-2">
      <button type="button" aria-expanded={open} aria-controls="output-fields" onClick={() => setOpen(!open)}
        className="group/b mt-1 flex w-full min-w-0 items-start gap-3 text-left">
        <span aria-hidden className="w-2 shrink-0 pt-px text-xs text-mute">{open ? "▾" : "▸"}</span>
        <span className="min-w-0 flex-1">
          <span className="block text-sm">
            {plan.making}{out.archive && <span className="text-mute"> · and the whole recording as FLAC</span>}
          </span>
          {plan.first_file && (
            // Short of room, the folder gives way first, so the file's name stays readable.
            <span className="mt-1 flex min-w-0 text-xs whitespace-nowrap text-mute" title={plan.first_file}>
              <span className="shrink-0 whitespace-pre">First file: </span>
              <span className="min-w-[2ch] truncate">{plan.first_file.slice(0, plan.first_file.lastIndexOf("/") + 1)}</span>
              <span className="min-w-0 shrink-[0.001] truncate">{plan.first_file.slice(plan.first_file.lastIndexOf("/") + 1)}</span>
            </span>
          )}
        </span>
        <span className="flex shrink-0 items-center gap-2 text-sm text-ink-2 transition-colors group-hover/b:text-accent-ink">
          <Brackets>{open ? "Done" : "Change"}</Brackets>
        </span>
      </button>
      {open && (
        <div id="output-fields" className="mt-4 border-t border-dashed border-line-strong pt-4">
          <OutputFields value={out} onChange={onChange} />
          <p className="mt-4 text-xs text-mute">
            For this rip only. New rips start with what&apos;s in{" "}
            <a href="#/settings" className="underline decoration-dotted underline-offset-4 hover:text-ink">Settings</a>.
          </p>
        </div>
      )}
    </Group>
  );
}

/** The formats and the rest, a row each. `labels` sizes the column of row names, as the page around it does. */
export function OutputFields({ value, onChange, labels = "sm:grid-cols-[6.5rem_1fr]" }: {
  value: OutputSettings; onChange: (next: OutputSettings) => void; labels?: string;
}) {
  const set = (change: Partial<OutputSettings>) => onChange({ ...value, ...change });
  const lossless = FORMATS.some((f) => f.lossless && value.formats.includes(f.value));
  const cdj = value.formats.length === 1 && value.formats[0] === "aiff" && value.bits === 24 && value.rate === "max48";

  return (
    <div className={cx("grid gap-y-4 sm:items-center sm:gap-x-3", labels)}>
      {/* One format here (the CLI's --format can make several, each in its own folder). */}
      <Row label="Format" tip="Hover over each for what it's good for.">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <Segmented label="Format" value={value.formats[0]} options={FORMATS} onChange={(f) => set({ formats: [f] })} />
          <button type="button" className={cx(BRACKETED, "text-sm", cdj && "text-mute")} disabled={cdj}
            title={"For DJ players: AIFF, 24-bit, at the recording's rate or, above 48 kHz, 44.1 or 48 kHz. Older players, "
              + "such as the first CDJ-2000, play WAV and AIFF only up to 48 kHz, and not FLAC: check the player's manual."}
            onClick={() => set({ formats: ["aiff"], bits: 24, rate: "max48" })}>
            <Brackets>{cdj ? "Set for CDJs" : "For CDJs"}</Brackets>
          </button>
        </div>
        {value.formats.includes("wav") && (
          <p className="mt-1.5 text-xs text-accent-ink">Apps read WAV tags inconsistently, so some may show no title or cover. AIFF holds the same audio with tags every DJ app reads.</p>
        )}
      </Row>
      {value.formats.includes("mp3") && (
        <Row label="MP3" tip="320 kbps is the most an MP3 can have, at a constant rate. V0 is the best variable rate: as good to most ears, and smaller.">
          <Segmented label="MP3 quality" value={value.mp3} onChange={(v) => set({ mp3: v })}
            options={[{ value: "320", label: "320 kbps" }, { value: "v0", label: "V0" }]} />
        </Row>
      )}
      {lossless && (
        <Row label="Lossless" tip={"24-bit keeps everything; the record's own noise is far above its last bit. 16-bit is CD quality, "
          + "dithered. The sample rate is the recording's, or converted (with soxr); “Up to 48 kHz” takes 88.2 and 176.4 kHz "
          + "to 44.1 kHz and 96 and 192 kHz to 48 kHz, by a whole factor, for players that play nothing higher."}>
          <div className="flex flex-wrap items-center gap-3">
            <Segmented label="Bit depth" value={String(value.bits) as "16" | "24"} onChange={(v) => set({ bits: Number(v) as 16 | 24 })}
              options={[{ value: "24", label: "24-bit" }, { value: "16", label: "16-bit" }]} />
            <Segmented label="Sample rate" value={value.rate} onChange={(v) => set({ rate: v })}
              options={[{ value: "source", label: "Recording's" }, { value: "44100", label: "44.1 kHz" },
                { value: "48000", label: "48 kHz" }, { value: "max48", label: "Up to 48 kHz" }]} />
          </div>
        </Row>
      )}
      <Names value={value} onChange={onChange} />
      <Row label="Archive" tip="Also keeps the whole recording, as FLAC (about half the size), with a cue sheet of the tracks and their exact in and out points. With it, you can delete the original and still split it differently later. The original is never changed.">
        <label className="flex min-h-8 items-center gap-2 text-sm">
          <Switch label="Keep the recording as FLAC" checked={value.archive} onChange={(v) => set({ archive: v })} />
          Keep the whole recording as FLAC, with a cue sheet
        </label>
      </Row>
    </div>
  );
}

/** The file and folder name templates, saved when you leave the field, with an example as you type. */
function Names({ value, onChange }: { value: OutputSettings; onChange: (next: OutputSettings) => void }) {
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
