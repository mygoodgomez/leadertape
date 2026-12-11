// What a page puts into the frame (Shell.tsx) around it, and the sidebar's state, kept apart from the frame
// itself so a page (Record's Record and Stop in the action bar, say) and the Mac app's menus (Show Sidebar) can
// use them without importing the frame.

import { createContext, useContext, useSyncExternalStore, type ReactNode } from "react";
import { createPortal } from "react-dom";

// --- the action bar and the inspector -----------------------------------------------------------------

/** Where a page's action bar and inspector go: elements of the frame's, given to the page by the frame. */
export const Slots = createContext<{ bar: HTMLElement | null; inspector: HTMLElement | null }>({ bar: null, inspector: null });

/** The page's action bar, at the foot of the frame. Quiet text or a danger link go first, on the left
 * (`mr-auto` on the last of them); then buttons, on the right, the main one last. A page without one has none. */
export function ActionBar({ children }: { children: ReactNode }) {
  const slot = useContext(Slots).bar;
  if (!slot) return null;
  return createPortal(
    <div className="flex min-h-[52px] flex-wrap items-center justify-end gap-x-3 gap-y-2 px-5 py-2">{children}</div>,
    slot,
  );
}

/** The page's inspector, a 300px column at the right of the frame that scrolls by itself (Review's: what applies
 * to the whole rip). A page without one has none. */
export function Inspector({ children }: { children: ReactNode }) {
  const slot = useContext(Slots).inspector;
  return slot ? createPortal(children, slot) : null;
}

// --- the sidebar's state ------------------------------------------------------------------------------

const KEY = "vinylrip.sidebar";
const WIDE = "(min-width: 1100px)";

function storedHidden(): boolean {
  try {
    return localStorage.getItem(KEY) === "hidden";
  } catch {
    return false;                                // private browsing: shown, and not remembered
  }
}

// Wide, the sidebar is shown or hidden as last chosen (kept in this browser). Narrow, it's hidden, and the toggle
// opens it over the page (`over`) until a link in it is followed or it's closed.
let state = { hidden: storedHidden(), over: false };
const listeners = new Set<() => void>();

function set(next: Partial<typeof state>) {
  state = { ...state, ...next };
  listeners.forEach((l) => l());
}

function subscribe(l: () => void) {
  listeners.add(l);
  const m = window.matchMedia(WIDE);
  m.addEventListener("change", l);
  return () => {
    listeners.delete(l);
    m.removeEventListener("change", l);
  };
}

const wide = () => window.matchMedia(WIDE).matches;

/** Show or hide the sidebar: the toggle, ⌃⌘S, and the Mac app's View › Show Sidebar. */
export function toggleSidebar() {
  if (!wide()) return set({ over: !state.over });
  try {
    localStorage.setItem(KEY, state.hidden ? "shown" : "hidden");
  } catch {
    /* not kept */
  }
  set({ hidden: !state.hidden });
}

/** Close the sidebar opened over the page (narrow). */
export function closeOverlay() {
  if (state.over) set({ over: false });
}

/** Whether the sidebar shows, and whether it's over the page. */
export function useSidebar(): { shown: boolean; overlay: boolean } {
  const s = useSyncExternalStore(subscribe, () => state);
  const isWide = useSyncExternalStore(subscribe, wide);
  return { shown: isWide ? !s.hidden : s.over, overlay: !isWide && s.over };
}
