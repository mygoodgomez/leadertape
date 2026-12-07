// The cleanup panel: what to clean and how loud, one row each. What to hear (Original / Cleaned / Removed)
// is with the waveform's controls, and which tracks get cleaned is a column in the track list.

import { useEffect, useState } from "react";
import { api, type CleanSettings, type Plan, type PlanEdit } from "./api";
import { LEVEL_OPTIONS, type LevelChoice } from "./Output";
import { Group, Segmented, Switch, Tip, cx } from "./ui";

type Level = "off" | "gentle" | "normal" | "strong";
const LEVELS: { value: Level; label: string }[] = [
  { value: "off", label: "Off" }, { value: "gentle", label: "Gentle" },
  { value: "normal", label: "Normal" }, { value: "strong", label: "Strong" },
];
const HISS = ["off", "4", "6", "8", "10"] as const;

export function cleanupKey(plan: Plan) {
  return JSON.stringify([plan.settings.clean, plan.settings.loud, plan.settings.output.level]);
}

/** The cleanup as an edit would send it, with every step spelled out. */
export function cleanupNow(plan: Plan): CleanSettings {
  const c = plan.settings.clean;
  return {
    derumble: c?.derumble ?? false, declick: c?.declick ?? null, decrackle: c?.decrackle ?? null,
    dehiss: c?.dehiss ?? null, mono_bass: c?.mono_bass ?? null, tracks: c?.tracks ?? null, backend: c?.backend ?? "auto",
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
  const set = (change: Partial<CleanSettings>) => onEdit({ cleanup: { ...current, ...change } });
  const level: LevelChoice = loud ? "loudness" : plan.settings.output.level;
  // Switched on, loudness starts from the defaults in Settings.
  const [start, setStart] = useState<{ target_lufs: number; max_gr_db: number }>({ target_lufs: -9.5, max_gr_db: 4 });
  useEffect(() => {
    api.settings().then((s) => setStart({ target_lufs: s.loud_target, max_gr_db: s.loud_max_gr_db })).catch(() => {});
  }, []);

  return (
    <Group legend="Cleanup" id="cleanup" className="flex flex-col">
      {/* The rows spread over the box's height, which the EQ beside it sets; on a phone, each label is above its row. */}
      <div className="mt-1 grid flex-1 content-between gap-y-4 sm:grid-cols-[6.5rem_1fr] sm:items-center sm:gap-x-3">
        <Row label="Clicks" tip="Repairs clicks and pops. The ones it would repair show as orange marks under the waveform when you zoom in to 2 minutes or less.">
          <Segmented label="Click repair" value={(current.declick ?? "off") as Level} options={LEVELS}
            onChange={(v) => set({ declick: v === "off" ? null : v })} />
        </Row>
        <Row label="Crackle" tip={plan.plugin.decrackle ? "Reduces the steady crackle of surface noise (a decrackle plugin). Strong can soften transients."
          : "Reduces the steady crackle of surface noise. ffmpeg has no real decrackler, so gentle noise reduction stands in."}>
          <Segmented label="Crackle reduction" value={(current.decrackle ?? "off") as Level} options={LEVELS}
            onChange={(v) => set({ decrackle: v === "off" ? null : v })} />
        </Row>
        <Row label="Hiss" tip="Learned from the quiet groove between tracks. More than 8 dB can dull hats.">
          <Segmented label="Hiss reduction" value={current.dehiss ? String(Math.round(current.dehiss)) : "off"}
            options={HISS.map((h) => ({ value: h as string, label: h === "off" ? "Off" : `${h} dB` }))}
            onChange={(v) => set({ dehiss: v === "off" ? null : Number(v) })} />
        </Row>
        <Row label="Low end" tip="Hover over each for what it does.">
          <div className="flex min-h-[calc(2rem-2px)] flex-wrap items-center gap-x-5 gap-y-2 text-sm">
            <label className="flex items-center gap-2">
              <Switch label="Rumble filter" checked={current.derumble} onChange={(v) => set({ derumble: v })} />
              <Tip tip={"Cuts everything below 20 Hz: the low rumble of the turntable's motor and bearings and of warped "
                + "records, which you feel more than hear and which makes speaker cones pump. The kick and bass are left "
                + "as they were, in shape as well as level (25 Hz and up are untouched), so it doesn't raise the peaks."}>Rumble</Tip>
            </label>
            <label className="flex items-center gap-2">
              <Switch label="Mono bass below 100 Hz" checked={!!current.mono_bass} onChange={(v) => set({ mono_bass: v ? 100 : null })} />
              <Tip tip={"Makes the bass below 100 Hz mono. A warped record moves the stylus up and down, which comes out as "
                + "bass that differs between left and right; this steadies it. Vinyl bass is usually close to mono already."}>Mono bass</Tip>
            </label>
          </div>
        </Row>
        <Row label="Level" tip={LEVEL_OPTIONS.map((o) => `${o.label}: ${o.hint}`).join(" ")}>
          {/* One line, as tall whatever's chosen, so choosing doesn't move the page (on a phone it may need two). */}
          <div className="flex min-h-8 flex-wrap items-center gap-x-3 gap-y-2 whitespace-nowrap xl:h-8 xl:flex-nowrap">
            <Segmented label="Level" value={level} options={LEVEL_OPTIONS}
              onChange={(v) => v === "loudness" ? onEdit({ loud: start })
                : onEdit({ loud: null, output: { ...plan.settings.output, level: v } })} />
            {loud && (
              <>
                <NumberField label="LUFS" value={loud.target_lufs} step={0.5} min={-20} max={-5}
                  onCommit={(v) => onEdit({ loud: { target_lufs: v, max_gr_db: loud.max_gr_db } })} />
                <NumberField label="Max limit dB" value={loud.max_gr_db} step={0.5} min={0} max={12}
                  onCommit={(v) => onEdit({ loud: { target_lufs: loud.target_lufs, max_gr_db: v } })} />
              </>
            )}
          </div>
        </Row>
      </div>
    </Group>
  );
}

function Row({ label, tip, children, className }: { label: string; tip?: string; children: React.ReactNode; className?: string }) {
  return (
    <>
      <div className="grid gap-1.5 sm:contents">
        <div className="text-xs tracking-[0.15em] text-mute uppercase"><Tip tip={tip}>{label}</Tip></div>
        <div className={cx("min-w-0", className)}>{children}</div>
      </div>
    </>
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
        className="tabular w-14 bg-panel px-2 text-right text-sm focus:bg-paper focus:outline-none" />
      <span className="grid place-items-center border-l border-ink px-2 text-mute">{label}</span>
    </label>
  );
}
