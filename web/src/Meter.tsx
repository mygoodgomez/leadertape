// A play button's meter: three bars, low, mid and high, moving with what's playing (Files.tsx's made files, and
// RecordingBox's recording). Under the pointer the button shows the pause it is instead.

import { useEffect, useRef, useState, type RefObject } from "react";
import { Icon } from "./ui";

// The meter: low, mid and high, each in hard steps, as a 1-bit meter would show them. Each band is its energy
// (summed over its bins), shown against its own average of the last second or so: bass carries far more energy
// than the top end, so on one scale for all three the bass bar would fill and the high one hardly move; and
// against its loudest, a band that's held (a bass line, a chord) would sit full. So a band at its average is
// halfway up, a beat lifts it, and a gap drops it; silence is an empty bar whatever its average.
const METER_BANDS = [[40, 250], [250, 2000], [2000, 12000]] as const;    // Hz
const METER_TICK = 90;          // ms: about 11 times a second
const METER_STEPS = 4;          // above none: five heights in all
const METER_DB_A_STEP = 2;      // dB above or below a band's average for each step up or down
const METER_AVERAGE = 0.1;      // how far a band's average moves to its level each tick: most of the way in a second
const METER_QUIET = -80;        // dB: a band's energy where its bar is empty, however it compares with its average;
                                // from there, a step more for each 6 dB louder at most, so a quiet band (a record's
                                // surface noise between tracks) is shown low, not halfway as its average would have it

const stillQuery = () => window.matchMedia("(prefers-reduced-motion: reduce)");

/** The three bars of a meter of `an` while `sounding` and they can be seen: refs for them, which the meter moves
 * itself, about 11 times a second (not re-rendered each time). Null when there are no bars to show: no analyser,
 * not sounding (yet, or any more), the page is hidden, or motion is reduced (the pause is shown, as it was before
 * there was a meter). Nothing runs while it's null. */
export function useMeter(an: AnalyserNode | null, sounding: boolean) {
  const [still, setStill] = useState(() => stillQuery().matches);
  const [shown, setShown] = useState(() => document.visibilityState === "visible");
  const r0 = useRef<HTMLSpanElement>(null), r1 = useRef<HTMLSpanElement>(null), r2 = useRef<HTMLSpanElement>(null);

  useEffect(() => {
    const q = stillQuery();
    const onStill = () => setStill(q.matches);
    const onShown = () => setShown(document.visibilityState === "visible");
    q.addEventListener("change", onStill);
    document.addEventListener("visibilitychange", onShown);
    return () => {
      q.removeEventListener("change", onStill);
      document.removeEventListener("visibilitychange", onShown);
    };
  }, []);

  const on = !!an && sounding && shown && !still;

  useEffect(() => {
    if (!on || !an) return;
    const bins = new Float32Array(an.frequencyBinCount);
    const perBin = an.context.sampleRate / an.fftSize;
    const average: number[] = METER_BANDS.map(() => NaN);
    const tick = () => {
      an.getFloatFrequencyData(bins);
      METER_BANDS.forEach(([lo, hi], b) => {
        let power = 0;
        for (let k = Math.ceil(lo / perBin); k <= Math.min(hi / perBin, bins.length - 1); k++) power += 10 ** (bins[k] / 10);
        const db = power > 0 ? 10 * Math.log10(power) : -Infinity;
        const most = Math.min(Math.floor((db - METER_QUIET) / 6), METER_STEPS);
        let level = 0;
        if (most > 0) {
          average[b] = Number.isNaN(average[b]) ? db : average[b] + (db - average[b]) * METER_AVERAGE;
          level = Math.min(Math.max(Math.round(METER_STEPS / 2 + (db - average[b]) / METER_DB_A_STEP), 1), most);
        }
        const bar = [r0, r1, r2][b].current;
        if (bar && bar.dataset.level !== String(level)) {
          bar.dataset.level = String(level);
          bar.style.height = `${2 + 3 * level}px`;      // 2 to 14 px, in the button's 26
        }
      });
    };
    tick();
    const timer = setInterval(tick, METER_TICK);
    return () => clearInterval(timer);
  }, [on, an]);

  return on ? [r0, r1, r2] : null;
}

/** The bars, in a play button with the `group` class: hidden under the pointer, where the pause shows instead. */
export function MeterBars({ bars }: { bars: RefObject<HTMLSpanElement | null>[] }) {
  return (
    <>
      <span aria-hidden data-meter className="flex h-3.5 items-end gap-0.5 [grid-area:1/1] group-hover:invisible">
        {bars.map((ref, i) => <span key={i} ref={ref} data-level={0} className="w-[3px] bg-current" style={{ height: 2 }} />)}
      </span>
      <span className="invisible [grid-area:1/1] group-hover:visible"><Icon name="pause" className="size-3" /></span>
    </>
  );
}
