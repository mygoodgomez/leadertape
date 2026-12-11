// The audio interfaces there are now, as the server lists them (asking a recorder process of its own, so it
// isn't free): one list for the whole page. New rip and Settings ask afresh when they open, so an interface just
// plugged in shows; the sidebar shows the same list. Asks that come while one is under way share it.

import { useEffect, useSyncExternalStore } from "react";
import { api, problem, type InputDevice } from "./api";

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
