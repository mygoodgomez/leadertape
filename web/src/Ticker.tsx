// A line of text that, when it doesn't fit, scrolls as a MiniDisc deck's display does: one character a step,
// round and round, with " // " between its end and its start again.

import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { cx } from "./ui";

const GAP = " // ";        // no-break spaces: an ordinary space at the end of the line would be dropped
const RATE = 6.5;                     // characters a second: a calm reading pace
const PAUSE_MS = 600;                 // before it moves, so pointing past a row on the way elsewhere doesn't set it off
const HOLD_MS = 1000;                 // back at the start after each lap, so the start can be read before it moves on

// The system's Reduce motion, as last told: `still.matches` is read here only, once and then as it changes. Read
// anywhere else (a render, say) between the setting changing and the browser telling its listeners, Chromium takes
// the change as already seen and tells none of them: a row drawn in between saw it, but the rest of the sidebar
// didn't until it happened to be drawn again (a long name kept scrolling, with no help balloon).
const still = window.matchMedia("(prefers-reduced-motion: reduce)");
let reducedNow = still.matches;
const told = new Set<() => void>();
still.addEventListener("change", (e) => {
  reducedNow = e.matches;
  told.forEach((changed) => changed());
});
const subscribe = (changed: () => void) => {
  told.add(changed);
  return () => { told.delete(changed); };
};

/** Whether motion is to be kept down (the system's Reduce motion), as it changes. */
export function useReducedMotion() {
  return useSyncExternalStore(subscribe, () => reducedNow);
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
  // from outside the font (a Japanese title, say) still brings it round to exactly where it began. Each lap ends
  // held there for HOLD_MS, then goes round again from the start, which looks the same: the first lap sets off
  // after PAUSE_MS, each after it after the hold. Scripted, as a CSS animation can't hold for a set time when
  // the lap's own length is the name's.
  const chars = Array.from(text.replace(/\s+/g, " ")).length + Array.from(GAP).length;
  useLayoutEffect(() => {
    const el = strip.current;
    if (!moving || !el?.animate) return;
    const lap = el.getBoundingClientRect().width / 2, move = (chars / RATE) * 1000;
    const animation = el.animate([
      { transform: "translateX(0)", easing: `steps(${chars})` },
      { transform: `translateX(${-lap}px)`, offset: move / (move + HOLD_MS) },
      { transform: `translateX(${-lap}px)` },
    ], { duration: move + HOLD_MS, iterations: Infinity });
    return () => animation.cancel();
  }, [moving, text, chars]);

  return (
    <span ref={box} data-ticker={moving ? "moving" : over ? "cut" : "fits"}
      className={cx("block min-w-0 overflow-hidden whitespace-nowrap", !moving && "text-ellipsis", className)}>
      {moving ? (
        <span ref={strip} className="ticker inline-block">
          <span ref={shown}>{text}</span>
          <span aria-hidden>{GAP + text + GAP}</span>
        </span>
      ) : (
        <span ref={shown}>{text}</span>
      )}
    </span>
  );
}
