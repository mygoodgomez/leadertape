// The cleanup panel: what to clean, how loud, and Original / Cleaned / Removed to hear the difference
// anywhere on the waveform.

import type { Plan, PlanEdit, Variant } from "./api";
import { Segmented, Switch, cx } from "./ui";

export interface Spot {
  label: string;
  start: number;
  end: number;
}

type Level = "off" | "gentle" | "normal" | "strong";
const LEVELS: { value: Level; label: string }[] = [
  { value: "off", label: "Off" }, { value: "gentle", label: "Gentle" },
  { value: "normal", label: "Normal" }, { value: "strong", label: "Strong" },
];
const HISS = ["off", "4", "6", "8", "10"] as const;

export function cleanupKey(plan: Plan) {
  return JSON.stringify([plan.settings.clean, plan.settings.loud]);
}

export function CleanupPanel({ plan, variant, onVariant, onEdit, spots, onSpot, clicks }: {
  plan: Plan;
  variant: Variant;
  onVariant: (v: Variant) => void;
  onEdit: (body: PlanEdit) => void;
  spots: Spot[];
  onSpot: (s: Spot) => void;
  clicks: number | null;
}) {
  const c = plan.settings.clean;
  const loud = plan.settings.loud;
  const current = {
    derumble: c?.derumble ?? false, declick: c?.declick ?? null, decrackle: c?.decrackle ?? null,
    dehiss: c?.dehiss ?? null, mono_bass: c?.mono_bass ?? null, tracks: c?.tracks ?? null, backend: c?.backend ?? "auto",
  };
  const set = (change: Partial<typeof current>) => onEdit({ cleanup: { ...current, ...change } });
  const anyCleanup = !!c;

  return (
    <div className="mt-5 border-t border-zinc-100 pt-5 dark:border-zinc-800/70">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <Segmented label="What to hear" value={variant} onChange={onVariant}
          options={[{ value: "original", label: "Original" },
            ...(anyCleanup ? [{ value: "cleaned" as Variant, label: "Cleaned" }, { value: "removed" as Variant, label: "Removed" }] : [])]} />
        {spots.length > 0 && (
          <div className="flex flex-wrap items-center gap-1 text-xs text-zinc-500">
            <span className="mr-1">Listen to</span>
            {spots.map((s) => (
              <button key={s.label} type="button" onClick={() => onSpot(s)}
                className="rounded-md px-2 py-1 ring-1 ring-zinc-200 hover:bg-zinc-50 hover:text-zinc-900 dark:ring-zinc-800 dark:hover:bg-zinc-900 dark:hover:text-zinc-100">
                {s.label.replace(/^The /, "the ")}
              </button>
            ))}
          </div>
        )}
      </div>
      <p className="mt-2 text-xs text-zinc-500">
        {variant === "removed" ? "Only what the cleanup takes out: you should hear clicks and hiss, not drums."
          : variant === "cleaned" ? "As the MP3 will sound."
          : anyCleanup ? "The recording as it is, at the MP3's level." : "Turn on a cleanup step to hear the difference."}
        {clicks !== null && anyCleanup && current.declick ? ` ${clicks} click${clicks === 1 ? "" : "s"} to repair in view, marked in red.` : ""}
      </p>

      <div className="mt-5 grid gap-x-8 gap-y-4 sm:grid-cols-2">
        <Control label="Clicks">
          <Segmented label="Click repair" value={(current.declick ?? "off") as Level} options={LEVELS}
            onChange={(v) => set({ declick: v === "off" ? null : v })} />
        </Control>
        <Control label="Crackle" hint={plan.plugin.decrackle ? "a decrackle plugin" : "ffmpeg has no real decrackler; gentle noise reduction stands in"}>
          <Segmented label="Crackle reduction" value={(current.decrackle ?? "off") as Level} options={LEVELS}
            onChange={(v) => set({ decrackle: v === "off" ? null : v })} />
        </Control>
        <Control label="Hiss" hint="Learned from the quiet groove between tracks. More than 8 dB can dull hats.">
          <Segmented label="Hiss reduction" value={current.dehiss ? String(Math.round(current.dehiss)) : "off"}
            options={HISS.map((h) => ({ value: h as string, label: h === "off" ? "Off" : `${h} dB` }))}
            onChange={(v) => set({ dehiss: v === "off" ? null : Number(v) })} />
        </Control>
        <div className="flex gap-8">
          <Control label="Rumble">
            <Switch label="Rumble filter" checked={current.derumble} onChange={(v) => set({ derumble: v })} />
          </Control>
          <Control label="Mono bass">
            <Switch label="Mono bass below 100 Hz" checked={!!current.mono_bass} onChange={(v) => set({ mono_bass: v ? 100 : null })} />
          </Control>
        </div>
        <Control label="Loudness" hint={loud ? "Raised towards the target, with a limiter on the peaks." : "Each track's loudest peak is set to −1 dB."}>
          <div className="flex flex-wrap items-center gap-3">
            <Switch label="Raise loudness" checked={!!loud} onChange={(v) => onEdit({ loud: v ? { target_lufs: -9.5, max_gr_db: 4 } : null })} />
            {loud && (
              <>
                <NumberField label="LUFS" value={loud.target_lufs} step={0.5} min={-20} max={-5}
                  onCommit={(v) => onEdit({ loud: { target_lufs: v, max_gr_db: loud.max_gr_db } })} />
                <NumberField label="dB limiting at most" value={loud.max_gr_db} step={0.5} min={0} max={12}
                  onCommit={(v) => onEdit({ loud: { target_lufs: loud.target_lufs, max_gr_db: v } })} />
              </>
            )}
          </div>
        </Control>
        {anyCleanup && plan.tracks.length > 1 && (
          <Control label="Clean these tracks">
            <div className="flex flex-wrap gap-x-4 gap-y-1">
              {plan.tracks.map((t) => {
                const pos = t.index + 1;
                const on = !current.tracks || current.tracks.includes(pos);
                return (
                  <label key={t.index} className="flex items-center gap-1.5 text-sm">
                    <input type="checkbox" checked={on} className="accent-accent"
                      onChange={() => {
                        const all = plan.tracks.map((x) => x.index + 1);
                        const chosen = new Set(current.tracks ?? all);
                        if (on) chosen.delete(pos);
                        else chosen.add(pos);
                        if (!chosen.size) return;   // at least one track; to clean none, turn the steps off
                        set({ tracks: chosen.size === all.length ? null : [...chosen].sort((a, b) => a - b) });
                      }} />
                    <span className="max-w-40 truncate">{t.title}</span>
                  </label>
                );
              })}
            </div>
          </Control>
        )}
      </div>
    </div>
  );
}

function Control({ label, hint, children, className }: { label: string; hint?: string; children: React.ReactNode; className?: string }) {
  return (
    <div className={cx("min-w-0", className)}>
      <div className="mb-1.5 text-sm font-medium">{label}</div>
      {children}
      {hint && <p className="mt-1.5 text-xs text-zinc-500">{hint}</p>}
    </div>
  );
}

function NumberField({ label, value, step, min, max, onCommit }: {
  label: string; value: number; step: number; min: number; max: number; onCommit: (v: number) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-400">
      <input type="number" defaultValue={value} key={value} step={step} min={min} max={max}
        onBlur={(e) => {
          const v = Number(e.target.value);
          if (Number.isFinite(v) && v !== value && v >= min && v <= max) onCommit(v);
        }}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        className="tabular h-8 w-16 rounded-md bg-white px-2 text-right ring-1 ring-zinc-200 dark:bg-zinc-900 dark:ring-zinc-700" />
      {label}
    </label>
  );
}
