// The keys shown on their buttons while ⌘ is held.

import { useSyncExternalStore } from "react";

const AFTER_MS = 300;        // ⌘ held this long shows them, so ⌘Z doesn't make them blink

let held = false;
let timer = 0;
const listeners = new Set<() => void>();

function show(next: boolean) {
  window.clearTimeout(timer);
  timer = 0;
  if (held === next) return;
  held = next;
  listeners.forEach((l) => l());
}

function down(e: KeyboardEvent) {
  if (e.key !== "Meta") return show(false);         // ⌘ with another key is that shortcut, not a look at the keys
  if (!held && !timer) timer = window.setTimeout(() => show(true), AFTER_MS);
}
const up = (e: KeyboardEvent) => { if (e.key === "Meta") show(false); };
const away = () => show(false);                     // ⌘Tab: the key goes up in another app

function subscribe(l: () => void) {
  if (!listeners.size) {
    window.addEventListener("keydown", down, true);
    window.addEventListener("keyup", up, true);
    window.addEventListener("blur", away);
  }
  listeners.add(l);
  return () => {
    listeners.delete(l);
    if (listeners.size) return;
    window.removeEventListener("keydown", down, true);
    window.removeEventListener("keyup", up, true);
    window.removeEventListener("blur", away);
    show(false);
  };
}

/** The key that does what the button it's in does, over the button's corner while ⌘ is held. The button's box is
 * `relative`. */
export function Key({ k, className = "-top-2.5 -right-2" }: { k: string; className?: string }) {
  const shown = useSyncExternalStore(subscribe, () => held);
  if (!shown) return null;
  return (
    <kbd data-key={k} aria-hidden className={`pointer-events-none absolute z-10 bg-ink px-1.5 py-0.5 font-sans text-xs leading-4 font-bold text-paper outline-1 outline-panel ${className}`}>
      {k}
    </kbd>
  );
}

/** The key that does what the button it's in does, after its words, always shown: on the recording page, which is read from
 * the turntable. */
export function KeyShown({ k }: { k: string }) {
  return <kbd aria-hidden className="border border-current px-1 font-sans text-xs leading-4 font-bold">{k}</kbd>;
}
