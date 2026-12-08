import { StrictMode, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import "./theme";   // keeps <html data-theme> right: an OS switch under System, a choice made in another tab
import { doing, ripName, useActivity, useTakeSeconds } from "./activity";
import { api, online, type System } from "./api";
import { NewRipPage } from "./Home";
import { JobPage } from "./JobPage";
import { go, openRip, useOpenRip, useRoute, type Route } from "./nav";
import { RipsPage } from "./Rips";
import { SettingsPage } from "./Settings";
import { Icon, Spinner, cx, duration } from "./ui";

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
    <div role="status" className="border-b border-ink bg-accent px-5 py-2 text-center text-sm text-white">
      vinylrip isn't running. Start it again with <code className="font-mono">vinylrip serve</code>; this page reconnects by itself.
    </div>
  );
}

/** vinylrip's mark: half a record, in pixels, turning into level bars; the one orange for its label.
 *  On a 16-unit grid, so at its menu-bar size each square is one pixel. index.html's favicon is the same drawing. */
function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} aria-hidden shapeRendering="crispEdges">
      <path className="fill-ink" d="M6 1h2v1H6zM4 2h2v1H4zM3 3h1v1H3zM2 4h1v2H2zM1 6h1v4H1zM2 10h1v2H2zM3 12h1v1H3zM4 13h2v1H4zM6 14h2v1H6zM9 1h1v14H9zM11 2h1v12h-1zM13 4h1v8h-1z" />
      <rect x="6" y="6" width="2" height="4" className="fill-accent" />
    </svg>
  );
}

/** Says so in the menu bar when vinylrip is missing something it needs to rip; nothing when all is well. */
function Health() {
  const [system, setSystem] = useState<System | null>(null);
  useEffect(() => {
    api.system().then(setSystem).catch(() => {});
  }, []);
  if (!system) return null;
  const missing = [
    !system.ffmpeg && "ffmpeg isn't installed (brew install ffmpeg)",
  ].filter(Boolean) as string[];
  if (!missing.length) return null;
  return (
    <div className="flex min-w-0 items-center gap-2 border-l border-ink px-3 text-xs" title={missing.join(" · ")}>
      <span className="size-2 shrink-0 bg-accent" />
      <span className="hidden truncate text-accent-ink sm:inline">{missing.join("; ")}</span>
    </div>
  );
}

// On a phone everything but the open rip's tab keeps its width; that one is cut short (its name in full on hover).
const TAB = "flex min-w-0 items-center border-r border-ink px-3 text-sm whitespace-nowrap transition-colors";
const tabLook = (on: boolean) => cx(TAB, on ? "bg-ink text-paper" : "hover:bg-ink/[0.07]");

/** The open rip's tab, named after the record, with a button to close it. Gone once the rip is. */
function OpenRipTab({ on }: { on: boolean }) {
  const id = useOpenRip();
  const activity = useActivity();
  const job = activity?.open?.id === id ? activity.open : null;
  useEffect(() => {
    if (id && activity?.asked === id && activity.open === null) openRip.set(null);     // deleted
  }, [id, activity]);
  if (!id || !job) return null;
  const name = ripName(job);
  return (
    <div className={cx(tabLook(on), "max-w-[16rem] gap-1 pr-1")}>
      <a href={`#/rip/${id}`} className="min-w-0 truncate" title={name}>{name}</a>
      <button type="button" aria-label={`Close ${name}`} title="Close this tab (the rip stays under Rips)"
        className={cx("grid size-6 shrink-0 place-items-center", on ? "hover:bg-paper/20" : "text-mute hover:text-ink")}
        onClick={() => {
          openRip.set(null);
          if (on) go("/rips");
        }}>
        <Icon name="close" className="size-3" />
      </button>
    </div>
  );
}

/** What's running anywhere, on the right of the menu bar, each a link to its rip. */
function Running() {
  const activity = useActivity();
  const seconds = useTakeSeconds(activity);
  const take = activity?.take;
  const job = activity?.running;
  return (
    <div className="ml-auto flex min-w-0 items-stretch max-sm:shrink-0" aria-live="polite">
      {take && (
        <a href={take.job ? `#/rip/${take.job}` : "#/"} title="The take recording: open its rip"
          className="flex shrink-0 items-center gap-2 border-l border-ink px-2 text-xs font-medium tracking-[0.14em] whitespace-nowrap hover:bg-ink/[0.07] sm:px-3">
          {take.phase === "recording" ? (
            <><span aria-hidden className="rec-light size-2 rounded-full bg-accent" /><span className="max-sm:sr-only">REC</span> <span className="tabular tracking-normal">{duration(seconds ?? 0)}</span></>
          ) : <><Spinner /><span className="max-sm:sr-only">SAVING</span></>}
        </a>
      )}
      {job && (
        <a href={`#/rip/${job.id}`} title={ripName(job)}
          className="relative flex min-w-0 shrink-0 items-center gap-2 border-l border-ink px-3 text-xs hover:bg-ink/[0.07] sm:shrink">
          <Spinner /><span className="truncate max-sm:sr-only">{doing(job)}</span>
          {job.status === "rendering" && job.overall !== null && <MadeBar fraction={job.overall} />}
        </a>
      )}
    </div>
  );
}

/** How far the files are made, as a thin line along the foot of what's running: it shows at phone width too,
 * where the words don't. The server's answer comes every couple of seconds, so it eases between them. */
function MadeBar({ fraction }: { fraction: number }) {
  const percent = Math.round(fraction * 100);
  return (
    <span role="progressbar" aria-label="Files made" aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}
      className="pointer-events-none absolute inset-x-0 bottom-0 h-[3px] bg-ink/10">
      <span className="block h-full bg-accent transition-[width] duration-[2s] ease-linear" style={{ width: `${percent}%` }} />
    </span>
  );
}

/** The menu bar: New rip, Rips, the open rip, Settings; what's running; anything vinylrip is missing. */
function MenuBar({ page }: { page: Route["page"] }) {
  return (
    <header className="sticky top-0 z-20 border-b border-ink bg-panel">
      <nav className="flex h-9 items-stretch">
        <a href="#/" className="flex items-center gap-2 border-r border-ink px-3 text-sm font-bold tracking-tight">
          <Mark className="size-4" /> <span className="hidden sm:inline">vinylrip</span>
        </a>
        <a href="#/" className={cx(tabLook(page === "new"), "shrink-0")}>New rip</a>
        <a href="#/rips" className={cx(tabLook(page === "rips"), "shrink-0")}>Rips</a>
        <OpenRipTab on={page === "rip"} />
        <a href="#/settings" className={cx(tabLook(page === "settings"), "shrink-0")}>Settings</a>
        <Running />
        <Health />
      </nav>
      <OfflineBanner />
    </header>
  );
}

/** Counts reconnections, so the page loads afresh once the server is back. Edits are saved as they're
 * made, so nothing is lost but the zoom. */
function useReconnects() {
  const up = useSyncExternalStore(online.subscribe, online.get);
  const [count, setCount] = useState(0);
  const was = useRef(up);
  useEffect(() => {
    if (up && !was.current) setCount((c) => c + 1);
    was.current = up;
  }, [up]);
  return count;
}

function App() {
  const route = useRoute();
  const reconnects = useReconnects();
  return (
    <>
      <MenuBar page={route.page} />
      <div key={reconnects} className="px-4 pt-6 pb-32 sm:px-8 sm:pt-8">
        {route.page === "rip" ? <JobPage key={route.id} id={route.id} />
          : route.page === "rips" ? <RipsPage />
          : route.page === "settings" ? <SettingsPage /> : <NewRipPage />}
      </div>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
