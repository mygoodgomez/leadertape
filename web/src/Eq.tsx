// The EQ: a high shelf drawn over a live spectrum of what's playing. Drag the dot sideways for where the
// shelf starts and up or down to boost or cut the highs. It's heard at once (the player runs the same
// filter ffmpeg will) and saved when you let go; it's applied to every track when the MP3s are made.

import { useEffect, useLayoutEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import type { EqSettings } from "./api";
import { player } from "./player";
import { Button, Switch, Tip, cx } from "./ui";

const F_LO = 20, F_HI = 20000;          // the graph's frequency range
const KNEE = 1000, KNEE_X = 0.2;        // below 1 kHz gets the left fifth; the shelf's range the rest
const HZ = [1000, 16000] as const;      // where the shelf can go (as the server allows)
const DB = [-6, 4] as const;            // how far it can cut or boost (as the server allows)
const SHOWN = [5, -7] as const;         // the curve's scale (dB), top to bottom
const PAD_TOP = 10, PAD_BOTTOM = 22;    // room above, and below for the frequencies
const SPECTRUM = [-100, -10] as const;  // the spectrum's scale (dBFS), bottom to top
const HEIGHT = 190;
const DEFAULT = { hz: 6000, db: 0 };
const TIP = "A high shelf over a live spectrum of what's playing. Drag the dot sideways for where the shelf starts, and up "
  + "or down to boost or cut the highs; double-click it to go flat. You hear it straight away on Original and Cleaned; "
  + "switch it off to compare. It's applied to every track, before the loudness, when the MP3s are made.";

/** The high shelf's gain (dB) at f: the RBJ cookbook shelf with a slope of 1, as in the browser and ffmpeg. */
export function shelfDb(f: number, hz: number, db: number, sr = 48000) {
  const A = 10 ** (db / 40), w0 = (2 * Math.PI * hz) / sr, cw = Math.cos(w0);
  const alpha = (Math.sin(w0) / 2) * Math.SQRT2, rA = Math.sqrt(A);
  const b = [A * (A + 1 + (A - 1) * cw + 2 * rA * alpha), -2 * A * (A - 1 + (A + 1) * cw), A * (A + 1 + (A - 1) * cw - 2 * rA * alpha)];
  const a = [A + 1 - (A - 1) * cw + 2 * rA * alpha, 2 * (A - 1 - (A + 1) * cw), A + 1 - (A - 1) * cw - 2 * rA * alpha];
  const w = (2 * Math.PI * Math.min(f, sr / 2 - 1)) / sr;
  const mag = (c: number[]) => Math.hypot(c[0] + c[1] * Math.cos(w) + c[2] * Math.cos(2 * w), c[1] * Math.sin(w) + c[2] * Math.sin(2 * w));
  return 20 * Math.log10(mag(b) / mag(a));
}

// Frequency across: logarithmic on each side of 1 kHz, with most of the width above it.
const xOf = (f: number, width: number) => (f <= KNEE
  ? (Math.log(f / F_LO) / Math.log(KNEE / F_LO)) * KNEE_X
  : KNEE_X + (Math.log(f / KNEE) / Math.log(F_HI / KNEE)) * (1 - KNEE_X)) * width;
const fOf = (x: number, width: number) => {
  const t = x / width;
  return t <= KNEE_X ? F_LO * (KNEE / F_LO) ** (t / KNEE_X) : KNEE * (F_HI / KNEE) ** ((t - KNEE_X) / (1 - KNEE_X));
};
const SPAN_Y = HEIGHT - PAD_TOP - PAD_BOTTOM;
const yOfDb = (db: number) => PAD_TOP + ((SHOWN[0] - db) / (SHOWN[0] - SHOWN[1])) * SPAN_Y;
const dbOfY = (y: number) => SHOWN[0] - ((y - PAD_TOP) / SPAN_Y) * (SHOWN[0] - SHOWN[1]);
const clamp = (v: number, [lo, hi]: readonly [number, number]) => Math.min(Math.max(v, lo), hi);
const khz = (hz: number) => `${(hz / 1000).toFixed(1)} kHz`;

export function EqPanel({ eq, live, onChange }: {
  eq: EqSettings | null;            // as saved (null: off)
  live: boolean;                    // whether what's playing is heard with the EQ (not for Removed)
  onChange: (eq: EqSettings | null) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(0);
  // The shelf as shown: the saved one, or where it's being dragged, or (while off) where it was last.
  const [draft, setDraft] = useState(eq ? { hz: eq.high_shelf_hz, db: eq.high_shelf_db } : DEFAULT);
  const [dragging, setDragging] = useState(false);
  const on = eq !== null || dragging;

  useEffect(() => {
    if (eq && !dragging) setDraft({ hz: eq.high_shelf_hz, db: eq.high_shelf_db });
  }, [eq?.high_shelf_hz, eq?.high_shelf_db]); // eslint-disable-line react-hooks/exhaustive-deps

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  // Drawn every frame: the spectrum moves while something plays.
  const state = useRef({ draft, on, dragging });
  state.current = { draft, on, dragging };
  useEffect(() => {
    const el = canvas.current;
    if (!el || !width) return;
    const dpr = window.devicePixelRatio || 1;
    el.width = Math.round(width * dpr);
    el.height = Math.round(HEIGHT * dpr);
    el.style.width = `${width}px`;
    el.style.height = `${HEIGHT}px`;
    const ctx = el.getContext("2d")!;
    let bins: Float32Array<ArrayBuffer> | null = null;
    let raf = 0;
    const draw = () => {
      const { draft: d, on: isOn, dragging: isDragging } = state.current;
      const dark = matchMedia("(prefers-color-scheme: dark)").matches;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, HEIGHT);
      ctx.font = "10px -apple-system, system-ui, sans-serif";
      ctx.textBaseline = "top";
      // Grid: frequencies across, the curve's dB up the right.
      for (const f of [100, 1000, 2000, 3000, 5000, 7000, 10000, 15000, 20000]) {
        const x = Math.round(xOf(f, width)) + 0.5;
        ctx.fillStyle = dark ? "rgba(255,255,255,0.06)" : "rgba(0,0,0,0.05)";
        if (f < F_HI) ctx.fillRect(x, 0, 1, HEIGHT);
        ctx.fillStyle = dark ? "#71717a" : "#a1a1aa";
        const label = f >= 1000 ? `${f / 1000}k` : `${f}`;
        if (f < F_HI) ctx.fillText(label, x + 3, HEIGHT - 13);
        else {
          ctx.textAlign = "right";
          ctx.fillText(label, width - 4, HEIGHT - 13);
          ctx.textAlign = "left";
        }
      }
      for (const db of [4, 2, 0, -2, -4, -6]) {
        const y = Math.round(yOfDb(db)) + 0.5;
        ctx.fillStyle = db === 0 ? (dark ? "rgba(255,255,255,0.14)" : "rgba(0,0,0,0.12)") : (dark ? "rgba(255,255,255,0.05)" : "rgba(0,0,0,0.04)");
        ctx.fillRect(0, y, width, 1);
        ctx.fillStyle = dark ? "#71717a" : "#a1a1aa";
        ctx.textAlign = "right";
        ctx.fillText(`${db > 0 ? "+" : ""}${db} dB`, width - 4, y + 2);
        ctx.textAlign = "left";
      }
      // The spectrum of what's playing, after the EQ.
      const an = player.analyser;
      if (an) {
        if (!bins || bins.length !== an.frequencyBinCount) bins = new Float32Array(an.frequencyBinCount);
        an.getFloatFrequencyData(bins);
        const perBin = an.context.sampleRate / an.fftSize;
        ctx.beginPath();
        ctx.moveTo(0, HEIGHT);
        for (let x = 0; x <= width; x += 2) {
          const a = Math.max(1, Math.floor(fOf(x, width) / perBin));
          const b = Math.max(a + 1, Math.ceil(fOf(x + 2, width) / perBin));
          let level = -Infinity;
          for (let k = a; k < Math.min(b, bins.length); k++) level = Math.max(level, bins[k]);
          const t = (clamp(level, SPECTRUM) - SPECTRUM[0]) / (SPECTRUM[1] - SPECTRUM[0]);
          ctx.lineTo(x, HEIGHT - t * HEIGHT);
        }
        ctx.lineTo(width, HEIGHT);
        ctx.closePath();
        ctx.fillStyle = dark ? "rgba(161,161,170,0.25)" : "rgba(82,82,91,0.16)";
        ctx.fill();
      }
      // The shelf's curve, and its handle.
      const colour = isOn ? (dark ? "#34d399" : "#059669") : (dark ? "#52525b" : "#a1a1aa");
      ctx.beginPath();
      for (let x = 0; x <= width; x += 2) {
        const y = yOfDb(isOn ? shelfDb(fOf(x, width), d.hz, d.db) : 0);
        if (x) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      }
      ctx.strokeStyle = colour;
      ctx.lineWidth = 2;
      ctx.setLineDash(isOn ? [] : [4, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
      const hx = xOf(d.hz, width), hy = yOfDb(isOn ? d.db / 2 : 0);   // on the curve: half the gain at the shelf
      ctx.beginPath();
      ctx.arc(hx, hy, isDragging ? 8 : 7, 0, 2 * Math.PI);
      ctx.fillStyle = colour;
      ctx.fill();
      ctx.lineWidth = 2;
      ctx.strokeStyle = dark ? "#18181b" : "#ffffff";
      ctx.stroke();
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [width]);

  const fromPointer = (e: ReactPointerEvent<HTMLCanvasElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    return {
      hz: Math.round(clamp(fOf(e.clientX - r.left, r.width), HZ) / 100) * 100,
      db: Math.round(clamp(2 * dbOfY(e.clientY - r.top), DB) * 2) / 2,
    };
  };
  const nearHandle = (e: ReactMouseEvent<HTMLCanvasElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const dx = e.clientX - r.left - xOf(draft.hz, r.width), dy = e.clientY - r.top - yOfDb(on ? draft.db / 2 : 0);
    const touch = "pointerType" in e && e.pointerType === "touch";
    return Math.hypot(dx, dy) <= (touch ? 24 : 14);
  };
  const hear = (d: { hz: number; db: number }) => player.setEq(d.hz, live ? d.db : 0);
  const save = (d: { hz: number; db: number } | null) =>
    onChange(d && { high_shelf_hz: d.hz, high_shelf_db: d.db });

  return (
    <div className="min-w-0">
      {/* One fixed-height row, with Flat always taking its space, so nothing below moves as it comes and goes. */}
      <div className="flex h-7 items-center gap-3">
        <Tip tip={TIP} className="text-sm font-medium">EQ</Tip>
        <Switch label="EQ" checked={eq !== null} onChange={(v) => save(v ? draft : null)} />
        {on && (
          <span className="tabular truncate text-sm">
            High shelf {draft.db > 0 ? "+" : ""}{draft.db.toFixed(1)} dB above {khz(draft.hz)}
          </span>
        )}
        <Button variant="ghost" className={cx("ml-auto h-7 shrink-0 text-xs", !(eq && draft.db !== 0) && "invisible")}
          onClick={() => save({ ...draft, db: 0 })} tabIndex={eq && draft.db !== 0 ? 0 : -1}>Flat</Button>
      </div>
      <div ref={box} className="mt-3">
        <canvas ref={canvas} className={cx("block touch-none rounded-lg bg-zinc-50 dark:bg-zinc-900/60", dragging ? "cursor-grabbing" : "cursor-default")}
          aria-label="EQ: drag the dot sideways for where the high shelf starts, up or down to boost or cut"
          onPointerDown={(e) => {
            if (!nearHandle(e)) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            setDragging(true);
          }}
          onPointerMove={(e) => {
            if (!dragging) {
              e.currentTarget.style.cursor = nearHandle(e) ? "grab" : "default";
              return;
            }
            const d = fromPointer(e);
            setDraft(d);
            hear(d);
          }}
          onPointerUp={() => {
            if (!dragging) return;
            setDragging(false);
            save(draft);
          }}
          onDoubleClick={(e) => nearHandle(e) && eq && save({ ...draft, db: 0 })} />
      </div>
    </div>
  );
}
