// What a page puts into the frame (Shell.tsx) around it, and the sidebar's state, kept apart from the frame
// itself so a page (Record's Record and Stop in the action bar, say) and the Mac app's menus (Show Sidebar) can
// use them without importing the frame.

import { createContext, useContext, useSyncExternalStore, type ReactNode } from "react";
import { createPortal } from "react-dom";

// --- the action bar and the inspector -----------------------------------------------------------------

/** Where a page's bars and inspector go: elements of the frame's, given to the page by the frame. */
export const Slots = createContext<{
  top: HTMLElement | null; bar: HTMLElement | null; inspector: HTMLElement | null; foot: HTMLElement | null;
}>({ top: null, bar: null, inspector: null, foot: null });

/** What stays over the page while it scrolls (a rip's bar): as wide as the page, not the inspector beside it. */
export function TopBar({ children }: { children: ReactNode }) {
  const slot = useContext(Slots).top;
  return slot ? createPortal(children, slot) : null;
}

/** The page's action bar, at the foot of the frame. At the `left`, what backs out or takes something away: Cancel, Start
 * again, Delete rip. At the `right`, what goes on, quietest first and the main button last, after at most one short line
 * about it. A page without one has none. */
export function ActionBar({ left, right }: { left?: ReactNode; right?: ReactNode }) {
  const slot = useContext(Slots).bar;
  if (!slot) return null;
  return createPortal(
    <div className="flex min-h-[52px] items-center justify-between gap-x-4 px-5 py-2">
      <div className="-ml-1.5 flex shrink-0 items-center gap-x-2">{left}</div>
      <div className="flex min-w-0 flex-wrap items-center justify-end gap-x-3 gap-y-2">{right}</div>
    </div>,
    slot,
  );
}

/** The page's inspector, a 300px column at the right of the frame that scrolls by itself (Review's: what applies
 * to the whole rip), and its `foot`, which stays under what scrolls, level with the action bar. A page without one has
 * none. */
export function Inspector({ children, foot }: { children: ReactNode; foot?: ReactNode }) {
  const slots = useContext(Slots);
  return <>{slots.inspector && createPortal(children, slots.inspector)}{slots.foot && createPortal(foot, slots.foot)}</>;
}

// --- the sidebar's state ------------------------------------------------------------------------------

const KEY = "leadertape.sidebar";
const WIDE = "(min-width: 1100px)";

function storedCollapsed(): boolean {
  try {
    return ["collapsed", "hidden"].includes(localStorage.getItem(KEY) ?? "");   // ("hidden": as it was kept before)
  } catch {
    return false;                                // private browsing: full, and not remembered
  }
}

// Wide, the sidebar is full or collapsed to a strip of icons as last chosen (kept in this browser). Narrow, it's
// the strip, and the toggle opens it full over the page (`over`) until a link in it is followed or it's closed.
let state = { collapsed: storedCollapsed(), over: false };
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

/** Make the sidebar full or collapse it: the toggle, ⌃⌘S, and the Mac app's View › Show Sidebar. */
export function toggleSidebar() {
  if (!wide()) return set({ over: !state.over });
  try {
    localStorage.setItem(KEY, state.collapsed ? "full" : "collapsed");
  } catch {
    /* not kept */
  }
  set({ collapsed: !state.collapsed });
}

/** Close the sidebar opened over the page (narrow). */
export function closeOverlay() {
  if (state.over) set({ over: false });
}

/** Whether the sidebar is full (or collapsed to its icons), and whether it's full over the page. */
export function useSidebar(): { full: boolean; overlay: boolean } {
  const s = useSyncExternalStore(subscribe, () => state);
  const isWide = useSyncExternalStore(subscribe, wide);
  return { full: isWide ? !s.collapsed : s.over, overlay: !isWide && s.over };
}
