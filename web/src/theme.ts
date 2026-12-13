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
export const THEME_KEY = "leadertape-theme";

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
const current = () => ({ choice, system, scheme: choice === "system" ? system : choice });
let state = current();
const listeners = new Set<() => void>();

/** Switches with no transitions for that moment: the controls that fade their colours on hover would otherwise
 * fade into the other theme while the rest of the page snaps to it. */
function withoutTransitions(change: () => void) {
  const style = document.createElement("style");
  style.textContent = "*, *::before, *::after { transition: none !important; }";
  document.head.appendChild(style);
  change();
  void document.body.offsetHeight;   // a layout: every element takes its new colours now, with no transitions
  requestAnimationFrame(() => style.remove());
}

function update() {
  const next = current();
  if (next.choice !== state.choice || next.system !== state.system || next.scheme !== state.scheme) state = next;
  const root = document.documentElement;
  if (root.dataset.theme !== state.scheme) {
    withoutTransitions(() => {
      root.dataset.theme = state.scheme;
      document.querySelector('meta[name="color-scheme"]')?.setAttribute("content", state.scheme);
    });
  }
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
