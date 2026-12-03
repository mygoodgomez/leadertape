import { StrictMode, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import { api, online } from "./api";
import { Home } from "./Home";
import { JobPage } from "./JobPage";
import { useRoute } from "./nav";
import { SettingsPage } from "./Settings";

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
    <div role="status" className="sticky top-0 z-20 bg-zinc-900 px-5 py-2.5 text-center text-sm text-white dark:bg-zinc-100 dark:text-zinc-900">
      vinylrip isn't running. Start it again with <code className="font-mono">vinylrip serve</code>; this page reconnects by itself.
    </div>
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
      <OfflineBanner />
      <div key={reconnects} className="mx-auto max-w-3xl px-5 pt-8 pb-32 sm:px-8 sm:pt-12">
        {route.page === "rip" ? <JobPage key={route.id} id={route.id} />
          : route.page === "settings" ? <SettingsPage /> : <Home />}
      </div>
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
