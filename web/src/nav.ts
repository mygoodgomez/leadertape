// Hash routes: #/ (New rip), #/rips, #/rips/review (the rips waiting on you), #/rip/<id>, #/settings and
// #/settings/<pane>. (#/record, from before New rip was where recording starts, is New rip.)

import { useEffect, useState } from "react";

export type Route =
  | { page: "new" }
  | { page: "rips"; only: "review" | null }
  | { page: "rip"; id: string }
  | { page: "settings"; pane: string | null };

export function go(path: string) {
  location.hash = path;
}

export function route(hash: string): Route {
  const m = hash.match(/^#\/rip\/([\w-]+)/);
  if (m) return { page: "rip", id: m[1] };
  if (hash.startsWith("#/rips")) return { page: "rips", only: hash.startsWith("#/rips/review") ? "review" : null };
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
