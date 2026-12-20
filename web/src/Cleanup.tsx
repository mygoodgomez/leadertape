// The cleanup group, in the review's inspector: what to clean and how loud, one row each. What to hear (Original /
// Cleaned / Removed) is in the action bar, and whether a track is cleaned is in the track, opened in the table.

import { useEffect, useState } from "react";
import { api, type CleanSettings, type Plan, type PlanEdit } from "./api";
import { LEVEL_OPTIONS, levelOf } from "./Output";
import { Group, Select, Switch, Tip, help } from "./ui";

type Level = "off" | "gentle" | "normal" | "strong";
const LEVELS: { value: Level; label: string }[] = [
  { value: "off", label: "Off" }, { value: "gentle", label: "Gentle" },
  { value: "normal", label: "Normal" }, { value: "strong", label: "Strong" },
];
const HISS = ["off", "4", "6", "8", "10"] as const;

export function cleanupKey(plan: Plan) {
  return JSON.stringify([plan.settings.clean, plan.settings.loud, plan.settings.output.level, plan.settings.wow.on,
    plan.settings.speed.on]);
}

/** What Turntable speed does, said by its name whatever this recording's speed: what the switch is for. */
export const SPEED_TIP = "Corrects a turntable that ran a little fast or slow. The speed is measured from the locked "
  + "groove at the end of each side, and each file is made that much slower or faster, its pitch and length together, "
  + "as they changed on the turntable. It can only be turned on when the speed was off by 0.1% or more. Review plays "
  + "the recording as it is.";

/** What the Turntable speed switch says of this recording: what it corrects by, or why it can't be turned on. */
export function speedTip(plan: Plan) {
  const { by, why } = plan.settings.speed;
  if (!by) return why ?? "The turntable's speed was right";
  if (by.includes("side")) return `Corrects the speed on each side by what it was off by: ${by} (+ is fast).`;
  const much = by.replace(/^[+−]/, ""), slow = by.startsWith("−");
  return `Makes each file ${slow ? "faster" : "slower"} by ${much}: the turntable ran ${much} ${slow ? "slow" : "fast"}.`;
}

/** What Wow does, said by its name whatever this recording's wow: what the switch is for. */
export const WOW_TIP = "Corrects off-centre wow: when a record's hole isn't at the centre of its grooves, held notes rise "
  + "and fall in pitch once a turn, more towards the label. Measured from the music, it's undone as each file is made. "
  + "It can only be turned on for a side that wobbles enough to hear. Re-centring the record and recording the side "
  + "again is better, when you can.";

/** What the Wow switch says of this recording: on which sides it corrects, or why it can't be turned on. */
export function wowTip(plan: Plan) {
  const { sides, why } = plan.settings.wow;
  if (!sides.length) return why ?? "No side of this recording wobbles enough to need it";
  const where = sides[0] ? `side${sides.length > 1 ? "s" : ""} ${sides.join(" and ")}` : "the record";
  return `Corrects the wow on ${where}. Listen with Cleaned to a held note near the end of the side.`;
}

/** The cleanup as an edit would send it, with every step spelled out. */
export function cleanupNow(plan: Plan): CleanSettings {
  const c = plan.settings.clean;
  return {
    derumble: c?.derumble ?? false, declick: c?.declick ?? null, decrackle: c?.decrackle ?? null,
    dehiss: c?.dehiss ?? null, mono_bass: c?.mono_bass ?? null, tracks: c?.tracks ?? null,
  };
}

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

export function CleanupPanel({ plan, onEdit }: { plan: Plan; onEdit: (body: PlanEdit) => void }) {
  const current = cleanupNow(plan);
  const loud = plan.settings.loud;
  const speedBy = plan.settings.speed.by;      // what Turntable speed corrects by, if it can be on
  const set = (change: Partial<CleanSettings>) => onEdit({ cleanup: { ...current, ...change } });
  const level = levelOf(loud, plan.settings.output);
  // Switched on, loudness starts from the defaults in Settings.
  const [start, setStart] = useState<{ target_lufs: number; max_gr_db: number }>({ target_lufs: -9.5, max_gr_db: 4 });
  useEffect(() => {
    api.settings().then((s) => setStart({ target_lufs: s.loud_target, max_gr_db: s.loud_max_gr_db })).catch(() => {});
  }, []);

  const row = "grid grid-cols-[minmax(0,1fr)_8rem] items-center gap-x-3";
  return (
    <Group legend="Cleanup" id="cleanup">
      <div className="mt-1 space-y-2.5 text-sm">
        <div className={row}>
          <Tip tip="Repairs clicks and pops. The ones it would repair show as orange marks under the waveform when you zoom in to 2 minutes or less.">Clicks</Tip>
          <Select label="Click repair" value={(current.declick ?? "off") as Level} options={LEVELS}
            onChange={(v) => set({ declick: v === "off" ? null : v })} />
        </div>
        <div className={row}>
          <Tip tip="Repairs the many small ticks of crackle, leaving the music in between alone. Strong catches quieter ticks.">Crackle</Tip>
          <Select label="Crackle reduction" value={(current.decrackle ?? "off") as Level} options={LEVELS}
            onChange={(v) => set({ decrackle: v === "off" ? null : v })} />
        </div>
        <div className={row}>
          <Tip tip="Learned from the quiet groove between tracks. More than 8 dB can dull hats.">Hiss</Tip>
          <Select label="Hiss reduction" value={current.dehiss ? String(Math.round(current.dehiss)) : "off"}
            options={HISS.map((h) => ({ value: h as string, label: h === "off" ? "Off" : `${h} dB` }))}
            onChange={(v) => set({ dehiss: v === "off" ? null : Number(v) })} />
        </div>
        <label className="flex min-h-7 items-center justify-between gap-3">
          <Tip tip={"Cuts everything below 20 Hz: the low rumble of the turntable's motor and bearings and of warped "
            + "records, which you feel more than hear and which makes speaker cones pump. The kick and bass are left "
            + "as they were, in shape as well as level (25 Hz and up are untouched), so it doesn't raise the peaks."}>Rumble filter</Tip>
          <Switch label="Rumble filter" checked={current.derumble} onChange={(v) => set({ derumble: v })} />
        </label>
        <label className="flex min-h-7 items-center justify-between gap-3">
          <Tip tip={"Makes the bass below 100 Hz mono. A warped record moves the stylus up and down, which comes out as "
            + "bass that differs between left and right; this steadies it. Vinyl bass is usually close to mono already."}>Mono bass below 100 Hz</Tip>
          <Switch label="Mono bass below 100 Hz" checked={!!current.mono_bass} onChange={(v) => set({ mono_bass: v ? 100 : null })} />
        </label>
        <label className="flex min-h-7 items-center justify-between gap-3">
          <Tip tip={WOW_TIP}>Wow</Tip>
          <span {...help(wowTip(plan))}>
            <Switch label="Wow" checked={plan.settings.wow.on} disabled={!plan.settings.wow.sides.length}
              onChange={(v) => onEdit({ wow: v })} />
          </span>
        </label>
        <label className="flex min-h-7 items-center justify-between gap-3">
          <Tip tip={SPEED_TIP}>Turntable speed{speedBy && ` (${speedBy})`}</Tip>
          <span {...help(speedTip(plan))}>
            <Switch label="Turntable speed" checked={plan.settings.speed.on} disabled={!speedBy}
              onChange={(v) => onEdit({ speed: v })} />
          </span>
        </label>
        <div className={row}>
          <Tip tip={LEVEL_OPTIONS.map((o) => `${o.label}: ${o.hint}`).join(" ")}>Volume</Tip>
          <Select label="Volume" value={level} options={LEVEL_OPTIONS}
            onChange={(v) => onEdit(v === "loudness" ? { loud: start }
              : { ...(loud && { loud: null }), output: { ...plan.settings.output, level: v } })} />
        </div>
        {/* Loudness's target and limit, together on a line under the choice. The line keeps its room when
            they're hidden, so choosing Loudness doesn't move what's under the box. */}
        {loud ? (
          <div className="flex justify-end gap-2">
            <NumberField label="LUFS" value={loud.target_lufs} step={0.5} min={-20} max={-5}
              onCommit={(v) => onEdit({ loud: { target_lufs: v, max_gr_db: loud.max_gr_db } })} />
            <NumberField label="Max limit dB" value={loud.max_gr_db} step={0.5} min={0} max={12}
              onCommit={(v) => onEdit({ loud: { target_lufs: loud.target_lufs, max_gr_db: v } })} />
          </div>
        ) : <div aria-hidden className="h-8" />}
      </div>
    </Group>
  );
}

function NumberField({ label, value, step, min, max, onCommit }: {
  label: string; value: number; step: number; min: number; max: number; onCommit: (v: number) => void;
}) {
  return (
    <label className="flex h-8 items-stretch border border-ink text-xs">
      <input type="number" defaultValue={value} key={value} step={step} min={min} max={max}
        onBlur={(e) => {
          const v = Number(e.target.value);
          if (Number.isFinite(v) && v !== value && v >= min && v <= max) onCommit(v);
        }}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        className="tabular w-12 bg-panel px-1.5 text-right text-sm focus:bg-paper focus:outline-none" />
      <span className="grid place-items-center border-l border-ink px-1.5 text-mute">{label}</span>
    </label>
  );
}
