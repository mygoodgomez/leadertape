// The frame every page sits in, as a Mac app's window: a title bar along the top (the sidebar toggle, the mark,
// what's running), a sidebar on the left (New rip, Rips, To review, the recent rips, the interface, Settings),
// and the page beside it, which scrolls by itself over an action bar that doesn't. The window as a whole never
// scrolls.
//
//   ┌──────────────────────────────────────────────────────────────┐
//   │ title bar: sidebar toggle · Leadertape · what's running        │  38px
//   ├───────────┬───────────────────────────────────┬──────────────┤
//   │ sidebar   │ a rip's bar: 40px (`TopBar`)      │ inspector    │
//   │ 250px     ├───────────────────────────────────┤ 300px        │
//   │           │ the page: scrolls by itself       │              │
//   │           ├───────────────────────────────────┤ (`Inspector`)│
//   │           │ action bar: 52px (`ActionBar`)    │              │
//   └───────────┴───────────────────────────────────┴──────────────┘
//
// Laid out for a window 1100px wide or more. The toggle collapses the sidebar to a strip of icons 30px wide
// (`Rail`). Narrower than 1100px, it's the strip, and the toggle opens it full over the page.

import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import { refreshActivity, useActivity, useTakeSeconds, useTurning } from "./activity";
import { doing } from "./progress";
import { api, online, type AppSettings, type RipSummary, type System } from "./api";
import { Cover } from "./Cover";
import { duration } from "./format";
import { closeOverlay, Slots, toggleSidebar, useSidebar } from "./frame";
import { askInterfaces, khz, savedChoice, useChoiceKept, useInterfaces, willRecordFrom } from "./interfaces";
import { host, useHostEvent, type TitleBarPlace } from "./host";
import { StatusChip } from "./StatusChip";
import { Ticker, useReducedMotion } from "./Ticker";
import { ripLines, ripName } from "./names";
import { go, type Route } from "./nav";
import {
  BRACKETED, Brackets, cx, help, Icon, Label, LoadingInterfaces, Mark, PixelIcon, Sign, Spinner, Stripes, Warn,
} from "./ui";

/** ⌃⌘S makes the sidebar full or collapses it; ⌘, opens Settings. In the Mac app its menus have those keys, and
 * send the page `toggleSidebar` and `navigate` instead: taken here too, they'd happen twice. */
function useKeys() {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (host.native) return;
      if (e.metaKey && e.ctrlKey && !e.altKey && e.code === "KeyS") {
        e.preventDefault();
        toggleSidebar();
      } else if (e.metaKey && !e.ctrlKey && !e.altKey && e.key === ",") {
        e.preventDefault();
        // A field that saves as it's left is left first: going to Settings takes it off the page, and a field
        // taken away is never left.
        (document.activeElement as HTMLElement | null)?.blur();
        go("/settings");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);
  useHostEvent("toggleSidebar", () => toggleSidebar());
}

// --- the title bar -------------------------------------------------------------------------------------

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
        <a href={take.job ? `#/rip/${take.job}` : "#/"} {...help("The recording: open its rip")}
          className="flex shrink-0 items-center gap-2 border-l border-ink px-3 caps whitespace-nowrap hover:bg-hover">
          {take.phase === "starting" || take.phase === "recording" ? (
            <><span aria-hidden className="rec-light size-2 rounded-full bg-accent" /><span>REC</span> <span className="tabular tracking-normal">{duration(seconds ?? 0)}</span></>
          ) : <><Spinner /><span>SAVING</span></>}
        </a>
      )}
      {job && (
        <a href={`#/rip/${job.id}`} {...help(ripName(job))}
          className="relative flex min-w-0 items-center gap-2 border-l border-ink px-3 text-xs hover:bg-hover">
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

const TOGGLE = "sidebar-toggle";

/** What in the title bar is there to click: everywhere else in it, the app moves the window. */
const CLICKABLE = "a, button, input, select, textarea, [role=button], [tabindex]:not([tabindex='-1'])";

/** In the Mac app: tells the app where the title bar is, and where in it the things to click are, whenever they may
 * have moved (the window resized, something running or not, the fonts loaded), at most once a frame. */
function useTitleBarPlace(header: HTMLElement | null) {
  useEffect(() => {
    if (!header || !host.native) return;
    let frame = 0, last = "";
    const tell = () => {
      frame = 0;
      const place: TitleBarPlace = {
        height: Math.round(header.getBoundingClientRect().bottom),
        holes: [...header.querySelectorAll(CLICKABLE)].map((el) => el.getBoundingClientRect())
          .filter((r) => r.width && r.height)
          .map((r) => [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)]),
      };
      const said = JSON.stringify(place);
      if (said !== last) host.titleBar(place);
      last = said;
    };
    const soon = () => { frame ||= requestAnimationFrame(tell); };
    const resized = new ResizeObserver(soon);
    resized.observe(header);
    const changed = new MutationObserver(soon);
    changed.observe(header, { childList: true, subtree: true, attributes: true });
    window.addEventListener("resize", soon);
    document.fonts?.ready.then(soon);
    soon();
    return () => {
      cancelAnimationFrame(frame);
      resized.disconnect();
      changed.disconnect();
      window.removeEventListener("resize", soon);
    };
  }, [header]);
}

/** Whether the app's window is full screen, when its own buttons are gone. */
function useFullScreen(): boolean {
  const [full, setFull] = useState(false);
  useHostEvent("window", (d) => setFull(!!d.fullscreen));
  return full;
}

/** The mark sits in the middle of the window, whatever's running at the right. */
function TitleBar({ sidebar }: { sidebar: boolean }) {
  const [header, setHeader] = useState<HTMLElement | null>(null);
  useTitleBarPlace(header);
  const fullScreen = useFullScreen();
  return (
    <header ref={setHeader} className="grid h-[38px] shrink-0 grid-cols-[minmax(0,1fr)_auto_minmax(0,1fr)] border-b border-ink bg-panel">
      <div className="flex min-w-0 items-stretch">
        {/* In the Mac app, the window's own buttons sit here, but for in full screen, where they're gone. */}
        {host.native && !fullScreen && <div data-window-buttons className="w-[78px] shrink-0" />}
        <button type="button" id={TOGGLE} onClick={toggleSidebar} aria-pressed={sidebar} aria-controls="sidebar"
          aria-label="Sidebar" {...help(`${sidebar ? "Collapse" : "Expand"} the sidebar (⌃⌘S)`)}
          className={cx(BRACKETED, "shrink-0 px-3")}>
          <Brackets><Icon name="sidebar" className="size-4" /></Brackets>
        </button>
        <span className="flex min-w-0 flex-1 items-center pr-3"><Stripes /></span>
      </div>
      {/* In a browser, a link to New rip. In the Mac app, the window's title: a press on it moves the window and a
          double-click zooms it, as on the rest of the bar (a link would be a place to click, which the app leaves to
          the page). */}
      {host.native ? (
        <span data-window-title className="flex cursor-default items-center gap-2 text-sm font-bold tracking-tight">
          <Mark className="size-[16px]" /> Leadertape
        </span>
      ) : (
        <a href="#/" className="flex items-center gap-2 self-center text-sm font-bold tracking-tight">
          <Mark className="size-[16px]" /> Leadertape
        </a>
      )}
      <div className="flex min-w-0 items-stretch">
        <span className="flex min-w-6 flex-1 items-center pl-3 pr-3"><Stripes /></span>
        <Running />
      </div>
    </header>
  );
}

/** Says so under the title bar when Leadertape is missing something it needs to rip, or leaves something saved as
 * it is (settings or rips a newer Leadertape saved, settings it can't read: the activity's `left_alone`); nothing
 * when all is well. */
function Health() {
  const [system, setSystem] = useState<System | null>(null);
  const left = useActivity()?.left_alone ?? [];
  useEffect(() => {
    api.system().then(setSystem).catch(() => {});
  }, []);
  const said = [...(system && !system.ffmpeg ? ["ffmpeg isn't installed (brew install ffmpeg)"] : []), ...left];
  if (!said.length) return null;
  return (
    <div role="status" className="flex shrink-0 flex-col gap-1 border-b border-ink bg-panel px-4 py-2 text-xs">
      {said.map((line) => (
        <Warn key={line} small>{line}</Warn>
      ))}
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
    <div role="status" className="flex shrink-0 items-center gap-3 border-b border-ink bg-panel pr-5 text-sm">
      <Sign kind="look" />
      <p><span className="font-bold">Leadertape isn't running.</span> Start it again with <code className="font-mono">leadertape serve</code>; this page reconnects by itself.</p>
    </div>
  );
}

// --- the sidebar ---------------------------------------------------------------------------------------

const ITEM = "flex h-control shrink-0 items-center justify-between gap-2 border-b border-line px-3 text-sm transition-colors";
const itemLook = (on: boolean) => cx(ITEM, on ? "bg-ink text-paper" : "hover:bg-hover");

function Count({ n }: { n: number | undefined }) {
  return <span className="tabular text-xs">{n ?? ""}</span>;
}

function RecentRip({ rip, saving, current }: { rip: RipSummary; saving: boolean; current: boolean }) {
  const [name, under] = ripLines(rip);
  const turning = useTurning(rip.id);
  // A line too long for the row scrolls while the row is pointed at, or has the keyboard's focus (not a click's).
  const [pointed, setPointed] = useState(false);
  const [focused, setFocused] = useState(false);
  const reduced = useReducedMotion();
  return (
    <li>
      {/* The name in a help balloon only with reduced motion: otherwise a line too long for the row scrolls by
          itself while it's pointed at, and a balloon would only say it again over it. */}
      <a href={`#/rip/${rip.id}`} {...(reduced ? help(ripName(rip)) : {})} aria-current={current ? "page" : undefined}
        onPointerEnter={() => setPointed(true)} onPointerLeave={() => setPointed(false)}
        onFocus={(e) => setFocused(e.currentTarget.matches(":focus-visible"))} onBlur={() => setFocused(false)}
        className={cx("flex items-center gap-2 border-b border-line px-3 py-2 transition-colors",
          current ? "bg-chosen" : "hover:bg-hover")}>
        <Cover url={rip.art_url} className="size-12" turning={turning} />
        {/* (A finished rip has no label: most are, and the ones that need something stand out for it.) */}
        <span className="flex min-w-0 flex-1 flex-col items-start">
          <Ticker text={name} running={pointed || focused} className="w-full text-sm font-bold" />
          {under && <Ticker text={under} running={pointed || focused} className="w-full text-xs text-mute" />}
          {rip.status !== "done" && rip.status !== "new" && <span className="mt-1 flex"><StatusChip job={rip} saving={saving} /></span>}
        </span>
      </a>
    </li>
  );
}

/** The interface "Record" records from, as the sidebar's foot shows it: the one chosen in Settings (or on New
 * rip), or the Mac's default if that isn't plugged in, as New rip picks it. */
function useInterface(routeKey: string) {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  // Settings are cheap to ask for: again on every page, so a choice made on New rip or in Settings shows. The
  // interfaces are asked of a recorder process: when the page opens, and when the window comes back to the front,
  // at most every AGAIN_MS (while something records, the server answers with what it last found).
  const kept = useChoiceKept();                  // ...and when New rip changes it
  useEffect(() => {
    api.settings().then(setSettings).catch(() => {});
  }, [routeKey, kept]);
  const { devices } = useInterfaces();
  useEffect(() => {
    let last = Date.now();
    const again = () => {
      if (document.visibilityState !== "visible" || Date.now() - last < AGAIN_MS) return;
      last = Date.now();
      askInterfaces();
    };
    window.addEventListener("focus", again);
    return () => window.removeEventListener("focus", again);
  }, []);
  if (!settings || !devices) return null;
  const will = willRecordFrom(devices, savedChoice(settings));
  if (!will) return { name: null, detail: null };
  const { dev, choice } = will;
  const inputs = dev.channels === 1 ? "Input 1" : `Inputs ${choice.first}–${choice.first + 1}`;
  return { name: dev.name, detail: [inputs, khz(dev.default_rate), "24-bit"].join(" · ") };
}

const AGAIN_MS = 10_000;

/** Close the sidebar that's over the page, and put the keyboard back on its toggle (the sidebar it was in has
 * gone). */
function closeToToggle() {
  closeOverlay();
  document.getElementById(TOGGLE)?.focus();
}

function Sidebar({ route, overlay }: { route: Route & { key: string }; overlay: boolean }) {
  const activity = useActivity();
  const iface = useInterface(route.key);
  // One's recorded at a time, so every rip still without its recording is being saved then (several, if they were left
  // from the last time).
  const saving = activity?.take?.phase === "stopping" || activity?.take?.phase === "saving";
  useEffect(() => {
    if (!overlay) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && closeToToggle();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [overlay]);
  // Over the page, following a link closes it, even to the page already open (its address doesn't change).
  const onClick = (e: React.MouseEvent) => overlay && (e.target as HTMLElement).closest("a") && closeOverlay();
  return (
    <nav id="sidebar" aria-label="Sidebar" onClick={onClick} data-state="full"
      className={cx("flex w-[250px] shrink-0 flex-col border-r border-ink bg-panel",
        overlay && "absolute inset-y-0 left-0 z-30")}>
      <a href="#/" className={itemLook(route.page === "new")} aria-current={route.page === "new" ? "page" : undefined}>
        New rip <Icon name="plus" className="size-3.5" />
      </a>
      <a href="#/rips" className={itemLook(route.page === "rips" && route.tab !== "review")}
        aria-current={route.page === "rips" && route.tab !== "review" ? "page" : undefined}>
        Rips <Count n={activity?.rips} />
      </a>
      <a href="#/rips/review" className={itemLook(route.page === "rips" && route.tab === "review")}
        aria-current={route.page === "rips" && route.tab === "review" ? "page" : undefined}>
        To review <Count n={activity?.to_review} />
      </a>
      <Label className="shrink-0 border-b border-line px-3 pt-4 pb-2">Recent</Label>
      {activity && !activity.recent.length && (
        <p className="shrink-0 px-3 py-3 text-xs text-mute">Nothing yet. Rips show up here as you make them.</p>
      )}
      <ul aria-label="Recent" className="min-h-0 flex-1 overflow-y-auto">
        {activity?.recent.map((r) => (
          <RecentRip key={r.id} rip={r} saving={saving} current={route.page === "rip" && route.id === r.id} />
        ))}
      </ul>
      <a href="#/settings/recording" className="block shrink-0 border-t border-line px-3 py-3 hover:bg-hover"
        {...help("The interface used to record from. Change it in Settings or on a “New rip”.", true)}>
        <Label className="mb-1">Interface</Label>
        {/* (Two lines, as an interface's name and detail are, so the rips above don't move as it's found.) */}
        {iface === null ? <><LoadingInterfaces /><span aria-hidden className="block text-xs">&nbsp;</span></> : iface.name === null ? (
          <span className="flex items-center gap-2 text-sm"><Icon name="alert" className="size-3.5 shrink-0 text-accent-ink" />None found</span>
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

const CELL = "relative flex h-control shrink-0 items-center justify-center border-b border-line transition-colors";
const cellLook = (on: boolean) => cx(CELL, on ? "bg-ink text-paper" : "hover:bg-hover");

/** The sidebar collapsed: each of its links a square of an icon, the recent rips their covers. The interface
 * isn't shown (Settings has it). Each says what it is when pointed at, and to a screen reader by its name. */
function Rail({ route }: { route: Route }) {
  const activity = useActivity();
  const rips = route.page === "rips" && route.tab !== "review", review = route.page === "rips" && route.tab === "review";
  const toReview = activity?.to_review ?? 0;
  return (
    <nav id="sidebar" aria-label="Sidebar" data-state="collapsed"
      className="flex w-control shrink-0 flex-col border-r border-ink bg-panel">
      <a href="#/" className={cellLook(route.page === "new")} aria-current={route.page === "new" ? "page" : undefined}
        aria-label="New rip" {...help("New rip")}>
        <Icon name="plus" className="size-3.5" />
      </a>
      <a href="#/rips" className={cellLook(rips)} aria-current={rips ? "page" : undefined}
        aria-label="Rips" {...help(activity ? `Rips: ${activity.rips}` : "Rips")}>
        <PixelIcon name="record" />
      </a>
      <a href="#/rips/review" className={cellLook(review)} aria-current={review ? "page" : undefined}
        aria-label={toReview ? `To review, ${toReview} waiting on you` : "To review"}
        {...help(toReview ? `To review: ${toReview} waiting on you` : "To review: nothing waits on you")}>
        <PixelIcon name="eye" />
        {/* Something waits on you: a mark at the corner, as the count says it when full. */}
        {toReview > 0 && <span aria-hidden className={cx("absolute top-[3px] right-[3px] size-[5px]", review ? "bg-paper" : "bg-ink")} />}
      </a>
      <ul aria-label="Recent" className="min-h-0 flex-1 overflow-y-auto">
        {activity?.recent.map((r) => {
          const current = route.page === "rip" && route.id === r.id;
          return (
            <li key={r.id}>
              <a href={`#/rip/${r.id}`} aria-label={ripName(r)} {...help(ripName(r))} aria-current={current ? "page" : undefined}
                className={cx(CELL, current ? "bg-chosen" : "hover:bg-hover")}>
                <Cover url={r.art_url} className="size-[22px]" />
              </a>
            </li>
          );
        })}
      </ul>
      <a href="#/settings" className={cx(cellLook(route.page === "settings"), "border-t border-b-0 border-ink")}
        aria-current={route.page === "settings" ? "page" : undefined} aria-label="Settings" {...help("Settings (⌘,)")}>
        <PixelIcon name="gear" />
      </a>
    </nav>
  );
}

// --- the frame -----------------------------------------------------------------------------------------

export function Shell({ route, children }: { route: Route & { key: string }; children: ReactNode }) {
  const sidebar = useSidebar();
  const [top, setTop] = useState<HTMLElement | null>(null);
  const [bar, setBar] = useState<HTMLElement | null>(null);
  const [inspector, setInspector] = useState<HTMLElement | null>(null);
  const [foot, setFoot] = useState<HTMLElement | null>(null);
  const main = useRef<HTMLElement>(null);
  useKeys();
  useEffect(() => {
    closeOverlay();
    main.current?.scrollTo(0, 0);
    // The keyboard goes to the page (so the arrows and Page Down scroll it, and a screen reader hears it's
    // changed), unless the page has put it somewhere itself.
    const at = document.activeElement;
    if (!at || at === document.body || at.closest("#sidebar")) main.current?.focus({ preventScroll: true });
  }, [route.key]);
  useEffect(() => {
    refreshActivity();                           // the counts and the recent list, at once on another page
  }, [route.key]);
  return (
    <div className="flex h-dvh flex-col overflow-hidden">
      <TitleBar sidebar={sidebar.full} />
      <Health />
      <OfflineBanner />
      <div className="relative flex min-h-0 flex-1">
        {/* Full over the page, the strip's room is kept, so the page doesn't move under it. */}
        {sidebar.overlay && <div aria-hidden className="w-control shrink-0 border-r border-ink bg-panel" />}
        {sidebar.full ? <Sidebar route={route} overlay={sidebar.overlay} /> : <Rail route={route} />}
        {/* Over the page, a click beside it closes it. */}
        {sidebar.overlay && <div aria-hidden className="absolute inset-0 z-20" onClick={closeOverlay} />}
        <div className="flex min-w-0 flex-1 flex-col">
          <div ref={setTop} className="@container shrink-0 border-b border-ink bg-panel empty:hidden" />
          <main ref={main} tabIndex={-1} className="min-h-0 flex-1 overflow-y-auto outline-none">
            <Slots.Provider value={{ top, bar, inspector, foot }}>{children}</Slots.Provider>
          </main>
          <div ref={setBar} className="shrink-0 border-t border-ink bg-panel empty:hidden" />
        </div>
        <aside aria-label="Inspector" className="flex w-[300px] shrink-0 flex-col border-l border-ink bg-panel has-[>:first-child:empty]:hidden">
          <div ref={setInspector} className="min-h-0 flex-1 overflow-y-auto" />
          <div ref={setFoot} className="shrink-0" />
        </aside>
      </div>
    </div>
  );
}
