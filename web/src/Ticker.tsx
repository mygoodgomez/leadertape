// A line of text that, when it doesn't fit, scrolls as a MiniDisc deck's display does: one character a step,
// round and round, with " // " between its end and its start again.

import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { cx } from "./ui";

const GAP = " // ";        // no-break spaces: an ordinary space at the end of the line would be dropped
const RATE = 6.5;                     // characters a second: a calm reading pace
const PAUSE_MS = 600;                 // before it moves, so pointing past a row on the way elsewhere doesn't set it off

const still = window.matchMedia("(prefers-reduced-motion: reduce)");
const subscribe = (changed: () => void) => {
  still.addEventListener("change", changed);
  return () => still.removeEventListener("change", changed);
};

/** Whether motion is to be kept down (the system's Reduce motion), as it changes. */
export function useReducedMotion() {
  return useSyncExternalStore(subscribe, () => still.matches);
}

/** `text` on one line, cut short with an ellipsis if it doesn't fit, as `truncate` does. While `running`, if it
 * doesn't fit, it scrolls after a moment, and snaps back when `running` ends. Text that fits never moves.
 * `running` is up to the caller: while a row is pointed at or focused, or all the time.
 *
 * Only the text itself is read out: the second copy, which joins the loop up, is hidden from screen readers.
 * With reduced motion it stays cut short. */
export function Ticker({ text, running, className }: { text: string; running: boolean; className?: string }) {
  const box = useRef<HTMLSpanElement>(null);
  const shown = useRef<HTMLSpanElement>(null);
  const strip = useRef<HTMLSpanElement>(null);
  const [over, setOver] = useState(false);
  const [moving, setMoving] = useState(false);
  const reduced = useReducedMotion();

  // Measured, not guessed from its length: the text's own width against the box's, whenever either changes (the
  // box when it's resized, the text when it changes or the font arrives). The text's span is an inline box, whose
  // width is the whole text's, ellipsis or not and moving or not, so this holds while it scrolls too.
  useLayoutEffect(() => {
    const measure = () => {
      if (box.current && shown.current)
        setOver(shown.current.getBoundingClientRect().width - box.current.getBoundingClientRect().width > 0.01);
    };
    measure();
    const resized = new ResizeObserver(measure);
    resized.observe(box.current!);
    document.fonts?.ready.then(measure);
    return () => resized.disconnect();
  }, [text]);

  const go = running && over && !reduced;
  useEffect(() => {
    setMoving(false);
    if (!go) return;
    const wait = window.setTimeout(() => setMoving(true), PAUSE_MS);
    return () => window.clearTimeout(wait);
  }, [go, text]);

  // One step is one character: the strip is the text and the gap twice over, so half its width is one lap, the
  // point at which it looks as it did at the start. Half its width rather than so many `ch`, so a character
  // from outside the font (a Japanese title, say) still brings it round to exactly where it began.
  const chars = Array.from(text.replace(/\s+/g, " ")).length + Array.from(GAP).length;
  useLayoutEffect(() => {
    if (moving && strip.current)
      strip.current.style.setProperty("--ticker-lap", `${strip.current.getBoundingClientRect().width / 2}px`);
  }, [moving, text]);

  return (
    <span ref={box} data-ticker={moving ? "moving" : over ? "cut" : "fits"}
      className={cx("block min-w-0 overflow-hidden whitespace-nowrap", !moving && "text-ellipsis", className)}>
      {moving ? (
        <span ref={strip} className="ticker inline-block"
          style={{ animationDuration: `${chars / RATE}s`, animationTimingFunction: `steps(${chars})` }}>
          <span ref={shown}>{text}</span>
          <span aria-hidden>{GAP + text + GAP}</span>
        </span>
      ) : (
        <span ref={shown}>{text}</span>
      )}
    </span>
  );
}
