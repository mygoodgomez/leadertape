// The EQ: a low shelf, a bell and a high shelf, drawn over a live spectrum of what's playing. Drag a dot
// sideways for its frequency and up or down to boost or cut; scroll over the bell's dot to make it wider
// or narrower. It's heard at once (the player runs the same filters ffmpeg will) and saved when you let
// go; it's applied to every track when the files are made.

import { useContext, useEffect, useLayoutEffect, useRef, useState, type MouseEvent as ReactMouseEvent, type PointerEvent as ReactPointerEvent } from "react";
import type { EqSettings } from "./api";
import { CANVAS_FONT, colours } from "./canvas";
import { FLAT, player } from "./player";
import { Saves } from "./reviewSaves";
import { BRACKETED, Brackets, cx, Group, help, Switch, Tip } from "./ui";

const F_LO = 20, F_HI = 20000;          // the graph's frequency range (logarithmic)
const DB = [-6, 4] as const;            // how far each band can cut or boost (as the server allows)
const Q = [0.3, 4] as const;            // the bell's width, wide to narrow (as the server allows)
const SHOWN = [5, -7] as const;         // the curve's scale (dB), top to bottom
const PAD_TOP = 10, PAD_BOTTOM = 22;    // room above, and below for the frequencies
const SPECTRUM = [-100, -10] as const;  // the spectrum's scale (dBFS), bottom to top
const SPECTRUM_FALLS_MS = 1500;          // after playing stops, how long the spectrum takes to fall to the bottom (it's smoothed)
const HEIGHT = 120;                      // as tall as the inspector has room for
// What switching it on starts from: a high shelf cutting 4 dB above 11 kHz, the brightness two records
// had on this turntable that their Bandcamp masters didn't.
const START: EqSettings = { ...FLAT, high_shelf_hz: 11000, high_shelf_db: -4 };
const TIP = "A low shelf, a bell and a high shelf over a live spectrum of what's playing. Drag a dot sideways for its "
  + "frequency, and up or down to boost or cut; scroll over the middle dot to make the bell wider or narrower; "
  + "double-click a dot to make its band flat. You hear it straight away on Cleaned (changing it switches to Cleaned); "
  + "Original is the recording without it, to compare. Reset goes back to where it starts. It's applied to every "
  + "track, before the volume, when the files are made.";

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

/** The bands in use, in full, for hovering over the line under the curve. */
const fullSummary = (e: EqSettings) => ORDER.filter((b) => e[BANDS[b].db]).map((b) => describe(b, e)).join("; ") || "Flat";

/** The bands a rip's EQ had when it was last on, kept in this browser: turning it off sends no EQ, and turning it
 * back on sends these again. */
const KEPT = (jobId: string) => `leadertape.eq.${jobId}`;
function kept(jobId: string): EqSettings | null {
  try {
    const v = localStorage.getItem(KEPT(jobId));
    return v ? { ...FLAT, ...JSON.parse(v) } : null;
  } catch {
    return null;
  }
}
function keep(jobId: string, eq: EqSettings) {
  try {
    localStorage.setItem(KEPT(jobId), JSON.stringify(eq));
  } catch {
    /* not kept */
  }
}

/** The bands that change the sound, in a line: "High shelf 11.0 kHz, −4.0 dB", or "Flat". */
function Bands({ eq }: { eq: EqSettings }) {
  const parts = ORDER.filter((band) => eq[BANDS[band].db]).map((band) => {
    const b = BANDS[band], hz = eq[b.hz] as number, db = eq[b.db] as number;
    return `${b.name} ${hzText(hz)}, ${dbText(db).replace("-", "−")}${band === "bell" ? `, Q ${eq.bell_q.toFixed(1)}` : ""}`;
  });
  return (
    <span className="text-ink">
      {parts.map((text, i) => (
        <span key={text}>{i > 0 && <span className="text-faint"> // </span>}{i ? text[0].toLowerCase() + text.slice(1) : text}</span>
      ))}
      {!parts.length && "Flat"}
    </span>
  );
}

export function EqPanel({ jobId, eq, live, onChange, onListen }: {
  jobId: string;                    // whose bands to keep while it's off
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
  const [draft, setDraft] = useState<EqSettings>(() => eq ?? kept(jobId) ?? START);
  const [dragging, setDragging] = useState<Band | null>(null);
  const [hover, setHover] = useState<Band | null>(null);
  const [wheeling, setWheeling] = useState(false);
  const on = eq !== null || dragging !== null || wheeling;

  useEffect(() => {
    if (eq) keep(jobId, eq);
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

  // Drawn each frame something's changed: every frame while something plays (the spectrum moves), and for a little
  // while after (it falls away); else only when the EQ, the pointer or the colours change.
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
    let drawn: unknown[] = [], sounded = -Infinity;
    const draw = () => {
      const now = performance.now();
      if (player.state.playing) sounded = now;
      const changes = [state.current, cursor.current, document.documentElement.dataset.theme];
      if (now - sounded > SPECTRUM_FALLS_MS && changes.every((v, i) => v === drawn[i])) {
        raf = requestAnimationFrame(draw);
        return;
      }
      drawn = changes;
      const { draft: d, on: isOn, active } = state.current;
      const c = colours();
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
      ctx.clearRect(0, 0, width, HEIGHT);
      ctx.font = CANVAS_FONT;
      ctx.textBaseline = "top";
      const plot = HEIGHT - PAD_BOTTOM;
      // Grid: dotted lines, frequencies across, the curve's dB up the right.
      ctx.fillStyle = c.lineStrong;
      // Narrow (the inspector), a line and a label each decade, as 20 Hz, 200, 2k, 20k.
      const narrow = width < 400;
      for (const f of narrow ? [200, 2000] : [50, 100, 200, 500, 1000, 2000, 5000, 10000]) {
        const x = Math.round(xOf(f, width));
        for (let y = 0; y < plot; y += 3) ctx.fillRect(x, y, 1, 1);
      }
      for (const db of [4, 2, -2, -4, -6]) {
        const y = Math.round(yOfDb(db));
        for (let x = 0; x < width; x += 3) ctx.fillRect(x, y, 1, 1);
      }
      ctx.fillStyle = c.mute;
      for (const f of narrow ? [20, 200, 2000, 20000] : [50, 100, 200, 500, 1000, 2000, 5000, 10000, 20000]) {
        const x = Math.round(xOf(f, width));
        const label = f === F_LO ? "20 Hz" : f >= 1000 ? `${f / 1000}k` : `${f}`;
        if (f === F_LO) ctx.fillText(label, 4, plot + 6);
        else if (f < F_HI) {
          ctx.fillRect(x, plot, 1, 4);
          ctx.fillText(label, x + 3, plot + 6);
        } else {
          ctx.textAlign = "right";
          ctx.fillText(label, width - 4, plot + 6);
          ctx.textAlign = "left";
        }
      }
      ctx.textAlign = "right";
      if (!narrow) for (const db of [4, 2, 0, -2, -4, -6]) ctx.fillText(`${db > 0 ? "+" : db < 0 ? "−" : ""}${Math.abs(db)}`, width - 4, Math.round(yOfDb(db)) + 2);
      ctx.textAlign = "left";
      // The 0 dB line, and the axis.
      ctx.fillStyle = c.ink;
      ctx.globalAlpha = 0.35;
      ctx.fillRect(0, Math.round(yOfDb(0)), width, 1);
      ctx.globalAlpha = 1;
      ctx.fillRect(0, plot, width, 1);
      // The spectrum of what's playing, after the EQ: a hairline for every other pixel.
      const an = player.analyser;
      if (an) {
        if (!bins || bins.length !== an.frequencyBinCount) bins = new Float32Array(an.frequencyBinCount);
        an.getFloatFrequencyData(bins);
        const perBin = an.context.sampleRate / an.fftSize;
        ctx.fillStyle = c.faint;
        for (let x = 0; x <= width; x += 2) {
          const a = Math.max(1, Math.floor(fOf(x, width) / perBin));
          const b = Math.max(a + 1, Math.ceil(fOf(x + 2, width) / perBin));
          let level = -Infinity;
          for (let k = a; k < Math.min(b, bins.length); k++) level = Math.max(level, bins[k]);
          const t = (clamp(level, SPECTRUM) - SPECTRUM[0]) / (SPECTRUM[1] - SPECTRUM[0]);
          const top = Math.max(0, plot - t * HEIGHT);
          ctx.fillRect(x, top, 1, plot - top);
        }
      }
      // The EQ's curve, and a square for each band.
      ctx.beginPath();
      for (let x = 0; x <= width; x += 2) {
        const y = yOfDb(isOn ? eqDb(fOf(x, width), d) : 0);
        if (x) ctx.lineTo(x, y);
        else ctx.moveTo(x, y);
      }
      ctx.strokeStyle = isOn ? c.ink : c.faint;
      ctx.lineWidth = isOn ? 1.5 : 1;
      ctx.setLineDash(isOn ? [] : [3, 3]);
      ctx.stroke();
      ctx.setLineDash([]);
      for (const band of ORDER) {
        const h = handle(band, d, isOn, width);
        const r = band === active ? 5.5 : 4;
        ctx.fillStyle = c.panel;
        ctx.fillRect(Math.round(h.x - r) - 1, Math.round(h.y - r) - 1, 2 * r + 2, 2 * r + 2);
        // Ink where the band changes the sound, light grey where it's flat, orange under the pointer.
        const shaping = isOn && (d[BANDS[band].db] as number) !== 0;
        ctx.fillStyle = band === active ? c.accent : shaping ? c.ink : c.faint;
        ctx.fillRect(Math.round(h.x - r), Math.round(h.y - r), 2 * r, 2 * r);
        if (!isOn && band !== active) {              // off, only its outline
          ctx.fillStyle = c.panel;
          ctx.fillRect(Math.round(h.x - r) + 1, Math.round(h.y - r) + 1, 2 * r - 2, 2 * r - 2);
        }
      }
      // Under the pointer: a dotted crosshair, and where the pointer is: its frequency and its height on the dB scale.
      const at = cursor.current;
      if (at !== null) {
        const f = fOf(at.x, width), db = dbOfY(at.y);
        ctx.fillStyle = c.ink;
        for (let y = 0; y < plot; y += 2) ctx.fillRect(Math.round(at.x), y, 1, 1);
        const hz = f >= 1000 ? `${(f / 1000).toFixed(f >= 10000 ? 1 : 2)} kHz` : `${Math.round(f)} Hz`;
        const text = `${hz} · ${db >= 0.05 ? "+" : db <= -0.05 ? "−" : ""}${Math.abs(db).toFixed(1)} dB`;
        // Centre the visible letters, allowing for the font's space above and below them.
        ctx.textBaseline = "alphabetic";
        const m = ctx.measureText(text);
        const left = 4, top = plot - 21, w = Math.ceil(m.width) + 10, h = 16;
        ctx.fillRect(left, top, w, h);
        ctx.fillStyle = c.paper;
        ctx.fillText(text, left + (w + m.actualBoundingBoxLeft - m.actualBoundingBoxRight) / 2,
          top + (h + m.actualBoundingBoxAscent - m.actualBoundingBoxDescent) / 2);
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
  const saves = useContext(Saves)!;
  useEffect(() => {
    const el = canvas.current;
    if (!el) return;
    let cancel: (() => void) | undefined;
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
      cancel?.();
      cancel = saves.later(() => {
        setWheeling(false);
        latest.current.save(latest.current.draft);
      }, 400);
    };
    el.addEventListener("wheel", wheel, { passive: false });
    return () => {
      el.removeEventListener("wheel", wheel);
      cancel?.();
    };
  }, [width, saves]);

  const active = dragging ?? hover;
  const changed = ORDER.some((b) => draft[BANDS[b].hz] !== START[BANDS[b].hz] || draft[BANDS[b].db] !== START[BANDS[b].db])
    || draft.bell_q !== START.bell_q;
  return (
    <Group id="eq" legend={<Tip tip={TIP}>EQ</Tip>} aside={
      <Switch label="EQ" checked={eq !== null} onChange={(v) => {
        if (v) onListen();
        save(v ? draft : null);
      }} />
    }>
      <div ref={box} className="mt-3 border border-ink">
        <canvas ref={canvas}
          className={cx("block touch-none", dragging ? "cursor-grabbing" : hover ? "cursor-grab" : "cursor-crosshair")}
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
            latest.current.draft = d;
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
            save(latest.current.draft);                  // (on a busy Mac, its last move may not be drawn yet)
          }}
          onDoubleClick={(e: ReactMouseEvent<HTMLCanvasElement>) => {
            const band = bandAt(e, e.currentTarget);
            if (band && eq) save({ ...draft, [BANDS[band].db]: 0 });
          }} />
      </div>
      {/* What it does, under the curve: the band under the pointer, or all three. Reset goes back to where it starts. */}
      {on && (
        <p className="tabular mt-2 min-h-10 text-xs leading-5 text-mute" {...help(!active ? fullSummary(draft) : undefined, true)}>
          {active ? describe(active, draft) : <Bands eq={draft} />}
          {eq && changed && !active && (
            <button type="button" className={cx(BRACKETED, "ml-2 align-baseline")} {...help("Back to where it starts: a 4 dB cut above 11 kHz")}
              onClick={() => {
                setDraft(START);
                save(START);
              }}><Brackets>Reset</Brackets></button>
          )}
        </p>
      )}
    </Group>
  );
}
