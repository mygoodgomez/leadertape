// Hash routes: #/ (New rip), #/rips, #/rip/<id> and #/settings. (#/record, from before New rip was where
// recording starts, is New rip.)
//
// The rip last opened is the open rip: it keeps a tab of its own in the menu bar (only ever one) until another
// is opened, it's closed, or it's deleted. It's kept in this browser, so a reload (or a new tab) keeps it.

import { useEffect, useState, useSyncExternalStore } from "react";

export type Route =
  | { page: "new" }
  | { page: "rips" }
  | { page: "rip"; id: string }
  | { page: "settings" };

export function go(path: string) {
  location.hash = path;
}

export function route(hash: string): Route {
  const m = hash.match(/^#\/rip\/([\w-]+)/);
  if (m) return { page: "rip", id: m[1] };
  if (hash.startsWith("#/rips")) return { page: "rips" };
  if (hash.startsWith("#/settings")) return { page: "settings" };
  return { page: "new" };
}

export function useRoute(): Route {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const on = () => {
      setHash(location.hash);
      window.scrollTo(0, 0);
    };
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const r = route(hash);
  useEffect(() => {
    if (r.page === "rip") openRip.set(r.id);
  }, [r.page === "rip" ? r.id : null]); // eslint-disable-line react-hooks/exhaustive-deps
  return r;
}

const KEY = "vinylrip.openRip";
const listeners = new Set<() => void>();
let current = stored();

function stored(): string | null {
  try {
    return localStorage.getItem(KEY);
  } catch {
    return null;                                 // private browsing: the tab lasts as long as the page
  }
}

/** The open rip's id (see above), shared by every part of the page that shows it. */
export const openRip = {
  get: () => current,
  set(id: string | null) {
    if (id === current) return;
    current = id;
    try {
      if (id) localStorage.setItem(KEY, id);
      else localStorage.removeItem(KEY);
    } catch {
      /* not kept */
    }
    listeners.forEach((l) => l());
  },
  subscribe(l: () => void) {
    listeners.add(l);
    return () => listeners.delete(l);
  },
};

export function useOpenRip(): string | null {
  return useSyncExternalStore(openRip.subscribe, openRip.get);
}
