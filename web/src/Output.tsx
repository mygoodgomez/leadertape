// What a rip makes: the formats, their bit depth and sample rate, what the files and folders are called, and
// whether the whole recording is kept too. In Settings (for new rips) and in each rip's review.

import { useEffect, useState } from "react";
import { api, type Format, type NameExampleResult, type OutputSettings } from "./api";
import { BRACKETED, Brackets, Segmented, Switch, Tip, cx } from "./ui";

export const FORMATS: { value: Format; label: string; hint: string }[] = [
  { value: "aiff", label: "AIFF", hint: "Lossless. rekordbox, Serato and Traktor all read its tags and cover: the obvious lossless choice for DJs on a Mac." },
  { value: "wav", label: "WAV", hint: "Lossless. Apps read WAV tags inconsistently: AIFF holds the same audio with tags every DJ app reads." },
  { value: "flac", label: "FLAC", hint: "The smallest lossless file. Music.app doesn't import it." },
  { value: "alac", label: "ALAC", hint: "Apple Lossless (.m4a): lossless that Music.app and iPhones play." },
  { value: "mp3", label: "MP3", hint: "Plays everywhere. At most 48 kHz." },
];
const LOSSLESS: Format[] = ["aiff", "wav", "flac", "alac"];
export const FIELDS = ["artist", "title", "album", "album_artist", "label", "catno", "year", "genre", "position", "number", "total", "date"];
const FIELDS_TIP = "Fields: " + FIELDS.map((f) => `{${f}}`).join(" ")
  + ". {position} is the side and track (A1), {number} the track number (01), {date} the recording's. A field with no value "
  + "drops out with the separator next to it.";

export const DEFAULT_OUTPUT: OutputSettings = {
  formats: ["mp3"], mp3: "320", bits: 24, rate: "source", level: "peak",
  name: "{artist} - {title}", folder: "Vinyl Rips {date}", archive: false,
};

/** "MP3s", "AIFFs", or "files" for several formats: what "Make …" makes. */
export function filesWord(formats: Format[]) {
  if (formats.length !== 1) return "files";
  return formats[0] === "alac" ? "ALAC files" : `${FORMATS.find((f) => f.value === formats[0])!.label}s`;
}

/** The formats in a few words: "AIFF (24-bit) and MP3 (320 kbps)". */
export function describeOutput(o: OutputSettings) {
  const parts = o.formats.map((f) => {
    const name = FORMATS.find((x) => x.value === f)!.label;
    return f === "mp3" ? `${name} (${o.mp3 === "320" ? "320 kbps" : "V0"})` : `${name} (${o.bits}-bit)`;
  });
  return parts.length > 1 ? `${parts.slice(0, -1).join(", ")} and ${parts[parts.length - 1]}` : parts[0];
}

/** The formats and the rest, a row each. `labels` sizes the column of row names, as the page around it does. */
export function OutputFields({ value, onChange, labels = "sm:grid-cols-[6.5rem_1fr]" }: {
  value: OutputSettings; onChange: (next: OutputSettings) => void; labels?: string;
}) {
  const set = (change: Partial<OutputSettings>) => onChange({ ...value, ...change });
  const lossless = value.formats.some((f) => LOSSLESS.includes(f));
  const toggle = (f: Format) => {
    const on = value.formats.includes(f);
    if (on && value.formats.length === 1) return;          // there's always one
    // Kept in the order they're listed, so the folders and the first (the one shown) don't depend on clicks.
    set({ formats: FORMATS.map((x) => x.value).filter((x) => (x === f ? !on : value.formats.includes(x))) });
  };
  const cdj = value.formats.length === 1 && value.formats[0] === "aiff" && value.bits === 24 && value.rate === "max48";

  return (
    <div className={cx("grid gap-y-4 sm:items-center sm:gap-x-3", labels)}>
      <Row label="Formats" tip="Choose one or more. With more than one, each goes in its own folder (AIFF/, MP3/).">
        <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
          <div role="group" aria-label="Formats" className="inline-flex items-stretch border border-ink bg-panel">
            {FORMATS.map((f, i) => {
              const on = value.formats.includes(f.value);
              return (
                <button key={f.value} type="button" role="checkbox" aria-checked={on} title={f.hint}
                  onClick={() => toggle(f.value)}
                  className={cx("h-[calc(2rem-2px)] px-3 text-sm whitespace-nowrap transition-colors", i > 0 && "border-l border-ink",
                    on ? "bg-ink text-paper" : "text-ink-2 hover:bg-ink/[0.07] hover:text-ink")}>
                  {f.label}
                </button>
              );
            })}
          </div>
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
  useEffect(() => {
    const t = setTimeout(() => api.nameExample(name, folder).then(setExample).catch(() => {}), 150);
    return () => clearTimeout(t);
  }, [name, folder]);
  const commit = () => {
    if (example?.problem) return;
    if (name.trim() !== value.name || folder.trim() !== value.folder) {
      onChange({ ...value, name: name.trim() || DEFAULT_OUTPUT.name, folder: folder.trim() || DEFAULT_OUTPUT.folder });
    }
  };
  const first = value.formats[0];
  const ext = first === "alac" ? "m4a" : first;
  const sub = value.formats.length > 1 ? `${FORMATS.find((f) => f.value === first)!.label}/` : "";
  return (
    <>
      <Row label="File name" tip={FIELDS_TIP}>
        <Template label="File name template" value={name} onChange={setName} onCommit={commit} />
      </Row>
      <Row label="Folder" tip={FIELDS_TIP + " A / makes subfolders, as in {album_artist}/{album} [{catno}]."}>
        <Template label="Folder name template" value={folder} onChange={setFolder} onCommit={commit} />
        <p className={cx("mt-1.5 text-xs break-all", example?.problem ? "text-accent-ink" : "text-mute")} aria-live="polite"
          title={example?.problem || undefined}>
          {example?.problem || (example && <>For example <span className="font-mono">{example.folder}/{sub}{example.file}.{ext}</span></>)}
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

function Row({ label, tip, children }: { label: string; tip?: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-1.5 sm:contents">
      <div className="text-xs tracking-[0.15em] text-mute uppercase"><Tip tip={tip}>{label}</Tip></div>
      <div className="min-w-0">{children}</div>
    </div>
  );
}

/** The level: the peak at −1 dB, as recorded, or towards a loudness target. */
export type LevelChoice = "peak" | "as-recorded" | "loudness";
export const LEVEL_OPTIONS: { value: LevelChoice; label: string; hint: string }[] = [
  { value: "peak", label: "Peak −1 dB", hint: "Each track is turned up until its loudest peak is at −1 dB." },
  { value: "as-recorded", label: "As recorded", hint: "No gain: for an archive, or to master elsewhere. A track the EQ or cleanup takes over 0 dB is turned down just enough." },
  { value: "loudness", label: "Loudness", hint: "Each track is raised towards a loudness target, with a limiter on the peaks." },
];
