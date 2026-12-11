// The frame every page sits in, as a Mac app's window: a title bar along the top (the sidebar toggle, the mark,
// what's running), a sidebar on the left (New rip, Rips, To review, the recent rips, the interface, Settings),
// and the page beside it, which scrolls by itself over an action bar that doesn't. The window as a whole never
// scrolls.
//
//   ┌──────────────────────────────────────────────────────────────┐
//   │ title bar: sidebar toggle · vinylrip · what's running        │  38px
//   ├───────────┬───────────────────────────────────┬──────────────┤
//   │ sidebar   │ the page: scrolls by itself       │ inspector    │
//   │ 250px     │                                   │ 300px        │
//   │           ├───────────────────────────────────┤ (`Inspector`)│
//   │           │ action bar: 52px (`ActionBar`)    │              │
//   └───────────┴───────────────────────────────────┴──────────────┘
//
// Laid out for a window 1100px wide or more. Narrower, the sidebar hides itself, and the toggle opens it over
// the page.

import { createContext, useContext, useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { createPortal } from "react-dom";
import { doing, refreshActivity, ripName, useActivity, useTakeSeconds } from "./activity";
import { api, online, type AppSettings, type RipSummary, type System } from "./api";
import { askInterfaces, useInterfaces } from "./interfaces";
import { host } from "./host";
import { go, type Route } from "./nav";
import { findDevice, khz } from "./Record";
import { Brackets, BRACKETED, Cover, Icon, Label, Spinner, StatusChip, Stripes, cx, duration } from "./ui";

// --- the sidebar's state -------------------------------------------------------------------------------

const KEY = "vinylrip.sidebar";
const WIDE = "(min-width: 1100px)";

function storedHidden(): boolean {
  try {
    return localStorage.getItem(KEY) === "hidden";
  } catch {
    return false;                                // private browsing: shown, and not remembered
  }
}

function useWide(): boolean {
  return useSyncExternalStore(
    (on) => {
      const m = window.matchMedia(WIDE);
      m.addEventListener("change", on);
      return () => m.removeEventListener("change", on);
    },
    () => window.matchMedia(WIDE).matches,
  );
}

/** Whether the sidebar shows, and the toggle. Wide, it's shown or hidden as last chosen (kept in this browser).
 * Narrow, it's hidden, and the toggle opens it over the page until a link in it is followed or it's closed. */
function useSidebar(routeKey: string) {
  const wide = useWide();
  const [hidden, setHidden] = useState(storedHidden);
  const [over, setOver] = useState(false);
  useEffect(() => setOver(false), [routeKey, wide]);
  const shown = wide ? !hidden : over;
  const toggle = () => {
    if (!wide) return setOver((o) => !o);
    setHidden((h) => {
      try {
        localStorage.setItem(KEY, h ? "shown" : "hidden");
      } catch {
        /* not kept */
      }
      return !h;
    });
  };
  return { shown, overlay: !wide && over, toggle, close: () => setOver(false) };
}

/** ⌃⌘S shows or hides the sidebar; ⌘, opens Settings. (In the Mac app, its menus will do the same.) */
function useKeys(toggle: () => void) {
  const latest = useRef(toggle);
  latest.current = toggle;
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.metaKey && e.ctrlKey && !e.altKey && e.code === "KeyS") {
        e.preventDefault();
        latest.current();
      } else if (e.metaKey && !e.ctrlKey && !e.altKey && e.key === ",") {
        e.preventDefault();
        go("/settings");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
}

// --- the action bar ------------------------------------------------------------------------------------

const Slot = createContext<{ bar: HTMLElement | null; inspector: HTMLElement | null }>({ bar: null, inspector: null });

/** The page's action bar, at the foot of the frame. Quiet text or a danger link go first, on the left
 * (`mr-auto` on the last of them); then buttons, on the right, the main one last. A page without one has none. */
export function ActionBar({ children }: { children: ReactNode }) {
  const slot = useContext(Slot).bar;
  if (!slot) return null;
  return createPortal(
    <div className="flex min-h-[52px] flex-wrap items-center justify-end gap-x-3 gap-y-2 px-5 py-2">{children}</div>,
    slot,
  );
}

/** The page's inspector, a 300px column at the right of the frame that scrolls by itself (Review's: what applies
 * to the whole rip). A page without one has none. */
export function Inspector({ children }: { children: ReactNode }) {
  const slot = useContext(Slot).inspector;
  return slot ? createPortal(children, slot) : null;
}

// --- the title bar -------------------------------------------------------------------------------------

/** vinylrip's mark: half a record, in pixels, turning into level bars; the one orange for its label.
 *  On a 16-unit grid, so at its title-bar size each square is one pixel. index.html's favicon is the same drawing. */
function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} aria-hidden shapeRendering="crispEdges">
      <path className="fill-ink" d="M6 1h2v1H6zM4 2h2v1H4zM3 3h1v1H3zM2 4h1v2H2zM1 6h1v4H1zM2 10h1v2H2zM3 12h1v1H3zM4 13h2v1H4zM6 14h2v1H6zM9 1h1v14H9zM11 2h1v12h-1zM13 4h1v8h-1z" />
      <rect x="6" y="6" width="2" height="4" className="fill-accent" />
    </svg>
  );
}

/** What's running anywhere, at the right of the title bar, each a link to its rip. */
function Running() {
  const activity = useActivity();
  const seconds = useTakeSeconds(activity);
  const take = activity?.take;
  const job = activity?.running;
  if (!take && !job) return null;
  return (
    <div className="flex min-w-0 shrink items-stretch" aria-live="polite">
      {take && (
        <a href={take.job ? `#/rip/${take.job}` : "#/"} title="The recording: open its rip"
          className="flex shrink-0 items-center gap-2 border-l border-ink px-3 text-xs font-medium tracking-[0.14em] whitespace-nowrap hover:bg-ink/[0.07]">
          {take.phase === "recording" ? (
            <><span aria-hidden className="rec-light size-2 rounded-full bg-accent" /><span>REC</span> <span className="tabular tracking-normal">{duration(seconds ?? 0)}</span></>
          ) : <><Spinner /><span>SAVING</span></>}
        </a>
      )}
      {job && (
        <a href={`#/rip/${job.id}`} title={ripName(job)}
          className="relative flex min-w-0 items-center gap-2 border-l border-ink px-3 text-xs hover:bg-ink/[0.07]">
          <Spinner /><span className="truncate">{doing(job)}</span>
          {job.status === "rendering" && job.overall !== null && <MadeBar fraction={job.overall} />}
        </a>
      )}
    </div>
  );
}

/** How far the files are made, as a thin line along the foot of what's running. The server's answer comes
 * every couple of seconds, so it eases between them. */
function MadeBar({ fraction }: { fraction: number }) {
  const percent = Math.round(fraction * 100);
  return (
    <span role="progressbar" aria-label="Files made" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}
      className="pointer-events-none absolute inset-x-0 bottom-0 h-[3px] bg-ink/10">
      <span className="block h-full bg-accent transition-[width] duration-[2s] ease-linear" style={{ width: `${percent}%` }} />
    </span>
  );
}

function TitleBar({ sidebar, onToggle }: { sidebar: boolean; onToggle: () => void }) {
  return (
    <header className="flex h-[38px] shrink-0 items-stretch border-b border-ink bg-panel">
      {/* In the Mac app, the window's own buttons sit here. */}
      {host.native && <div className="w-[78px] shrink-0" />}
      <button type="button" onClick={onToggle} aria-pressed={sidebar} aria-label="Sidebar"
        title={`${sidebar ? "Hide" : "Show"} the sidebar (⌃⌘S)`} className={cx(BRACKETED, "shrink-0 px-3")}>
        <Brackets><Icon name="sidebar" className="size-4" /></Brackets>
      </button>
      <div className="flex min-w-0 flex-1 items-center gap-3 pr-3">
        <Stripes />
        <a href="#/" className="flex shrink-0 items-center gap-2 text-sm font-bold tracking-tight">
          <Mark className="size-4" /> vinylrip
        </a>
        <Stripes />
      </div>
      <Running />
    </header>
  );
}

/** Says so under the title bar when vinylrip is missing something it needs to rip; nothing when all is well. */
function Health() {
  const [system, setSystem] = useState<System | null>(null);
  useEffect(() => {
    api.system().then(setSystem).catch(() => {});
  }, []);
  if (!system || system.ffmpeg) return null;
  return (
    <div role="status" className="flex shrink-0 items-center gap-2 border-b border-ink bg-panel px-4 py-1.5 text-xs text-accent-ink">
      <span aria-hidden className="size-2 shrink-0 bg-accent" />
      ffmpeg isn't installed (brew install ffmpeg)
    </div>
  );
}

/** Shown while the server doesn't answer; it checks again every few seconds. */
function OfflineBanner() {
  const up = useSyncExternalStore(online.subscribe, online.get);
  useEffect(() => {
    if (up) return;
    const t = setInterval(() => api.system().catch(() => {}), 3000);
    return () => clearInterval(t);
  }, [up]);
  if (up) return null;
  return (
    <div role="status" className="shrink-0 border-b border-ink bg-accent px-5 py-2 text-center text-sm text-white">
      vinylrip isn't running. Start it again with <code className="font-mono">vinylrip serve</code>; this page reconnects by itself.
    </div>
  );
}

// --- the sidebar ---------------------------------------------------------------------------------------

const ITEM = "flex h-[31px] shrink-0 items-center justify-between gap-2 border-b border-line px-3 text-sm transition-colors";
const itemLook = (on: boolean) => cx(ITEM, on ? "bg-ink text-paper" : "hover:bg-ink/[0.05]");

function Count({ n }: { n: number | undefined }) {
  return <span className="tabular text-xs">{n ?? ""}</span>;
}

function RecentRip({ rip, saving, current }: { rip: RipSummary; saving: boolean; current: boolean }) {
  const name = ripName(rip);
  return (
    <li>
      <a href={`#/rip/${rip.id}`} title={name} aria-current={current ? "page" : undefined}
        className={cx("flex items-center gap-3 border-b border-line px-3 py-2.5 transition-colors",
          current ? "bg-ink/[0.07]" : "hover:bg-ink/[0.05]")}>
        <Cover url={rip.art_url} className="size-9" />
        <span className="flex min-w-0 flex-1 flex-col items-start gap-1">
          <span className="w-full truncate text-sm">{name}</span>
          <StatusChip job={rip} saving={saving} />
        </span>
      </a>
    </li>
  );
}

/** The interface "Record" records from, as the sidebar's foot shows it: the one chosen in Settings (or on New
 * rip), or the Mac's default if that isn't plugged in, as New rip picks it. */
function useInterface(routeKey: string, recording: boolean) {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  // Settings are cheap to ask for: again on every page, so a choice made on New rip or in Settings shows. The
  // interfaces are asked of a recorder process: when the page opens, and when the window comes back to the front
  // (not while something records: the interface is busy, and it can't change without the recording saying so).
  useEffect(() => {
    api.settings().then(setSettings).catch(() => {});
  }, [routeKey]);
  const { devices } = useInterfaces();
  const busy = useRef(recording);
  busy.current = recording;
  useEffect(() => {
    const again = () => !busy.current && askInterfaces();
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, []);
  if (!settings || !devices) return null;
  if (!devices.length) return { name: null, detail: null };
  const choice = { device: settings.record_device, hostapi: settings.record_hostapi, first: settings.record_first, rate: settings.record_rate };
  const dev = findDevice(devices, choice) ?? devices.find((d) => d.default) ?? devices[0];
  const first = dev.name === settings.record_device ? settings.record_first : 1;
  const inputs = dev.channels === 1 ? "Input 1" : `Inputs ${first}–${first + 1}`;
  const rate = dev.name === settings.record_device && settings.record_rate ? settings.record_rate : dev.default_rate;
  return { name: dev.name, detail: [inputs, khz(rate), "24-bit"].join(" · ") };
}

function Sidebar({ route, overlay, onClose }: { route: Route & { key: string }; overlay: boolean; onClose: () => void }) {
  const activity = useActivity();
  const iface = useInterface(route.key, !!activity?.take);
  const savingRip = activity?.take && activity.take.phase !== "recording" ? activity.take.job : null;
  useEffect(() => {
    if (!overlay) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [overlay, onClose]);
  return (
    <nav aria-label="Sidebar"
      className={cx("flex w-[250px] shrink-0 flex-col border-r border-ink bg-panel",
        overlay && "absolute inset-y-0 left-0 z-30")}>
      <a href="#/" className={itemLook(route.page === "new")} aria-current={route.page === "new" ? "page" : undefined}>
        New rip <Icon name="plus" className="size-3.5" />
      </a>
      <a href="#/rips" className={itemLook(route.page === "rips" && !route.only)}
        aria-current={route.page === "rips" && !route.only ? "page" : undefined}>
        Rips <Count n={activity?.rips} />
      </a>
      <a href="#/rips/review" className={itemLook(route.page === "rips" && route.only === "review")}
        aria-current={route.page === "rips" && route.only === "review" ? "page" : undefined}>
        To review <Count n={activity?.to_review} />
      </a>
      <Label className="shrink-0 border-b border-line px-3 pt-4 pb-2">Recent</Label>
      <ul aria-label="Recent" className="min-h-0 flex-1 overflow-y-auto">
        {activity?.recent.map((r) => (
          <RecentRip key={r.id} rip={r} saving={r.id === savingRip} current={route.page === "rip" && route.id === r.id} />
        ))}
      </ul>
      <a href="#/settings/recording" className="block shrink-0 border-t border-dashed border-line-strong px-3 pt-3 pb-2.5 hover:bg-ink/[0.05]"
        title="The interface “Record” records from: change it on New rip or in Settings">
        <Label className="mb-1.5">Interface</Label>
        {iface === null ? <Spinner /> : iface.name === null ? (
          <span className="text-sm text-accent-ink">None found</span>
        ) : (
          <>
            <span className="block truncate text-sm">{iface.name}</span>
            <span className="block truncate text-xs text-mute">{iface.detail}</span>
          </>
        )}
      </a>
      <a href="#/settings" className={cx(itemLook(route.page === "settings"), "border-t border-b-0 border-ink")}
        aria-current={route.page === "settings" ? "page" : undefined}>
        Settings <span className="text-xs" aria-label="⌘ comma">⌘,</span>
      </a>
    </nav>
  );
}

// --- the frame -----------------------------------------------------------------------------------------

export function Shell({ route, children }: { route: Route & { key: string }; children: ReactNode }) {
  const sidebar = useSidebar(route.key);
  const [bar, setBar] = useState<HTMLElement | null>(null);
  const [inspector, setInspector] = useState<HTMLElement | null>(null);
  const main = useRef<HTMLElement>(null);
  useKeys(sidebar.toggle);
  useEffect(() => {
    main.current?.scrollTo(0, 0);
  }, [route.key]);
  useEffect(() => {
    refreshActivity();                           // the counts and the recent list, at once on another page
  }, [route.key]);
  return (
    <div className="flex h-dvh flex-col overflow-hidden">
      <TitleBar sidebar={sidebar.shown} onToggle={sidebar.toggle} />
      <Health />
      <OfflineBanner />
      <div className="relative flex min-h-0 flex-1">
        {sidebar.shown && <Sidebar route={route} overlay={sidebar.overlay} onClose={sidebar.close} />}
        <div className="flex min-w-0 flex-1 flex-col">
          <main ref={main} className="min-h-0 flex-1 overflow-y-auto">
            <Slot.Provider value={{ bar, inspector }}>{children}</Slot.Provider>
          </main>
          <div ref={setBar} className="shrink-0 border-t border-ink bg-panel empty:hidden" />
        </div>
        <aside ref={setInspector} aria-label="Inspector"
          className="w-[300px] shrink-0 overflow-y-auto border-l border-ink bg-panel empty:hidden" />
      </div>
    </div>
  );
}
