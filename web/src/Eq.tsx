// The EQ: a low shelf, a bell and a high shelf, drawn over a live spectrum of what's playing. Drag a dot
// sideways for its frequency and up or down to boost or cut; scroll over the bell's dot to make it wider
// or narrower. It's heard at once (the player runs the same filters ffmpeg will) and saved when you let
// go; it's applied to every track when the MP3s are made.

import { useEffect, useLayoutEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import type { EqSettings } from "./api";
import { FLAT, player } from "./player";
import { Button, Icon, Switch, Tip, cx } from "./ui";

const F_LO = 20, F_HI = 20000;          // the graph's frequency range (logarithmic)
const DB = [-6, 4] as const;            // how far each band can cut or boost (as the server allows)
const Q = [0.3, 4] as const;            // the bell's width, wide to narrow (as the server allows)
const SHOWN = [5, -7] as const;         // the curve's scale (dB), top to bottom
const PAD_TOP = 10, PAD_BOTTOM = 22;    // room above, and below for the frequencies
const SPECTRUM = [-100, -10] as const;  // the spectrum's scale (dBFS), bottom to top
const HEIGHT = 190;
// What switching it on starts from: a high shelf cutting 4 dB above 11 kHz, the brightness two records
// had on this turntable that their Bandcamp masters didn't.
const START: EqSettings = { ...FLAT, high_shelf_hz: 11000, high_shelf_db: -4 };
const TIP = "A low shelf, a bell and a high shelf over a live spectrum of what's playing. Drag a dot sideways for its "
  + "frequency, and up or down to boost or cut; scroll over the middle dot to make the bell wider or narrower; "
  + "double-click a dot to make its band flat. You hear it straight away on Cleaned (changing it switches to Cleaned); "
  + "Original is the recording without it, to compare. Reset goes back to where it starts. It's applied to every "
  + "track, before the loudness, when the MP3s are made.";

type Band = "low" | "bell" | "high";
const BANDS: Record<Band, { hz: keyof EqSettings; db: keyof EqSettings; range: readonly [number, number]; name: string }> = {
  low: { hz: "low_shelf_hz", db: "low_shelf_db", range: [20, 500], name: "Low shelf" },
  bell: { hz: "bell_hz", db: "bell_db", range: [100, 10000], name: "Bell" },
  high: { hz: "high_shelf_hz", db: "high_shelf_db", range: [1000, 16000], name: "High shelf" },
};
const ORDER: Band[] = ["low", "bell", "high"];

/** One band's gain (dB) at f: the RBJ cookbook filters (shelves with a slope of 1), as in the browser and ffmpeg. */
function bandDb(kind: Band, f: number, hz: number, db: number, q = 1, sr = 48000) {
  if (!db) return 0;
  const A = 10 ** (db / 40), w0 = (2 * Math.PI * hz) / sr, cw = Math.cos(w0), sw = Math.sin(w0);
  let b: number[], a: number[];
  if (kind === "bell") {
    const alpha = sw / (2 * q);
    b = [1 + alpha * A, -2 * cw, 1 - alpha * A];
    a = [1 + alpha / A, -2 * cw, 1 - alpha / A];
  } else {
    const r = 2 * Math.sqrt(A) * (sw / 2) * Math.SQRT2, s = kind === "high" ? 1 : -1;
    b = [A * (A + 1 + s * (A - 1) * cw + r), -2 * s * A * (A - 1 + s * (A + 1) * cw), A * (A + 1 + s * (A - 1) * cw - r)];
    a = [A + 1 - s * (A - 1) * cw + r, 2 * s * (A - 1 - s * (A + 1) * cw), A + 1 - s * (A - 1) * cw - r];
  }
  const w = (2 * Math.PI * Math.min(f, sr / 2 - 1)) / sr;
  const mag = (c: number[]) => Math.hypot(c[0] + c[1] * Math.cos(w) + c[2] * Math.cos(2 * w), c[1] * Math.sin(w) + c[2] * Math.sin(2 * w));
  return 20 * Math.log10(mag(b) / mag(a));
}

/** The whole EQ's gain (dB) at f. */
export function eqDb(f: number, e: EqSettings) {
  return bandDb("low", f, e.low_shelf_hz, e.low_shelf_db) + bandDb("bell", f, e.bell_hz, e.bell_db, e.bell_q)
    + bandDb("high", f, e.high_shelf_hz, e.high_shelf_db);
}

const xOf = (f: number, width: number) => (Math.log(f / F_LO) / Math.log(F_HI / F_LO)) * width;
const fOf = (x: number, width: number) => F_LO * (F_HI / F_LO) ** (x / width);
const SPAN_Y = HEIGHT - PAD_TOP - PAD_BOTTOM;
const yOfDb = (db: number) => PAD_TOP + ((SHOWN[0] - db) / (SHOWN[0] - SHOWN[1])) * SPAN_Y;
const dbOfY = (y: number) => SHOWN[0] - ((y - PAD_TOP) / SPAN_Y) * (SHOWN[0] - SHOWN[1]);
const clamp = (v: number, [lo, hi]: readonly [number, number]) => Math.min(Math.max(v, lo), hi);
const hzText = (hz: number) => (hz >= 1000 ? `${(hz / 1000).toFixed(1)} kHz` : `${Math.round(hz)} Hz`);
const dbText = (db: number) => `${db > 0 ? "+" : ""}${db.toFixed(1)} dB`;
// Frequencies to two significant figures below 1 kHz, to 100 Hz above.
const roundHz = (hz: number) => {
  const step = hz >= 1000 ? 100 : 10 ** (Math.floor(Math.log10(hz)) - 1);
  return Math.round(hz / step) * step;
};

/** Where a band's dot is: a shelf's at half its gain (where the curve is at its frequency), the bell's at its peak. */
const handle = (band: Band, e: EqSettings, on: boolean, width: number) => {
  const db = on ? (e[BANDS[band].db] as number) : 0;
  return { x: xOf(e[BANDS[band].hz] as number, width), y: yOfDb(band === "bell" ? db : db / 2) };
};

function describe(band: Band, e: EqSettings) {
  const b = BANDS[band], hz = e[b.hz] as number, db = e[b.db] as number;
  if (band === "low") return `${b.name} ${dbText(db)} below ${hzText(hz)}`;
  if (band === "high") return `${b.name} ${dbText(db)} above ${hzText(hz)}`;
  return `${b.name} ${dbText(db)} at ${hzText(hz)}, Q ${e.bell_q.toFixed(1)}`;
}

/** The bands in use, short, as the graph labels them: "Low −1.5 @ 50 · Bell +1 @ 4.3k · High −6 @ 11k". */
function summary(e: EqSettings) {
  const num = (v: number) => String(Math.round(v * 10) / 10);
  const parts = ORDER.filter((b) => e[BANDS[b].db]).map((b) => {
    const db = e[BANDS[b].db] as number, hz = e[BANDS[b].hz] as number;
    const name = b === "bell" ? "Bell" : b === "low" ? "Low" : "High";
    return `${name} ${db > 0 ? "+" : "−"}${num(Math.abs(db))} @ ${hz >= 1000 ? `${num(hz / 1000)}k` : num(hz)}`;
  });
  return parts.join(" · ") || "Flat";
}

/** The bands in use, in full, for hovering over the short version. */
const fullSummary = (e: EqSettings) => ORDER.filter((b) => e[BANDS[b].db]).map((b) => describe(b, e)).join("; ") || "Flat";

export function EqPanel({ eq, live, onChange, onListen }: {
  eq: EqSettings | null;            // as saved (null: off)
  live: boolean;                    // whether what's playing is heard with the EQ (Cleaned only)
  onChange: (eq: EqSettings | null) => void;
  onListen: () => void;             // starting to change it: switch to hearing it
}) {
  const box = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [width, setWidth] = useState(0);
  // The EQ as shown: the saved one, or as it's being changed, or (while off) as it was last, or where
  // switching it on starts.
  const [draft, setDraft] = useState<EqSettings>(eq ?? START);
  const [dragging, setDragging] = useState<Band | null>(null);
  const [hover, setHover] = useState<Band | null>(null);
  const [wheeling, setWheeling] = useState(false);
  const on = eq !== null || dragging !== null || wheeling;

  useEffect(() => {
    if (eq && !dragging && !wheeling) setDraft(eq);
  }, [JSON.stringify(eq)]); // eslint-disable-line react-hooks/exhaustive-deps

  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  const hear = (d: EqSettings) => player.setEq(live ? d : null);
  const save = (d: EqSettings | null) => onChange(d && { ...d });

  // Drawn every frame: the spectrum moves while something plays.
  const state = useRef({ draft, on, active: dragging ?? hover });
  state.current = { draft, on, active: dragging ?? hover };
  const cursor = useRef<{ x: number; y: number } | null>(null);   // the pointer over the graph, for the readout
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
      const { draft: d, on: isOn, active } = state.current;
      const dark = matchMedia("(prefers-color-scheme: dark)").matches;
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, HEIGHT);
      ctx.font = "10px -apple-system, system-ui, sans-serif";
      ctx.textBaseline = "top";
      // Grid: frequencies across, the curve's dB up the right.
      for (const f of [50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000]) {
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
      // The EQ's curve, and a dot for each band.
      const colour = isOn ? (dark ? "#34d399" : "#059669") : (dark ? "#52525b" : "#a1a1aa");
      ctx.beginPath();
      for (let x = 0; x <= width; x += 2) {
        const y = yOfDb(isOn ? eqDb(fOf(x, width), d) : 0);
        if (x) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      }
      ctx.strokeStyle = colour;
      ctx.lineWidth = 2;
      ctx.setLineDash(isOn ? [] : [4, 4]);
      ctx.stroke();
      ctx.setLineDash([]);
      for (const band of ORDER) {
        const h = handle(band, d, isOn, width);
        ctx.beginPath();
        ctx.arc(h.x, h.y, band === active ? 8 : 6, 0, 2 * Math.PI);
        ctx.fillStyle = colour;
        ctx.fill();
        ctx.lineWidth = 2;
        ctx.strokeStyle = dark ? "#18181b" : "#ffffff";
        ctx.stroke();
      }
      // Under the pointer: a faint line, and where the pointer is: its frequency and its height on the dB scale.
      const at = cursor.current;
      if (at !== null) {
        const f = fOf(at.x, width), db = dbOfY(at.y);
        ctx.fillStyle = dark ? "rgba(255,255,255,0.18)" : "rgba(0,0,0,0.14)";
        ctx.fillRect(Math.round(at.x), 0, 1, HEIGHT - PAD_BOTTOM);
        const hz = f >= 1000 ? `${(f / 1000).toFixed(f >= 10000 ? 1 : 2)} kHz` : `${Math.round(f)} Hz`;
        const text = `${hz} · ${db >= 0.05 ? "+" : db <= -0.05 ? "−" : ""}${Math.abs(db).toFixed(1)} dB`;
        ctx.font = "10px -apple-system, system-ui, sans-serif";
        const tw = ctx.measureText(text).width, ty = HEIGHT - PAD_BOTTOM - 16;
        ctx.fillStyle = dark ? "rgba(24,24,27,0.85)" : "rgba(255,255,255,0.85)";
        ctx.fillRect(4, ty - 2, tw + 8, 14);
        ctx.fillStyle = dark ? "#d4d4d8" : "#52525b";
        ctx.fillText(text, 8, ty);
      }
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [width]);

  /** The band whose dot is under the pointer, if any (the nearest, where dots overlap). */
  const bandAt = (e: { clientX: number; clientY: number }, el: HTMLElement, touch = false): Band | null => {
    const r = el.getBoundingClientRect();
    let best: Band | null = null, dist = touch ? 24 : 14;
    for (const band of ORDER) {
      const h = handle(band, draft, on, r.width);
      const d = Math.hypot(e.clientX - r.left - h.x, e.clientY - r.top - h.y);
      if (d <= dist) [best, dist] = [band, d];
    }
    return best;
  };
  const fromPointer = (band: Band, e: ReactPointerEvent<HTMLCanvasElement>): EqSettings => {
    const r = e.currentTarget.getBoundingClientRect(), b = BANDS[band];
    const db = dbOfY(e.clientY - r.top) * (band === "bell" ? 1 : 2);
    return { ...draft, [b.hz]: roundHz(clamp(fOf(e.clientX - r.left, r.width), b.range)), [b.db]: Math.round(clamp(db, DB) * 10) / 10 };
  };

  // Scrolling over the bell's dot changes its width; it's saved once the scrolling stops. (A native listener,
  // as React's wheel events can't stop the page scrolling.)
  const latest = useRef({ draft, on, bandAt, hear, save, onListen });
  latest.current = { draft, on, bandAt, hear, save, onListen };
  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    let timer = 0;
    const wheel = (e: WheelEvent) => {
      const { draft: d, bandAt: at, hear: h } = latest.current;
      if (at(e, el) !== "bell") return;
      e.preventDefault();
      latest.current.onListen();
      const next = { ...d, bell_q: Math.round(clamp(d.bell_q * 2 ** (e.deltaY / 400), Q) * 10) / 10 };
      latest.current.draft = next;
      setDraft(next);
      setWheeling(true);
      h(next);
      clearTimeout(timer);
      timer = window.setTimeout(() => {
        setWheeling(false);
        latest.current.save(latest.current.draft);
      }, 400);
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => {
      el.removeEventListener("wheel", wheel);
      clearTimeout(timer);
    };
  }, [width]);

  const active = dragging ?? hover;
  const changed = ORDER.some((b) => draft[BANDS[b].hz] !== START[BANDS[b].hz] || draft[BANDS[b].db] !== START[BANDS[b].db])
    || draft.bell_q !== START.bell_q;
  return (
    <div className="min-w-0">
      {/* One fixed-height row, with Reset always taking its space, so nothing below moves as it comes and goes. */}
      <div className="flex h-7 items-center gap-3">
        <Tip tip={TIP} className="text-sm font-medium">EQ</Tip>
        <Switch label="EQ" checked={eq !== null} onChange={(v) => {
          if (v) onListen();
          save(v ? draft : null);
        }} />
        {on && (
          <span className="tabular truncate text-sm" title={active ? undefined : fullSummary(draft)}>
            {active ? describe(active, draft) : summary(draft)}
          </span>
        )}
        <Button variant="ghost" className={cx("ml-auto h-7 shrink-0 gap-1.5 text-xs", !(eq && changed) && "invisible")}
          title="Back to where it starts: a 4 dB cut above 11 kHz" onClick={() => {
            setDraft(START);
            save(START);
          }} tabIndex={eq && changed ? 0 : -1}><Icon name="reset" className="size-3.5" />Reset</Button>
      </div>
      <div ref={box} className="mt-3">
        <canvas ref={canvas}
          className={cx("block touch-none rounded-lg bg-zinc-50 dark:bg-zinc-900/60", dragging ? "cursor-grabbing" : hover ? "cursor-grab" : "cursor-default")}
          aria-label="EQ: drag a dot sideways for its frequency, up or down to boost or cut; scroll over the middle one to change the bell's width"
          onPointerDown={(e) => {
            const band = bandAt(e, e.currentTarget, e.pointerType === "touch");
            if (!band) return;
            e.currentTarget.setPointerCapture(e.pointerId);
            setDragging(band);
            onListen();
          }}
          onPointerMove={(e) => {
            const r = e.currentTarget.getBoundingClientRect();
            cursor.current = { x: e.clientX - r.left, y: e.clientY - r.top };
            if (!dragging) {
              setHover(bandAt(e, e.currentTarget, e.pointerType === "touch"));
              return;
            }
            const d = fromPointer(dragging, e);
            setDraft(d);
            hear(d);
          }}
          onPointerLeave={() => {
            cursor.current = null;
            if (!dragging) setHover(null);
          }}
          onPointerUp={() => {
            if (!dragging) return;
            setDragging(null);
            save(draft);
          }}
          onDoubleClick={(e: ReactMouseEvent<HTMLCanvasElement>) => {
            const band = bandAt(e, e.currentTarget);
            if (band && eq) save({ ...draft, [BANDS[band].db]: 0 });
          }} />
      </div>
    </div>
  );
}
