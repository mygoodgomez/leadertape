import { StrictMode, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import "./index.css";
import "./theme";   // keeps <html data-theme> right: an OS switch under System, a choice made in another tab
import { online } from "./api";
import { NewRipPage } from "./Home";
import { JobPage } from "./JobPage";
import { useRoute } from "./nav";
import { RipsPage } from "./Rips";
import { SettingsPage } from "./Settings";
import { Shell } from "./Shell";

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
    <Shell route={route}>
      {/* A page that runs down to the action bar (Review's Tracks box) marks its root `data-fill`: then it fills
          the height, with no padding under it. */}
      <div key={reconnects} className={"px-6 pt-6 pb-10 [&>:first-child]:mt-0"
        + " has-[>[data-fill]]:flex has-[>[data-fill]]:min-h-full has-[>[data-fill]]:flex-col has-[>[data-fill]]:pb-0"}>
        {route.page === "rip" ? <JobPage key={route.id} id={route.id} />
          : route.page === "rips" ? <RipsPage only={route.only} />
          : route.page === "settings" ? <SettingsPage pane={route.pane} /> : <NewRipPage />}
      </div>
    </Shell>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
