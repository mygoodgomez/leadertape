// Whether Discogs can be asked (issue vinylrip#83): with Leadertape's own key, which the Mac app carries, or a token saved in
// Settings. Run from source without the key and without a token, Discogs answers nothing, so the page doesn't suggest
// a Discogs link anywhere (a copied Discogs page still works: it's read here, not asked of Discogs). From /api/system's
// `discogs`, asked once a page load; Settings › Discogs says when a token is saved or removed, so the text changes
// without a reload. Until the engine has answered it's taken to be yes, as it is for everyone with the app.

import { useSyncExternalStore } from "react";
import { api } from "./api";

let usable = true;
let asked = false;
const listeners = new Set<() => void>();

function subscribe(listener: () => void) {
  listeners.add(listener);
  if (!asked) {
    asked = true;
    api.system().then((s) => discogsUsable(s.discogs)).catch(() => { asked = false; });
  }
  return () => { listeners.delete(listener); };
}

/** Discogs can be asked now, or not: said by Settings as a token is saved or removed. */
export function discogsUsable(now: boolean) {
  if (now === usable) return;
  usable = now;
  listeners.forEach((l) => l());
}

/** Whether Discogs can be asked: its links suggested, and read. */
export function useDiscogs(): boolean {
  return useSyncExternalStore(subscribe, () => usable);
}
