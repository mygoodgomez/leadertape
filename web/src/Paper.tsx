// The page's paper, alive: the moving dots behind everything, drawn by moving-paper.js (which says how, and is
// leadertape.app's too), in moving-paper.css's canvas and characters, as the page's colours change.
//
// The static is only on the pages that are somewhere to rest, Rips and To review (and before the first rip, its
// No rips yet): on New rip and a rip's own pages, where the person is recording, listening or checking tracks, it
// would be a distraction, and there's only the haze.
//
// Under the system's Reduce motion there's none of it, and the CSS's still dots stay. Whether the window is the one
// in use or not, the dots are the same. The app's panels are opaque, so it shows only where the still dots did:
// margins and empty space.

import { useEffect, useRef } from "react";
import { movingPaper } from "./moving-paper.js";
import { useTheme } from "./theme";
import { useReducedMotion } from "./Ticker";

/** The moving dots, behind everything (`.paper` and `.paper-static`, moving-paper.css's); none under Reduce
 * motion. `characters`: the static too, not the haze alone. */
export function Paper({ characters }: { characters: boolean }) {
  const reduced = useReducedMotion();
  const { scheme } = useTheme();
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const staticRef = useRef<HTMLDivElement>(null);
  const colourChanged = useRef<() => void>(() => {});
  const withCharacters = useRef(characters);
  withCharacters.current = characters;

  useEffect(() => colourChanged.current(), [scheme]);

  useEffect(() => {
    const canvas = canvasRef.current, noise = staticRef.current;
    if (!canvas || !noise) return;
    const paper = movingPaper(canvas, noise, () => withCharacters.current);
    colourChanged.current = paper.recolour;
    return () => {
      colourChanged.current = () => {};
      paper.stop();
    };
  }, [reduced]);

  if (reduced) return null;
  return (
    <>
      <canvas ref={canvasRef} className="paper" aria-hidden />
      <div ref={staticRef} className="paper-static" aria-hidden />
    </>
  );
}
