import { StrictMode, useEffect, useRef, useState, useSyncExternalStore } from "react";
import { createRoot } from "react-dom/client";
import { Balloons } from "./Balloons";
import "./index.css";
import "./focus";   // a clicked button has the focus in Safari too
import "./overscroll";   // a page that fits the window doesn't spring when scrolled
import "./theme";   // keeps <html data-theme> right: an OS switch under System, a choice made in another tab
import { online } from "./api";
import { host, onHost, undoInField } from "./host";
import { NewRipPage } from "./Home";
import { JobPage } from "./JobPage";
import { useRoute } from "./nav";
import { Paper } from "./Paper";
import { RipsPage } from "./Rips";
import { SettingsPage } from "./Settings";
import { Shell } from "./Shell";
import { useTheme } from "./theme";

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

// What the Mac app sends the page that isn't any one part's: the address to go to (a menu, a notification clicked,
// a file opened), and Edit › Undo in a text field (Review undoes its own edits: see Review.tsx).
onHost("navigate", ({ hash }) => {
  if (typeof hash !== "string" || !hash.startsWith("#/")) return;
  // A field that saves as it's left is left first, as for ⌘, in a browser (Shell.tsx): going elsewhere takes it off
  // the page, and a field taken away is never left.
  (document.activeElement as HTMLElement | null)?.blur();
  location.hash = hash;
});
onHost("undo", () => undoInField());

/** The page's stylesheet has loaded, which names its fonts: this can run before it has. (Under Vite there's none to wait
 * for.) */
function styled(): Promise<unknown> {
  const coming = [...document.querySelectorAll<HTMLLinkElement>('link[rel="stylesheet"]')].filter((link) => !link.sheet);
  return Promise.all(coming.map((link) => new Promise((done) => {
    link.addEventListener("load", done);
    link.addEventListener("error", done);
  })));
}

/** The title bar's name can be drawn in the page's font. Asked for by name: `document.fonts.ready` is ready already
 * while nothing laid out has asked for a font yet. One that doesn't load, or takes a second, holds nothing up. */
function titleFont(): Promise<unknown> {
  return Promise.race([
    styled().then(() => document.fonts.load('700 1rem "JetBrains Mono Variable"', "Leadertape")),
    new Promise((done) => setTimeout(done, 1000)),
  ]).catch(() => {});
}

/** Tells the Mac app what it needs to know of the page as a whole: that it has drawn, its title in its own font (the
 * app's launch screen lands its mark and name on it, and goes), and the theme chosen, at once and as it changes (the
 * window's own parts follow it). */
function ToTheApp() {
  const { choice } = useTheme();
  useEffect(() => host.themeChanged(choice), [choice]);
  useEffect(() => {
    let here = true;
    titleFont().then(() => { if (here) host.ready(); });
    return () => { here = false; };
  }, []);
  return null;
}

function App() {
  const route = useRoute();
  const reconnects = useReconnects();
  return (
    <>
      <Paper characters={route.page === "rips"} />
      <Shell route={route}>
        <div key={reconnects} className="px-6 pt-6 pb-8 has-[>[data-review]]:px-5 has-[>[data-review]]:pt-4 [&>:first-child]:mt-0">
          {route.page === "rip" ? <JobPage key={route.id} id={route.id} />
            : route.page === "rips" ? <RipsPage tab={route.tab} />
            : route.page === "settings" ? <SettingsPage pane={route.pane} /> : <NewRipPage />}
        </div>
      </Shell>
      <Balloons />
      <ToTheApp />
    </>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
