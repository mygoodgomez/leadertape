import { StrictMode, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import "./theme";   // keeps <html data-theme> right: an OS switch under System, a choice made in another tab
import { api, online, type System } from "./api";
import { Home } from "./Home";
import { JobPage } from "./JobPage";
import { RecordPage } from "./Record";
import { useRoute } from "./nav";
import { SettingsPage } from "./Settings";
import { cx } from "./ui";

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

/** vinylrip's mark: a record, in line, on an ink square. */
function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} aria-hidden>
      <rect width="16" height="16" className="fill-ink" />
      <circle cx="8" cy="8" r="5.5" fill="none" className="stroke-paper" strokeWidth="0.75" />
      <circle cx="8" cy="8" r="3.25" fill="none" className="stroke-paper" strokeWidth="0.5" strokeDasharray="0.75 0.75" />
      <rect x="7" y="7" width="2" height="2" className="fill-accent" />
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
    <div className="ml-auto flex min-w-0 items-center gap-2 border-l border-ink px-3 text-xs" title={missing.join(" · ")}>
      <span className="size-2 shrink-0 bg-accent" />
      <span className="hidden truncate text-accent-ink sm:inline">{missing.join("; ")}</span>
    </div>
  );
}

/** The menu bar: the pages, and anything vinylrip is missing. */
function MenuBar({ page }: { page: "home" | "rip" | "record" | "settings" }) {
  const tab = (on: boolean) => cx("flex items-center border-r border-ink px-3 text-sm transition-colors",
    on ? "bg-ink text-paper" : "hover:bg-ink/[0.07]");
  return (
    <header className="sticky top-0 z-20 border-b border-ink bg-panel">
      <nav className="flex h-9 items-stretch">
        <a href="#/" className="flex items-center gap-2 border-r border-ink px-3 text-sm font-bold tracking-tight">
          <Mark className="size-4" /> vinylrip
        </a>
        <a href="#/" className={tab(page === "home" || page === "rip")}>Rips</a>
        <a href="#/record" className={tab(page === "record")}>Record</a>
        <a href="#/settings" className={tab(page === "settings")}>Settings</a>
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
          : route.page === "settings" ? <SettingsPage /> : route.page === "record" ? <RecordPage /> : <Home />}
      </div>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
