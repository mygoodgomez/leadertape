// The audio interfaces there are now, as the server lists them (asking a recorder process of its own, so it
// isn't free): one list for the whole page. New rip and Settings ask afresh when they open, so an interface just
// plugged in shows; the sidebar shows the same list. Asks that come while one is under way share it.

import { useEffect, useSyncExternalStore } from "react";
import { api, problem, type AppSettings, type InputDevice } from "./api";
import { num } from "./ui";

interface Known { devices: InputDevice[] | null; why: string | null }

let known: Known = { devices: null, why: null };
let asking: Promise<void> | null = null;
const listeners = new Set<() => void>();

function set(k: Known) {
  known = k;
  listeners.forEach((l) => l());
}

/** Ask the server again (or join the ask under way). `clear`: show nothing until it answers, as a button that
 * says "look again" should. */
export function askInterfaces(clear = false): Promise<void> {
  if (asking) return asking;
  if (clear) set({ devices: null, why: null });
  asking = api.inputs()
    .then((r) => set({ devices: r.devices, why: r.problem }))
    .catch((e) => set({ devices: [], why: problem(e) }))
    .finally(() => { asking = null; });
  return asking;
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

/** The interfaces (null until known), why there are none if the server said, and `reload`. `fresh`: ask again
 * when this mounts, rather than use what's known. */
export function useInterfaces({ fresh = false }: { fresh?: boolean } = {}) {
  const k = useSyncExternalStore(subscribe, () => known);
  useEffect(() => {
    if (fresh || known.devices === null) askInterfaces(fresh);
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  return { devices: k.devices, why: k.why, reload: () => askInterfaces(true) };
}

// --- which one ----------------------------------------------------------------------------------------

/** The interface and which of its inputs. Not the sample rate: it records at the one the interface is set to, which
 * Leadertape doesn't change (it's the interface's, for every app using it). */
export interface InputChoice { device: string | null; hostapi: string | null; first: number }

export function findDevice(devices: InputDevice[], c: InputChoice): InputDevice | undefined {
  return devices.find((d) => d.name === c.device && (!c.hostapi || d.hostapi === c.hostapi))
    ?? (c.device === null ? devices.find((d) => d.default) : undefined);
}

export function khz(rate: number) {
  return `${num(rate / 1000, rate % 1000 ? 1 : 0)} kHz`;
}

/** The choice Settings keeps (the last one recorded with). */
export function savedChoice(s: AppSettings): InputChoice {
  return { device: s.record_device, hostapi: s.record_hostapi, first: s.record_first };
}

/** Whether the interface Settings keeps (`kept`) is plugged in now: only then may a page listen to it without being
 * asked (New rip's meter; see listening.ts). Not when none was ever chosen, nor the Mac's default chosen for want
 * of it. */
export function keptIsHere(devices: InputDevice[], kept: InputChoice): boolean {
  return kept.device !== null && devices.some((d) => d.name === kept.device && (!kept.hostapi || d.hostapi === kept.hostapi));
}

/** What "Record" will record from, as New rip picks it: the saved interface if it's plugged in, else the Mac's
 * default (or the first), from its first pair of inputs. */
export function willRecordFrom(devices: InputDevice[], saved: InputChoice): { dev: InputDevice; choice: InputChoice } | null {
  const dev = findDevice(devices, saved);
  if (dev) return { dev, choice: saved };
  const d = devices.find((x) => x.default) ?? devices[0];
  return d ? { dev: d, choice: { device: d.name, hostapi: d.hostapi, first: 1 } } : null;
}

// --- the choice kept ----------------------------------------------------------------------------------

let kept = 0;
const keptListeners = new Set<() => void>();

/** Say that the choice Settings keeps has changed (New rip saves it as it starts listening), so what shows it
 * (the sidebar's foot) asks again. */
export function choiceKept() {
  kept += 1;
  keptListeners.forEach((l) => l());
}

/** A number that changes each time the kept choice does (see choiceKept). */
export function useChoiceKept(): number {
  return useSyncExternalStore((l) => {
    keptListeners.add(l);
    return () => keptListeners.delete(l);
  }, () => kept);
}
