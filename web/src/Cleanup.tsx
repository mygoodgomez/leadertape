// The cleanup group, in the review's inspector: a level in one press, then what to clean and how loud, one row each.
// What to hear (Original / Cleaned / Removed) is under the waveform, and whether a track is cleaned is in the track,
// opened in the table.

import { useEffect, useState } from "react";
import { api, type CleanSettings, type Plan, type PlanEdit, type PlanMark, type Variant } from "./api";
import { clock } from "./format";
import { LEVEL_NAMES, atLevel, cleanupNow, levelNow, levelText } from "./levels";
import { LEVEL_OPTIONS, levelOf } from "./Output";
import { Select } from "./Select";
import { trackNumber } from "./tracks";
import { cx, Group, help, Icon, NumberField, Segmented, Spinner, Switch, Tip } from "./ui";

type Level = "off" | "gentle" | "normal" | "strong";
const LEVELS: { value: Level; label: string }[] = [
  { value: "off", label: "Off" }, { value: "gentle", label: "Gentle" },
  { value: "normal", label: "Normal" }, { value: "strong", label: "Strong" },
];
// Clicks has one more: only the clicks marked by hand.
type ClickLevel = Level | "marked";
const CLICK_LEVELS: { value: ClickLevel; label: string }[] = [LEVELS[0], { value: "marked", label: "Only marked" }, ...LEVELS.slice(1)];
const CLICKS_TIP = "Repairs clicks and pops. The ones it would repair show as orange marks under the waveform when you "
  + "zoom in to 2 minutes or less. Hear one it leaves in? Press C as you hear it, or right-click where it is on the waveform.";
const MARKED_TIP = "Clicks you marked by hand are cleaned one by one while Clicks is on, even at Only marked. "
  + "Mark one with C as you hear it, or right-click the waveform.";
const NOTHING_TIP = "Nothing stood out as a click here. Zoom in and right-click on the click itself.";
const SPINNER_AFTER_MS = 300;       // a search quicker than this shows no spinner
const OPEN_KEY = "leadertape.marks-open";
const HISS = ["off", "4", "6", "8", "10"] as const;

/** What the audio to hear is made from: the settings, and for Cleaned and Removed the clicks marked by hand too
 * (the original is the same, however many are marked). */
export function cleanupKey(plan: Plan, variant: Variant = "cleaned") {
  return JSON.stringify([plan.settings.clean, plan.settings.loud, plan.settings.output.level,
    ...(variant === "original" ? [] : [plan.settings.wow.on, plan.settings.speed.on, plan.settings.fixes,
      plan.marks.map((m) => [m.found, m.track])])]);
}

/** What Turntable speed does, said by its name whatever this recording's speed: what the switch is for. */
export const SPEED_TIP = "Corrects a turntable that ran a little fast or slow. The speed is measured from the locked "
  + "groove at the end of each side, and each file is made that much slower or faster, its pitch and length together, "
  + "as they changed on the turntable. It can only be turned on when the speed was off by 0.1% or more. Review plays "
  + "the recording as it is.";

/** What the Turntable speed switch says of this recording: what it corrects `by`. */
function speedTip(by: string) {
  if (by.includes("side")) return `Corrects the speed on each side by what it was off by: ${by} (+ is fast).`;
  const much = by.replace(/^[+−]/, ""), slow = by.startsWith("−");
  return `Makes each file ${much} ${slow ? "faster" : "slower"} based on the measured turntable speed.`;
}

/** What Wow does, said by its name whatever this recording's wow: what the switch is for. */
export const WOW_TIP = "Corrects off-centre wow: when a record's hole isn't at the centre of its grooves, held notes rise "
  + "and fall in pitch once a turn, more towards the label. Measured from the music, it's undone as each file is made. "
  + "It can only be turned on for a side that wobbles enough to correct. Re-centring the record and recording the side "
  + "again is better, when you can.";

/** What the Wow switch says of this recording: on which `sides` it corrects. */
function wowTip(sides: string[]) {
  const where = sides[0] ? `side${sides.length > 1 ? "s" : ""} ${sides.join(" and ")}` : "the record";
  return `Corrects the wow on ${where}. Listen with Cleaned to a held note near the end of the side.`;
}

/** What fixing a fault of the setup does to the files, said by its switch and its Fix button. (`fix`: the fault, with the
 * recording it's in after it when that isn't the first: "hum 2".) */
export const fixTip = (fix: string): string | undefined => FIX_TIPS[fix.split(" ")[0]];
const FIX_TIPS: Record<string, string> = {
  hum: "Takes the hum out of every track: only the tones found between the tracks, and never much more than they are there, "
    + "so the kick and bass stay as they were. Under loud music, which covers it, it's left alone. Listen with Removed: "
    + "you should hear a hum, and no bass line.",
  balance: "Turns up the channel that's quieter on every track, by as much as it is. Right for two input gains that were "
    + "set differently, and close for a cartridge, which can be further out at some pitches than others.",
  polarity: "Turns one channel over on every track, so the two are the same way up again and the bass is back. Nothing else "
    + "about the sound changes.",
  silent: "Uses the channel that was recorded on both sides, so every track is mono.",
};

/** Whether track `index` gets cleaned (when there's any cleanup). */
export function cleansTrack(plan: Plan, index: number) {
  const tracks = plan.settings.clean?.tracks;
  return !tracks || tracks.includes(index + 1);
}

/** The edit that cleans track `index`, or doesn't; null when it's the only one left (to clean none, turn the
 * steps off). */
export function toggleCleaned(plan: Plan, index: number): PlanEdit | null {
  const all = plan.tracks.map((t) => t.index + 1);
  const chosen = new Set(plan.settings.clean?.tracks ?? all);
  if (chosen.has(index + 1)) chosen.delete(index + 1);
  else chosen.add(index + 1);
  if (!chosen.size) return null;
  return { cleanup: { ...cleanupNow(plan), tracks: chosen.size === all.length ? null : [...chosen].sort((a, b) => a - b) } };
}

export function CleanupPanel({ plan, onEdit, marking = false, onShowMark, onListenMark, onRemoveMark }: {
  plan: Plan; onEdit: (body: PlanEdit) => void; marking?: boolean;
  onShowMark?: (m: PlanMark) => void; onListenMark?: (m: PlanMark) => void; onRemoveMark?: (m: PlanMark) => void;
}) {
  const current = cleanupNow(plan);
  const loud = plan.settings.loud;
  const set = (change: Partial<CleanSettings>) => onEdit({ cleanup: { ...current, ...change } });
  const { wow, speed, fixes, levels } = plan.settings;
  const at = levelNow(current, levels);
  const level = levelOf(loud, plan.settings.output);
  // Switched on, loudness starts from the defaults in Settings.
  const [start, setStart] = useState<{ target_lufs: number; max_gr_db: number }>({ target_lufs: -9.5, max_gr_db: 4 });
  useEffect(() => {
    api.settings().then((s) => setStart({ target_lufs: s.loud_target, max_gr_db: s.loud_max_gr_db })).catch(() => {});
  }, []);

  const row = "grid grid-cols-[minmax(0,1fr)_128px] items-center gap-x-3";
  const line = "flex min-h-control items-center justify-between gap-3";
  return (
    <Group legend="Cleanup" id="cleanup">
      <Segmented label="Cleanup" fill value={at} options={levels.map((l) => ({ value: l.level, label: LEVEL_NAMES[l.level] }))}
        onChange={(v) => v !== at && onEdit({ cleanup: atLevel(current, levels.find((l) => l.level === v)!) })} />
      {/* (Room for two lines, whichever level: choosing one doesn't move what's under it.) */}
      <p className="mt-2 min-h-10 text-xs leading-5 text-mute" aria-live="polite">{levelText(at)}</p>
      <div className="mt-1 space-y-1 text-sm">
        <div className={row}>
          <Tip tip={CLICKS_TIP}>Clicks</Tip>
          <Select label="Click repair" value={(current.declick ?? "off") as ClickLevel} options={CLICK_LEVELS}
            onChange={(v) => set({ declick: v === "off" ? null : v })} />
        </div>
        <MarkedClicks plan={plan} marking={marking} onShow={onShowMark} onListen={onListenMark} onRemove={onRemoveMark} />
        <div className={row}>
          <Tip tip="Repairs the many small ticks of crackle, leaving the music in between alone. Strong catches quieter ticks.">Crackle</Tip>
          <Select label="Crackle reduction" value={(current.decrackle ?? "off") as Level} options={LEVELS}
            onChange={(v) => set({ decrackle: v === "off" ? null : v })} />
        </div>
        <div className={row}>
          <Tip tip="Learned from the quiet groove between tracks. More than 6 dB can dull hats and fades.">Hiss</Tip>
          <Select label="Hiss reduction" value={current.dehiss ? String(Math.round(current.dehiss)) : "off"}
            options={HISS.map((h) => ({ value: h as string, label: h === "off" ? "Off" : `${h} dB` }))}
            onChange={(v) => set({ dehiss: v === "off" ? null : Number(v) })} />
        </div>
        <label className={line}>
          <Tip tip={"Cuts everything below 20 Hz: the low rumble of the turntable's motor and bearings and of warped "
            + "records, which you feel more than hear and which makes speaker cones pump. The kick and bass are left "
            + "as they were, in shape as well as level (25 Hz and up are untouched), so it doesn't raise the peaks."}>Rumble filter</Tip>
          <Switch label="Rumble filter" checked={current.derumble} onChange={(v) => set({ derumble: v })} />
        </label>
        <label className={line}>
          <Tip tip={`Makes the bass below ${current.mono_bass || 100} Hz mono. A warped record moves the stylus up and down, which comes out as `
            + "bass that differs between left and right; this steadies it. Vinyl bass is usually close to mono already."}>Mono bass</Tip>
          <Switch label="Mono bass" checked={!!current.mono_bass} onChange={(v) => set({ mono_bass: v ? 100 : null })} />
        </label>
        {/* A switch for what was found to correct; with nothing to, a line that says so, ticked when it's good news. */}
        <div className="my-2! space-y-1 border-y border-line py-2">
          {fixes.map((f) => (
            <label key={f.kind} className={line}>
              <Tip tip={fixTip(f.kind)}>{f.name}</Tip>
              <Switch label={f.name} checked={f.on} onChange={(v) => onEdit({ fix: { [f.kind]: v } })} />
            </label>
          ))}
          {wow.sides.length ? (
            <label className={line}>
              <Tip tip={WOW_TIP}>Wow</Tip>
              <span {...help(wowTip(wow.sides))}>
                <Switch label="Wow" checked={wow.on} onChange={(v) => onEdit({ wow: v })} />
              </span>
            </label>
          ) : <NothingToFix name="Wow" tip={WOW_TIP} {...wow} />}
          {speed.by ? (
            <label className={line}>
              <Tip tip={SPEED_TIP}>Turntable speed ({speed.by})</Tip>
              <span {...help(speedTip(speed.by))}>
                <Switch label="Turntable speed" checked={speed.on} onChange={(v) => onEdit({ speed: v })} />
              </span>
            </label>
          ) : <NothingToFix name="Turntable speed" tip={SPEED_TIP} {...speed} />}
        </div>
        <div className={row}>
          <Tip tip={LEVEL_OPTIONS.map((o) => `${o.label}: ${o.hint}`).join(" ")}>Volume</Tip>
          <Select label="Volume" value={level} options={LEVEL_OPTIONS}
            onChange={(v) => onEdit(v === "loudness" ? { loud: start }
              : { ...(loud && { loud: null }), output: { ...plan.settings.output, level: v } })} />
        </div>
        {/* Loudness's target and limit, together on a line under the choice. The line keeps its room when
            they're hidden, so choosing Loudness doesn't move what's under the box. */}
        {loud ? (
          <div className="flex items-center gap-3 pt-2">
            <NumberField label="LUFS" value={loud.target_lufs} step={0.5} min={-20} max={-5}
              onCommit={(v) => onEdit({ loud: { target_lufs: v, max_gr_db: loud.max_gr_db } })} />
            <NumberField label="Max limit dB" value={loud.max_gr_db} step={0.5} min={0} max={12}
              onCommit={(v) => onEdit({ loud: { target_lufs: loud.target_lufs, max_gr_db: v } })} />
          </div>
        ) : <div aria-hidden className="h-control pt-2 box-content" />}
      </div>
    </Group>
  );
}

/** A correction there's nothing for: its name, and why in a few words ("none to fix, both sides run true"), after a tick
 * when that's good news. The whole of why is in its balloon. */
function NothingToFix({ name, tip, said, why, fine }: { name: string; tip: string; said: string | null; why: string | null; fine: boolean }) {
  return (
    <p className="flex min-h-5 items-start gap-2 text-xs leading-5 text-mute">
      {fine && <Icon name="check" className="mt-0.5 size-4 shrink-0" />}
      <span>
        <Tip tip={tip} className={cx("font-medium", fine && "text-ink")}>{name}</Tip>{" "}
        <span {...help(why, true)}>{said}</span>
      </span>
    </p>
  );
}

const WAITING_TIP = "Cleaned when Clicks is on";

/** Under the Clicks row: the clicks marked by hand, folded to "› N marked by hand" (remembered), each with its track,
 * its time (bringing it into view), Listen and Remove. Not there with none marked. */
function MarkedClicks({ plan, marking, onShow, onListen, onRemove }: {
  plan: Plan; marking: boolean; onShow?: (m: PlanMark) => void; onListen?: (m: PlanMark) => void;
  onRemove?: (m: PlanMark) => void;
}) {
  const [open, setOpen] = useState(() => localStorage.getItem(OPEN_KEY) === "open");
  const [slow, setSlow] = useState(false);          // a search taking longer than SPINNER_AFTER_MS
  useEffect(() => {
    if (!marking) return setSlow(false);
    const t = setTimeout(() => setSlow(true), SPINNER_AFTER_MS);
    return () => clearTimeout(t);
  }, [marking]);
  const n = plan.marks.length + (marking ? 1 : 0);
  if (!n) return null;
  const off = !plan.settings.clean?.declick;
  const toggle = () => {
    localStorage.setItem(OPEN_KEY, open ? "closed" : "open");
    setOpen(!open);
  };
  return (
    <div className="text-sm">
      <div className="flex items-center gap-2 text-mute">
        <button type="button" onClick={toggle} aria-expanded={open} {...help(MARKED_TIP)}
          className="flex items-center gap-1 hover:text-ink">
          <span aria-hidden>{open ? "▾" : "▸"}</span>
          {n} marked by hand
        </button>
        {slow && <Spinner />}
        {off && (
          // With Clicks off, a hazard sign: what it means is in its balloon.
          <span role="img" tabIndex={0} {...help(WAITING_TIP, true)} aria-label={WAITING_TIP} aria-description={undefined}
            className="cursor-help text-accent-ink">
            <Icon name="alert" className="size-3.5" />
          </span>
        )}
      </div>
      {open && plan.marks.length > 0 && (
        <ul className="mt-1 space-y-0.5 pl-3" aria-label="Clicks marked by hand">
          {plan.marks.map((m) => {
            const t = m.found ?? m.at;
            const tr = m.track !== null ? plan.tracks[m.track] : null;
            const at = clock(t, 2);
            return (
              <li key={m.at} className="flex items-center gap-2">
                <span className="w-8 shrink-0 font-medium" {...help(tr ? `${trackNumber(tr)}: ${tr.title}` : "Outside the tracks")}>
                  {tr ? trackNumber(tr) : "–"}
                </span>
                <button type="button" className="tabular hover:underline hover:underline-offset-4" onClick={() => onShow?.(m)}
                  {...help("Show it on the waveform")}>{at}</button>
                <span className="min-w-0 flex-1 truncate text-xs text-mute">
                  {m.found === null ? <Tip tip={NOTHING_TIP}>nothing found</Tip> : m.track === null ? "outside the tracks" : ""}
                </span>
                {m.found !== null && (
                  <button type="button" aria-label={`Listen to the click at ${at}`} {...help("Listen")}
                    className="grid size-small place-items-center hover:bg-ink hover:text-paper" onClick={() => onListen?.(m)}>
                    <Icon name="play" className="size-3" />
                  </button>
                )}
                <button type="button" aria-label={`Remove the mark at ${at}`} {...help("Remove the mark")}
                  className="grid size-small place-items-center hover:bg-ink hover:text-paper" onClick={() => onRemove?.(m)}>
                  <Icon name="close" className="size-3.5" />
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}
