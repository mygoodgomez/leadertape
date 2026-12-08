// Light or dark: the user's choice (System, Light or Dark), kept in this browser, and the scheme in use.
//
// The inline script in index.html sets <html data-theme> before the first paint, from the same storage key; this
// module keeps it right after that: when the choice changes, when the system's scheme changes under System, and
// when another tab changes the choice. The CSS's tokens hang off data-theme, and the canvases redraw on useTheme().
//
// Kept in the browser, not in the server's settings: with --lan, a phone at the turntable and the Mac share those,
// and the theme is about the screen.

import { useSyncExternalStore } from "react";

export type ThemeChoice = "system" | "light" | "dark";
export type Scheme = "light" | "dark";

/** The storage key; index.html's inline script reads it too. */
export const THEME_KEY = "vinylrip-theme";

const dark = window.matchMedia("(prefers-color-scheme: dark)");

function stored(): ThemeChoice {
  try {
    const v = localStorage.getItem(THEME_KEY);
    return v === "light" || v === "dark" ? v : "system";
  } catch {
    return "system";   // storage turned off: follow the system
  }
}

let choice: ThemeChoice = stored();
let system: Scheme = dark.matches ? "dark" : "light";
let state = { choice, scheme: (choice === "system" ? system : choice) as Scheme, system };
const listeners = new Set<() => void>();

function update() {
  const scheme = choice === "system" ? system : choice;
  if (state.choice !== choice || state.scheme !== scheme || state.system !== system) state = { choice, scheme, system };
  const root = document.documentElement;
  if (root.dataset.theme !== scheme) root.dataset.theme = scheme;
  document.querySelector('meta[name="color-scheme"]')?.setAttribute("content", scheme);
  listeners.forEach((l) => l());
}

dark.addEventListener("change", (e) => {
  system = e.matches ? "dark" : "light";
  update();
});
window.addEventListener("storage", (e) => {
  if (e.key !== THEME_KEY && e.key !== null) return;   // null: storage cleared
  choice = stored();
  update();
});
update();

export function setTheme(c: ThemeChoice) {
  choice = c;
  try {
    if (c === "system") localStorage.removeItem(THEME_KEY);
    else localStorage.setItem(THEME_KEY, c);
  } catch {
    // Storage turned off: the choice holds until the page is reloaded.
  }
  update();
}

function subscribe(l: () => void) {
  listeners.add(l);
  return () => listeners.delete(l);
}

/** The choice, the scheme in use, and the system's own scheme; a component using it re-renders when any changes. */
export function useTheme() {
  return useSyncExternalStore(subscribe, () => state);
}
