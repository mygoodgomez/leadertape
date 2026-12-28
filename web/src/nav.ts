// Hash routes: #/ (New rip), #/rips, #/rips/review (the rips waiting on you), #/rips/made, #/rip/<id>, #/settings and
// #/settings/<pane>. (#/record, from before New rip was where recording starts, is New rip.)

import { useEffect, useState } from "react";

export type RipsTab = "all" | "review" | "made";

export type Route =
  | { page: "new" }
  | { page: "rips"; tab: RipsTab }
  | { page: "rip"; id: string }
  | { page: "settings"; pane: string | null };

export function go(path: string) {
  location.hash = path;
}

let again: string | null = null;           // the rip to try again as its page opens

/** To a rip that failed or was stopped, and on with it, as its own “Try again” does: its page starts it, so what there is
 * to ask first (files that would be replaced) or to say is asked and said there. */
export function goAndTryAgain(id: string) {
  again = id;
  go(`/rip/${id}`);
}

/** Whether this rip's page was opened to try it again; true once. */
export function toTryAgain(id: string): boolean {
  if (again !== id) return false;
  again = null;
  return true;
}

export function route(hash: string): Route {
  const m = hash.match(/^#\/rip\/([\w-]+)/);
  if (m) return { page: "rip", id: m[1] };
  const r = hash.match(/^#\/rips(?:\/(\w+))?/);
  if (r) return { page: "rips", tab: r[1] === "review" || r[1] === "made" ? r[1] : "all" };
  const s = hash.match(/^#\/settings(?:\/([\w-]+))?/);
  if (s) return { page: "settings", pane: s[1] ?? null };
  return { page: "new" };
}

/** The route, and a key that changes with it (the frame scrolls back to the top when it does). */
export function useRoute(): Route & { key: string } {
  const [hash, setHash] = useState(location.hash);
  useEffect(() => {
    const on = () => setHash(location.hash);
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  return { ...route(hash), key: hash };
}
