// The cleanup's levels: what each is called, what it does in a line, and which one a rip's cleanup is at.

import type { CleanSettings, CleanupLevel, Plan, PlanEdit, Preset } from "./api";

export const LEVEL_NAMES: Record<Preset, string> = { none: "Off", light: "Gentle", standard: "Normal", heavy: "Strong" };

const DOES: Record<Preset, string> = {
  none: "The recording as it is.",
  light: "Loud clicks and turntable rumble.",
  standard: "Clicks and turntable rumble.",
  heavy: "Clicks, rumble, and a little crackle and hiss.",
};

const TAKES_OUT: Record<Preset, string[]> = {
  none: [], light: ["Loud clicks", "Rumble"], standard: ["Clicks", "Rumble"], heavy: ["Clicks", "Rumble", "Some crackle", "Some hiss"],
};

/** What a level takes out, a line each, in Settings. `rumble`: the rumble filter as it's set there, which a level doesn't
 * change; null, as the level has it. */
export function takesOut(level: Preset, rumble: boolean | null): string[] {
  const all = TAKES_OUT[level].filter((what) => what !== "Rumble" || rumble !== false);
  if (rumble && !all.includes("Rumble")) all.push("Rumble");
  return all.length ? all : ["Nothing taken out"];
}

/** The level a cleanup is at, or null when it's at none of them. Mono bass, which tracks are cleaned and the volume
 * aren't part of one. */
export function levelNow(clean: CleanSettings, levels: CleanupLevel[]): Preset | null {
  return levels.find((l) => l.derumble === clean.derumble && l.declick === clean.declick && l.decrackle === clean.decrackle
    && l.dehiss === clean.dehiss)?.level ?? null;
}

/** The cleanup at a level, with what isn't part of one left as it was. */
export function atLevel(clean: CleanSettings, { level: _, ...sets }: CleanupLevel): CleanSettings {
  return { ...clean, ...sets };
}

/** The line under the levels: what the one it's at does. */
export function levelText(level: Preset | null): string {
  return level ? DOES[level] : "Your own mix.";
}

/** The cleanup as an edit would send it, with every step spelled out. */
export function cleanupNow(plan: Plan): CleanSettings {
  const c = plan.settings.clean;
  return {
    derumble: c?.derumble ?? false, declick: c?.declick ?? null, decrackle: c?.decrackle ?? null,
    dehiss: c?.dehiss ?? null, mono_bass: c?.mono_bass ?? null, tracks: c?.tracks ?? null,
  };
}

/** The edit that undoes one from the cleanup box: each thing it sets, as it is now. */
export function asItWas(plan: Plan, body: PlanEdit): PlanEdit {
  const { loud, output, wow, speed, fixes } = plan.settings;
  return {
    ...("cleanup" in body && { cleanup: cleanupNow(plan) }),
    ...("loud" in body && { loud: loud && { target_lufs: loud.target_lufs, max_gr_db: loud.max_gr_db } }),
    ...("output" in body && { output }),
    ...("wow" in body && { wow: wow.on }),
    ...("speed" in body && { speed: speed.on }),
    ...(body.fix && { fix: Object.fromEntries(fixes.filter((f) => f.kind in body.fix!).map((f) => [f.kind, f.on])) }),
  };
}

/** Whether any fault of the setup (hum, a channel upside down…) is being fixed in the files. */
export function fixing(plan: Plan): boolean {
  return plan.settings.fixes.some((f) => f.on);
}

/** Whether Cleaned or Removed is anything but the recording as it is (or silence): with nothing to clean or fix there's
 * nothing removed, and with no EQ or wow correction either, nothing but the original to hear. */
export function differs(plan: Plan, variant: "cleaned" | "removed"): boolean {
  const { clean, eq, wow } = plan.settings;
  return !!clean || fixing(plan) || (variant === "cleaned" && (!!eq || wow.on));
}
