// The recording as a waveform: an overview of the whole thing, and a zoomed view where each track's in and
// out points can be dragged. Drawn on canvases from the peaks the server computed when it analysed the
// recording. (Where one track's file ends and the next's may start is the server's business: dragging an
// edge past it moves it along.)

import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import type { Peaks, PlanMark, PlanTrack } from "./api";
import { player } from "./player";
import { useTheme } from "./theme";
import { CANVAS_FONT, Icon, Spinner, colours, cx, help, useMenu, type MenuItem } from "./ui";

export interface View {
  t0: number;
  t1: number;
}

interface Props {
  peaks: Peaks;
  duration: number;
  tracks: PlanTrack[];
  view: View;
  selected: EdgeRef | null;                      // the in or out point the arrow keys nudge
  draft?: EdgeAt | null;                         // one being nudged, not saved yet
  toCheck: number[];                             // track changes to check: after track i, for each i
  marks?: number[];                              // clicks that declick will repair
  handMarks?: HandMark[];                        // clicks marked by hand, and one being looked for
  onMark?: (t: number, half: number) => void;    // right-click: clean a click at t, looked for within half (s) of it
  onListenMark?: (m: PlanMark) => void;
  onRemoveMark?: (m: PlanMark) => void;
  busy?: string | null;                          // shown over the zoomed view, such as while the audio loads
  current?: number | null;                       // the track that's open, inverted in the names over the overview
  note?: { t: number; text: string } | null;     // where the release has that track end
  onView: (v: View) => void;
  onSelect: (edge: EdgeRef) => void;
  onSeek: (time: number) => void;
  onTrim?: (track: number, edge: Edge, time: number) => void;   // a track's start or end dragged to a new place
}

/** A click marked by hand as the waveform draws it: one saved, or one being looked for (`pending`, with no
 * answer yet), whose stretch is shaded. */
export type HandMark = PlanMark & { pending?: boolean };

export type Edge = "start" | "end";
export interface EdgeRef { track: number; edge: Edge }
export interface EdgeAt extends EdgeRef { t: number }

/** As the release numbers it (A1, B2…), else its place in the recording. */
export function trackNumber(t: PlanTrack) {
  return t.position || t.number || t.index + 1;
}

/** Where one track ends and the next starts: halfway between the two, which is where the eye looks. */
export function changeAt(tracks: PlanTrack[], i: number) {
  return (tracks[i].ends_at + tracks[i + 1].starts_at) / 2;
}

/** Where a track's start or end can be dragged to: 1 s from its other edge, and up to the split beside it or
 * past it, pushing the split and the next track's start (or the one before's end) along, as far as they can go. */
export function edgeRange(tracks: PlanTrack[], i: number, edge: Edge): [number, number] {
  const t = tracks[i];
  if (edge === "start") {
    const prev = tracks[i - 1];
    return [prev?.split_after ? Math.max(prev.music_start, prev.starts_at) + 1.05 : t.min_start, t.ends_at - 1];
  }
  const next = tracks[i + 1];
  return [t.starts_at + 1, t.split_after && next ? Math.min(next.music_end, next.ends_at) - 1.05 : t.max_end];
}

/** A track's start or end put at t, past the split beside it: the split goes to t, and the track on the
 * other side starts (or ends) there too if it would otherwise overlap. Null when nothing is pushed. */
export function pushed(tracks: PlanTrack[], i: number, edge: Edge, t: number) {
  const tr = tracks[i];
  if (edge === "end" && tr.split_after && tracks[i + 1] && t > tr.max_end)
    return { split: tr.split_after.index, neighbour: i + 1, edge: "start" as Edge, moves: tracks[i + 1].starts_at < t };
  const prev = tracks[i - 1];
  if (edge === "start" && prev?.split_after && t < tr.min_start)
    return { split: prev.split_after.index, neighbour: i - 1, edge: "end" as Edge, moves: prev.ends_at > t };
  return null;
}

const HANDLE_PX = 9;
// The flags on each track's start and end, "A2 starts" and "A1 ends", along the top of the zoomed view, each on its
// track's side: as wide as their words (the canvas font is monospaced, 6px a letter).
const DETAIL_H = 140;
const FLAG_H = 17, FLAG_Y = 0;
const flagText = (tr: PlanTrack, edge: Edge) => `${trackNumber(tr)} ${edge}s`;
const flagW = (tr: PlanTrack, edge: Edge) => flagText(tr, edge).length * 6 + 12;
const MIN_SPAN = 2;
// The flags on clicks marked by hand, "CLICK", along the bottom of the zoomed view (the starts and ends keep the top).
const CLICK = "CLICK", CLICK_W = CLICK.length * 7 + 9;
const CLICK_X_W = FLAG_H + 2;                 // the × that slides out of a flag's right side, to remove the mark
const RIGHT_CLICK_PX = 8;                     // a right-click looks this far either side of it...
const RIGHT_CLICK_MIN = 0.01;                 // ...and at least this far (s)
// The overview: the waveform alone. Where each track starts and ends is the boxes over it (Names, below).
const OVER_H = 43;

/** Colours read from CSS, so light and dark mode both work: ink, and orange for what's live or to check. */
function palette() {
  const c = colours();
  return { edge: c.ink, selected: c.accent, excluded: c.faint, wave: c.ink, pad: c.mute, outside: c.lineStrong, flagged: c.accent,
    play: c.accent, mark: c.accent, veil: c.panel, flagInk: c.paper, windowEdge: c.accent, text: c.mute, grid: c.lineStrong,
    axis: c.ink, nothing: c.mute };
}

/** What no track keeps, between one's end and the next's start: hatched over, so the edges read as edges. */
export function drawGaps(ctx: CanvasRenderingContext2D, tracks: PlanTrack[], duration: number, t0: number, t1: number,
                         width: number, height: number) {
  const tx = (t: number) => ((t - t0) / (t1 - t0)) * width;
  const gaps: [number, number][] = [];
  let from = Math.min(0, tx(0));             // (a close-up can show past the recording's own ends)
  for (const tr of tracks) {
    if (tx(tr.starts_at) > from) gaps.push([from, tx(tr.starts_at)]);
    from = Math.max(from, tx(tr.ends_at));
  }
  const last = Math.max(width, tx(duration));
  if (from < last) gaps.push([from, last]);
  ctx.save();
  ctx.strokeStyle = palette().excluded;
  ctx.lineWidth = 1;
  for (const [a, b] of gaps) {
    const lo = Math.max(0, a), hi = Math.min(width, b);
    if (hi <= lo) continue;
    ctx.save();
    ctx.beginPath();
    ctx.rect(lo, 0, hi - lo, height);
    ctx.clip();
    ctx.beginPath();
    for (let x = Math.floor(lo / 6) * 6 - height; x < hi; x += 6) {
      ctx.moveTo(x + 0.5, height);
      ctx.lineTo(x + 0.5 + height, 0);
    }
    ctx.stroke();
    ctx.restore();
  }
  ctx.restore();
}

/** Horizontal hairlines, one device pixel every three, in a colour: the quiet detail's fill. */
export function hatch(ctx: CanvasRenderingContext2D, colour: string) {
  const dpr = window.devicePixelRatio || 1;
  const tile = document.createElement("canvas");
  tile.width = 1;
  tile.height = 3;
  const t = tile.getContext("2d")!;
  t.fillStyle = colour;
  t.fillRect(0, 0, 1, 1);
  const pattern = ctx.createPattern(tile, "repeat")!;
  pattern.setTransform(new DOMMatrix().scale(1 / dpr));
  return pattern;
}

export function useWidth(ref: React.RefObject<HTMLElement | null>) {
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setW(el.clientWidth));
    ro.observe(el);
    setW(el.clientWidth);
    return () => ro.disconnect();
  }, [ref]);
  return w;
}

export function setup(canvas: HTMLCanvasElement, width: number, height: number) {
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * dpr);
  canvas.height = Math.round(height * dpr);
  canvas.style.width = `${width}px`;
  canvas.style.height = `${height}px`;
  const ctx = canvas.getContext("2d")!;
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  ctx.clearRect(0, 0, width, height);
  return ctx;
}

/** Where each moment belongs: a track's music, the padding kept around it (or a track that's left out), or nothing
 * kept. */
function regionAt(tracks: PlanTrack[], t: number): "music" | "pad" | "outside" {
  for (const tr of tracks) {
    if (!tr.make && t >= tr.starts_at && t <= tr.ends_at) return "pad";
    if (t >= tr.music_start && t <= tr.music_end) return "music";
    if (t >= tr.starts_at && t <= tr.ends_at) return "pad";
  }
  return "outside";
}

/** Each peak's height (−1 to 1), by its code (−127 to 127, at index code + 127), two ways. `linear`: in
 * proportion to the loudest peak, so the beat keeps its shape. `db`: on a dB scale from just above the
 * surface noise up to the loudest peak, so fades and quiet intros show (and the gaps stay nearly flat). */
const heights = new WeakMap<Int8Array, { linear: Float32Array; db: Float32Array }>();
function heightTables(p: Peaks) {
  let tables = heights.get(p.data);
  if (tables) return tables;
  let loudest = 1;
  for (let i = 0; i < p.data.length; i++) loudest = Math.max(loudest, Math.abs(p.data[i]));
  const dbOf = (code: number) => (code / 127) * p.rangeDb - p.rangeDb;
  const top = dbOf(loudest);
  const bottom = Math.min(Math.max(p.noiseDb + 3, top - 72), top - 24);   // at least 24 dB of range, at most 72
  tables = { linear: new Float32Array(255), db: new Float32Array(255) };
  for (let code = -127; code <= 127; code++) {
    const level = code === 0 ? -Infinity : dbOf(Math.abs(code));
    tables.linear[code + 127] = Math.sign(code) * Math.min(1, 10 ** ((level - top) / 20));
    tables.db[code + 127] = Math.sign(code) * Math.min(1, Math.max(0, (level - bottom) / (top - bottom)));
  }
  heights.set(p.data, tables);
  return tables;
}

/** The waveform: in proportion to the peaks, solid, with the quiet detail (the dB scale) behind it in hairlines.
 * `tracks` null: all of it is music (a made file's, as Done plays it). `tone`: the music in another colour than
 * the ink (Done's files: grey, and darker where played). */
export function drawWave(ctx: CanvasRenderingContext2D, p: Peaks, tracks: PlanTrack[] | null, t0: number, t1: number,
                  width: number, top: number, height: number, tone?: string) {
  const c = palette();
  const n = p.data.length / 2;
  const mid = top + height / 2;
  const half = height / 2 - 1;
  const { linear, db } = heightTables(p);
  const perPx = (t1 - t0) / width;
  const fills = {
    music: [hatch(ctx, tone ?? c.wave), tone ?? c.wave], pad: [hatch(ctx, c.pad), c.pad], outside: [hatch(ctx, c.outside), c.outside],
  } as const;
  for (let x = 0; x < width; x++) {
    const ta = t0 + x * perPx;
    const tb = ta + perPx;
    let a = Math.floor((ta - p.offset) * p.perSecond);
    let b = Math.max(a + 1, Math.ceil((tb - p.offset) * p.perSecond));
    if (b <= 0 || a >= n) continue;
    a = Math.max(0, a);
    b = Math.min(n, b);
    let lo = 127, hi = -127;
    for (let k = a; k < b; k++) {
      const mn = p.data[2 * k], mx = p.data[2 * k + 1];
      if (mn < lo) lo = mn;
      if (mx > hi) hi = mx;
    }
    const region = tracks ? regionAt(tracks, ta + perPx / 2) : "music";
    for (const [table, i] of [[db, 0], [linear, 1]] as const) {
      ctx.fillStyle = fills[region][i];
      const y0 = mid - Math.max(0, table[hi + 127]) * half;
      const y1 = mid - Math.min(0, table[lo + 127]) * half;
      ctx.fillRect(x, y0, 1, Math.max(1, y1 - y0));
    }
  }
}

function niceStep(span: number, width: number) {
  const target = span / Math.max(1, width / 90);
  const steps = [0.1, 0.25, 0.5, 1, 2, 5, 10, 15, 30, 60, 120, 300, 600, 900, 1800];
  return steps.find((s) => s >= target) ?? 3600;
}

export function clock(t: number, digits = 0) {
  const m = Math.floor(t / 60);
  const s = t - m * 60;
  const ss = digits ? s.toFixed(digits).padStart(3 + digits, "0") : String(Math.floor(s)).padStart(2, "0");
  return `${m}:${ss}`;
}

export function Waveform(props: Props) {
  const { peaks, duration, tracks, view, selected } = props;
  const { scheme } = useTheme();   // light or dark: the canvases draw in the page's colours, so they redraw when it changes
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box);
  const over = useRef<HTMLCanvasElement>(null);
  const overPlay = useRef<HTMLCanvasElement>(null);
  const detail = useRef<HTMLCanvasElement>(null);
  const detailPlay = useRef<HTMLCanvasElement>(null);
  const [hoverEdge, setHoverEdge] = useState(false);
  // The CLICK flag the pointer is on (or on its ×), which shows its ×: `open` while it's there, sliding back after.
  const [flagHover, setFlagHover] = useState<{ at: number; open: boolean } | null>(null);
  const [trimDrag, setTrimDrag] = useState<{ track: number; edge: Edge; t: number; moved: boolean; saving?: boolean } | null>(null);
  // A dropped start or end stays where it was dropped until the saved plan comes back (or, failing that, a moment).
  useEffect(() => setTrimDrag((d) => (d?.saving ? null : d)), [tracks]);
  useEffect(() => {
    if (!trimDrag?.saving) return;
    const t = setTimeout(() => setTrimDrag(null), 4000);
    return () => clearTimeout(t);
  }, [trimDrag?.saving]);
  const panning = useRef(false);
  const AXIS_H = 18;

  // The tracks as drawn: with a start or end being dragged (or nudged) where it's been taken to. Past where
  // this track's file can end (or start), the other track's edge goes along if it's in the way.
  const live: EdgeAt | null = trimDrag ?? props.draft ?? null;
  const push = live ? pushed(tracks, live.track, live.edge, live.t) : null;
  const moveEdge = (t: PlanTrack, edge: Edge, at: number): PlanTrack => edge === "start"
    ? { ...t, starts_at: at, music_start: Math.max(t.music_start, at) }
    : { ...t, ends_at: at, music_end: Math.min(t.music_end, at) };
  const shown = live
    ? tracks.map((t) => t.index === live.track ? moveEdge(t, live.edge, live.t)
      : push?.moves && t.index === push.neighbour ? moveEdge(t, push.edge, live.t) : t)
    : tracks;
  /** Whether a track's start or end is being dragged or nudged (or pushed along by one that is), or is selected. */
  const isLive = (track: number, edge: Edge) => live?.track === track && live.edge === edge
    || (!!push?.moves && push.neighbour === track && push.edge === edge)
    || (selected?.track === track && selected.edge === edge);

  // The overview: the whole recording, with the track changes to check and the zoomed window marked.
  useEffect(() => {
    if (!over.current || !width) return;
    const c = palette();
    const ctx = setup(over.current, width, OVER_H);
    drawWave(ctx, peaks, shown, 0, duration, width, 2, OVER_H - 4);
    // The track changes to check, in orange, so they can be found from afar.
    ctx.fillStyle = c.flagged;
    for (const i of props.toCheck) {
      if (!shown[i + 1]) continue;
      const x = Math.round((changeAt(shown, i) / duration) * width);
      ctx.fillRect(x, 0, 1, OVER_H);
      ctx.fillRect(x - 2, 0, 5, 3);
    }
    // Clicks marked by hand: a short tick under the overview, orange where a click is, grey where nothing stood out.
    for (const m of props.handMarks ?? []) {
      ctx.fillStyle = m.found === null && !m.pending ? c.nothing : c.mark;
      const x = Math.round(((m.found ?? m.at) / duration) * width);
      ctx.fillRect(x, OVER_H - 7, 1, 7);
      ctx.fillRect(x - 1, OVER_H - 2, 3, 2);
    }
    // The zoomed window, outlined: the waveform drawn as the zoomed view draws it either side (not veiled), so the
    // outline is ink inside a line of the panel's colour, which keeps it seen over the waveform.
    const x0 = Math.round((view.t0 / duration) * width), x1 = Math.max(x0 + 5, Math.round((view.t1 / duration) * width));
    ctx.lineWidth = 1;
    ctx.strokeStyle = c.veil;
    ctx.strokeRect(x0 + 0.5, 0.5, x1 - x0 - 1, OVER_H - 1);
    ctx.strokeStyle = c.windowEdge;
    ctx.strokeRect(x0 + 1.5, 1.5, x1 - x0 - 3, OVER_H - 3);
  });

  // The zoomed view: waveform, time axis, and each track's in and out points.
  useEffect(() => {
    if (!detail.current || !width) return;
    const c = palette();
    const ctx = setup(detail.current, width, DETAIL_H + AXIS_H);
    const { t0, t1 } = view;
    const tx = (t: number) => ((t - t0) / (t1 - t0)) * width;
    const step = niceStep(t1 - t0, width);
    ctx.font = CANVAS_FONT;
    ctx.textBaseline = "top";
    for (let t = Math.ceil(t0 / step) * step; t <= t1; t += step) {
      const x = Math.round(tx(t));
      ctx.fillStyle = c.grid;
      for (let y = 0; y < DETAIL_H; y += 3) ctx.fillRect(x, y, 1, 1);
      ctx.fillStyle = c.axis;
      ctx.fillRect(x, DETAIL_H, 1, 4);
      ctx.fillStyle = c.text;
      ctx.fillText(clock(t, step < 1 ? 2 : step < 5 ? 1 : 0), x + 3, DETAIL_H + 5);
    }
    // The centre line, dotted, and the time axis.
    ctx.fillStyle = c.grid;
    for (let x = 0; x < width; x += 3) ctx.fillRect(x, Math.round(6 + (DETAIL_H - 12) / 2), 1, 1);
    ctx.fillStyle = c.axis;
    ctx.fillRect(0, DETAIL_H, width, 1);
    drawGaps(ctx, shown, duration, t0, t1, width, DETAIL_H);
    drawWave(ctx, peaks, shown, t0, t1, width, 6, DETAIL_H - 12);
    // Where the release has the open track end, when that's well away from where it does.
    if (props.note && props.note.t >= t0 && props.note.t <= t1) {
      const x = Math.round(tx(props.note.t)), w = props.note.text.length * 6;
      ctx.fillStyle = c.edge;
      for (let y = 0; y < DETAIL_H; y += 3) ctx.fillRect(x, y, 1, 1);
      const right = x + 6 + w <= width;
      ctx.fillStyle = c.veil;
      ctx.fillRect(right ? x + 2 : x - w - 8, DETAIL_H - 15, w + 7, 14);
      ctx.fillStyle = c.edge;
      ctx.fillText(props.note.text, right ? x + 6 : x - w - 5, DETAIL_H - 13);
    }
    // Each track's start and end: a line the height of the view, solid where set by hand and dashed where
    // automatic, with a flag on the track's side. The one dragged or selected (for the arrow keys) has a line of
    // orange, two pixels wide, and its flag turned over to ink.
    ctx.lineWidth = 1;
    ctx.save();
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";
    for (const tr of shown) {
      for (const [edge, at, set] of [["start", tr.starts_at, tr.start_set], ["end", tr.ends_at, tr.end_set]] as const) {
        const w = flagW(tr, edge);
        if (at < t0 - w * (t1 - t0) / width || at > t1 + w * (t1 - t0) / width) continue;
        const x = Math.round(tx(at));
        const on = isLive(tr.index, edge);
        ctx.fillStyle = on ? c.selected : c.edge;
        if (on) ctx.fillRect(x - 1, 0, 2, DETAIL_H);
        else if (set) ctx.fillRect(x, 0, 1, DETAIL_H);
        else for (let y = 0; y < DETAIL_H; y += 6) ctx.fillRect(x, y, 1, 4);
        const fx = edge === "start" ? x : x - w + 1;
        ctx.fillStyle = on ? c.edge : c.veil;
        ctx.fillRect(fx, FLAG_Y, w, FLAG_H);
        if (!on) {
          ctx.strokeStyle = c.edge;
          ctx.strokeRect(fx + 0.5, FLAG_Y + 0.5, w - 1, FLAG_H - 1);
        }
        ctx.fillStyle = on ? c.flagInk : c.edge;
        ctx.fillText(flagText(tr, edge), fx + w / 2, FLAG_Y + FLAG_H / 2 + 0.5);
      }
    }
    ctx.restore();
    ctx.lineWidth = 1;
    ctx.fillStyle = c.mark;
    for (const m of props.marks ?? []) {
      if (m < t0 || m > t1) continue;
      ctx.fillRect(Math.round(tx(m)), DETAIL_H - 9, 1, 9);
    }
    // Clicks marked by hand: the stretch being looked in, shaded, with a dashed flag where it was marked; then a
    // filled flag on the click found, or a grey outlined one where it was marked, if nothing stood out.
    ctx.save();
    ctx.letterSpacing = "1px";
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";
    for (const m of props.handMarks ?? []) {
      const at = m.found ?? m.at;
      if (m.pending) {
        const [a, b] = m.search;
        if (b >= t0 && a <= t1) {
          ctx.globalAlpha = 0.15;
          ctx.fillStyle = c.mark;
          ctx.fillRect(tx(a), 0, Math.max(1, tx(b) - tx(a)), DETAIL_H);
          ctx.globalAlpha = 1;
        }
      }
      if (at < t0 - CLICK_W * (t1 - t0) / width || at > t1) continue;
      const x = Math.round(tx(at)), y = DETAIL_H - FLAG_H;
      const colour = m.found === null && !m.pending ? c.nothing : c.mark;
      ctx.fillStyle = colour;
      ctx.strokeStyle = colour;
      if (m.found !== null && !m.pending) {
        ctx.fillRect(x, DETAIL_H / 2, 1, DETAIL_H / 2);
        ctx.fillRect(x, y, CLICK_W, FLAG_H);
        ctx.fillStyle = "#fff";
      } else {
        for (let yy = DETAIL_H / 2; yy < DETAIL_H; yy += 6) ctx.fillRect(x, yy, 1, 4);
        ctx.fillStyle = c.veil;
        ctx.fillRect(x, y, CLICK_W, FLAG_H);
        if (m.pending) ctx.setLineDash([3, 2]);
        ctx.strokeRect(x + 0.5, y + 0.5, CLICK_W - 1, FLAG_H - 1);
        ctx.setLineDash([]);
        ctx.fillStyle = colour;
      }
      ctx.fillText(CLICK, x + CLICK_W / 2 + 0.5, y + FLAG_H / 2 + 0.5);
    }
    ctx.restore();
  });

  // The playhead, on its own canvases, looked at every frame and redrawn when it's moved a pixel (or come or gone).
  // A canvas is sized (which clears it and makes it again) only when it has to be: first, and on a screen with
  // other pixels.
  useEffect(() => {
    if (!width) return;
    let raf = 0;
    const c = palette();
    const heads = ([[overPlay.current, OVER_H, 0, duration], [detailPlay.current, DETAIL_H, view.t0, view.t1]] as const)
      .flatMap(([canvas, h, a, b]) => canvas ? [{ canvas, h, a, b, dpr: 0, x: null as number | null }] : []);
    const draw = () => {
      const pos = player.position(), dpr = window.devicePixelRatio || 1;
      for (const head of heads) {
        const { canvas, h, a, b } = head;
        const x = pos !== null && pos >= a && pos <= b ? Math.round(((pos - a) / (b - a)) * width) : null;
        if (head.dpr === dpr && head.x === x) continue;
        const ctx = head.dpr === dpr ? canvas.getContext("2d")! : setup(canvas, width, h);
        ctx.clearRect(0, 0, width, h);
        head.dpr = dpr;
        head.x = x;
        if (x !== null) {
          ctx.fillStyle = c.play;
          ctx.fillRect(x, 0, 1, h);
        }
      }
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [width, view.t0, view.t1, duration, scheme]);

  const timeAt = (e: ReactPointerEvent<HTMLElement>, a: number, b: number) => {
    const r = e.currentTarget.getBoundingClientRect();
    return a + ((e.clientX - r.left) / r.width) * (b - a);
  };

  /** The track start or end under the pointer, if any: on its START or END flag, else the nearest line. */
  const nearEdge = (e: ReactPointerEvent<HTMLElement>): { track: number; edge: Edge } | null => {
    if (!props.onTrim) return null;
    const r = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - r.left;
    const edges = tracks.flatMap((tr) => [
      { track: tr.index, edge: "start" as Edge, d: Math.abs(((tr.starts_at - view.t0) / (view.t1 - view.t0)) * r.width - x) },
      { track: tr.index, edge: "end" as Edge, d: Math.abs(((tr.ends_at - view.t0) / (view.t1 - view.t0)) * r.width - x) },
    ]);
    // On a START or END flag: that edge.
    const y = e.clientY - r.top;
    if (y >= FLAG_Y && y <= FLAG_Y + FLAG_H) {
      const flag = edges.find((c) => {
        const tr = tracks[c.track];
        const at = (((c.edge === "start" ? tr.starts_at : tr.ends_at) - view.t0) / (view.t1 - view.t0)) * r.width;
        return c.edge === "start" ? x >= at && x <= at + flagW(tr, "start") : x <= at && x >= at - flagW(tr, "end");
      });
      if (flag) return { track: flag.track, edge: flag.edge };
    }
    const best = edges.filter((c) => c.d <= HANDLE_PX * (e.pointerType === "touch" ? 2.5 : 1)).sort((a, b) => a.d - b.d)[0];
    if (!best) return null;
    return { track: best.track, edge: best.edge };
  };

  const clampView = (t0: number, span: number): View => {
    span = Math.min(Math.max(span, MIN_SPAN), duration);
    t0 = Math.min(Math.max(0, t0), duration - span);
    return { t0, t1: t0 + span };
  };

  // A right-click on the zoomed view: on a click marked by hand, listen to it or take the mark off; elsewhere in
  // a track, clean a click there.
  const [menuAt, setMenuAt] = useState<{ t: number; half: number; mark: PlanMark | null } | null>(null);
  const markItems = (): MenuItem[] => {
    if (!menuAt) return [];
    const { t, half, mark } = menuAt;
    if (mark) {
      const at = clock(mark.found ?? mark.at, 2);
      return [
        ...(mark.found !== null && props.onListenMark ? [{ label: `Listen to the click at ${at}`, run: () => props.onListenMark!(mark) }] : []),
        ...(props.onRemoveMark ? [{ label: `Remove the mark at ${at}`, run: () => props.onRemoveMark!(mark) }] : []),
      ];
    }
    const tr = tracks.find((x) => t >= x.starts_at && t < x.ends_at);
    return tr && props.onMark ? [{ label: `Clean a click at ${clock(t, 2)}`, run: () => props.onMark!(t, half) }] : [];
  };
  const menu = useMenu("Click", markItems());
  /** The click marked by hand under the pointer, if any: on its flag, or within a few pixels of its line. */
  const markUnder = (e: React.MouseEvent<HTMLElement>): PlanMark | null => {
    const r = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    const px = (t: number) => ((t - view.t0) / (view.t1 - view.t0)) * r.width;
    for (const m of props.handMarks ?? []) {
      if (m.pending) continue;
      const mx = px(m.found ?? m.at);
      if ((y >= DETAIL_H - FLAG_H && y <= DETAIL_H && x >= mx && x <= mx + CLICK_W) || Math.abs(x - mx) <= 4) return m;
    }
    return null;
  };
  /** Where the CLICK flag under the pointer was marked (`at`), if it's on one: its word, or its × while that shows. */
  const flagUnder = (e: React.MouseEvent<HTMLElement>): number | null => {
    if (!props.onRemoveMark) return null;
    const r = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - r.left, y = e.clientY - r.top;
    if (y < DETAIL_H - FLAG_H || y > DETAIL_H) return null;
    for (const m of props.handMarks ?? []) {
      if (m.pending) continue;
      const mx = Math.round(((m.found ?? m.at) - view.t0) / (view.t1 - view.t0) * r.width);
      const reach = flagHover?.open && flagHover.at === m.at ? CLICK_W + CLICK_X_W : CLICK_W;
      if (x >= mx && x <= mx + reach) return m.at;
    }
    return null;
  };
  const hoverFlag = (at: number | null) =>
    setFlagHover((h) => (at !== null ? (h?.open && h.at === at ? h : { at, open: true }) : h?.open ? { ...h, open: false } : h));
  const hovered = flagHover && (props.handMarks ?? []).find((m) => !m.pending && m.at === flagHover.at);

  const onDetailMenu = (e: React.MouseEvent<HTMLDivElement>) => {
    e.preventDefault();
    if (!props.onMark && !props.onListenMark) return;
    const r = e.currentTarget.getBoundingClientRect();
    const t = view.t0 + ((e.clientX - r.left) / r.width) * (view.t1 - view.t0);
    const half = Math.max(RIGHT_CLICK_MIN, (RIGHT_CLICK_PX * (view.t1 - view.t0)) / r.width);
    const mark = markUnder(e);
    if (!mark && !tracks.some((x) => t >= x.starts_at && t < x.ends_at)) return;     // outside every track: none
    setMenuAt({ t, half, mark });
    menu.onContextMenu(e);
  };

  const onDetailDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (e.button !== 0 || e.ctrlKey) return;                 // a right-click (or ⌃-click) opens the menu instead
    const edge = nearEdge(e);
    if (edge) {
      e.currentTarget.setPointerCapture(e.pointerId);
      const tr = tracks[edge.track];
      props.onSelect(edge);
      setTrimDrag({ ...edge, t: edge.edge === "start" ? tr.starts_at : tr.ends_at, moved: false });
      return;
    }
    props.onSeek(timeAt(e, view.t0, view.t1));
  };

  const onDetailMove = (e: ReactPointerEvent<HTMLDivElement>) => {
    if (trimDrag && !trimDrag.saving) {
      const [lo, hi] = edgeRange(tracks, trimDrag.track, trimDrag.edge);
      setTrimDrag({ ...trimDrag, t: Math.min(Math.max(timeAt(e, view.t0, view.t1), lo), hi), moved: true });
      return;
    }
    setHoverEdge(nearEdge(e) !== null);
    hoverFlag(flagUnder(e));
  };

  const onDetailUp = () => {
    if (trimDrag && !trimDrag.saving) {
      if (trimDrag.moved) {
        props.onTrim?.(trimDrag.track, trimDrag.edge, trimDrag.t);
        setTrimDrag({ ...trimDrag, saving: true });
      } else setTrimDrag(null);
    }
  };

  // The wheel on the zoomed view: what it uses (zooming, panning) doesn't also scroll or zoom the page;
  // plain scrolling still scrolls the page.
  const onWheel = (e: WheelEvent, el: HTMLDivElement) => {
    const span = view.t1 - view.t0;
    if (e.ctrlKey || e.metaKey) {
      // Pinch or ⌘-scroll: zoom around the pointer.
      e.preventDefault();
      const r = el.getBoundingClientRect();
      const at = view.t0 + ((e.clientX - r.left) / r.width) * span;
      // Held to how far it zooms first, so the place under the pointer stays put: at either end, nothing moves.
      const next = Math.min(Math.max(span * Math.exp(e.deltaY * 0.01), MIN_SPAN), duration);
      if (Math.abs(next - span) < 1e-9) return;
      props.onView(clampView(at - ((at - view.t0) / span) * next, next));
    } else if (Math.abs(e.deltaX) > Math.abs(e.deltaY) || e.shiftKey) {
      e.preventDefault();
      const d = (e.shiftKey ? e.deltaY : e.deltaX) / (el.clientWidth || 1) * span;
      props.onView(clampView(view.t0 + d, span));
    }
  };
  // React's wheel listeners are passive, which can't stop the page scrolling, so it's added directly.
  const wheelBox = useRef<HTMLDivElement>(null);
  const wheel = useRef(onWheel);
  wheel.current = onWheel;
  useEffect(() => {
    const el = wheelBox.current;
    if (!el) return;
    const listener = (e: WheelEvent) => wheel.current(e, el);
    el.addEventListener("wheel", listener, { passive: false });
    return () => el.removeEventListener("wheel", listener);
  }, []);

  const centreOn = (e: ReactPointerEvent<HTMLDivElement>) => {
    const span = view.t1 - view.t0;
    props.onView(clampView(timeAt(e, 0, duration) - span / 2, span));
  };

  const onOverviewDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    panning.current = true;
    e.currentTarget.setPointerCapture(e.pointerId);
    centreOn(e);
  };

  return (
    <div ref={box} className="select-none">
      <Names tracks={shown} duration={duration} current={props.current ?? null} onPick={(tr) => {
        props.onSelect({ track: tr.index, edge: "start" });
        props.onView(clampView(tr.starts_at - (view.t1 - view.t0) / 2, view.t1 - view.t0));
      }} />
      <div className="relative cursor-pointer" style={{ height: OVER_H }}
        aria-label="Whole recording: click or drag to bring a place into the zoomed view"
        onPointerDown={onOverviewDown}
        onPointerMove={(e) => panning.current && centreOn(e)}
        onPointerUp={() => { panning.current = false; }}>
        <canvas ref={over} className="absolute inset-0" />
        <canvas ref={overPlay} className="pointer-events-none absolute inset-0" />
      </div>
      <div ref={wheelBox} className="relative touch-none border-t border-ink" style={{ height: DETAIL_H + AXIS_H, cursor: (trimDrag && !trimDrag.saving) || hoverEdge ? "ew-resize" : "text" }}
        aria-label="Zoomed view: drag a track's start or end to adjust it (the arrow keys nudge the one selected), click to listen from there"
        onPointerDown={onDetailDown} onPointerMove={onDetailMove} onPointerUp={onDetailUp} onPointerCancel={onDetailUp}
        onPointerLeave={() => hoverFlag(null)} onContextMenu={onDetailMenu}>
        <canvas ref={detail} className="absolute inset-0" />
        <canvas ref={detailPlay} className="pointer-events-none absolute inset-x-0 top-0" />
        {hovered && flagHover && (
          // Behind the flag's right edge, slid out from under it: filled like the flag on a click found, outlined in
          // grey on one where nothing stood out.
          <div className={cx("absolute overflow-hidden", !flagHover.open && "pointer-events-none")}
            style={{ left: Math.round(((hovered.found ?? hovered.at) - view.t0) / (view.t1 - view.t0) * width) + CLICK_W - 1,
                     top: DETAIL_H - FLAG_H, width: CLICK_X_W, height: FLAG_H }}>
            <button type="button" aria-label="Remove this mark" {...help("Remove the mark")} aria-hidden={!flagHover.open}
              tabIndex={-1}
              className={cx("grid size-full place-items-center border transition-transform duration-150 ease-out motion-reduce:transition-none",
                hovered.found !== null ? "border-accent bg-accent text-on-accent" : "border-mute bg-panel text-mute",
                "hover:border-ink hover:bg-ink hover:text-paper", flagHover.open ? "translate-x-0" : "-translate-x-full")}
              onPointerDown={(e) => e.stopPropagation()}
              onClick={(e) => { e.stopPropagation(); setFlagHover(null); props.onRemoveMark?.(hovered); }}>
              <Icon name="close" className="size-2.5" />
            </button>
          </div>
        )}
        {props.busy && (
          <div className="pointer-events-none absolute inset-x-0 top-0 grid place-items-center" style={{ height: DETAIL_H }}
            role="status" aria-live="polite">
            <div className="flex items-center gap-3 border border-ink bg-panel px-4 py-2 text-sm">
              <Spinner className="text-accent-ink" /> {props.busy}
            </div>
          </div>
        )}
      </div>
      {menu.element}
    </div>
  );
}

const HATCH = "repeating-linear-gradient(-45deg, var(--line-strong) 0 1px, transparent 1px 5px)";

/** Over the overview, each track's number across its part of the recording, in a box ruled either side, the track
 * that's open inverted, and one that's left out struck through; hatched where no track is, such as the flip. A number brings its track's start into view. */
function Names({ tracks, duration, current, onPick }: {
  tracks: PlanTrack[]; duration: number; current: number | null; onPick: (tr: PlanTrack) => void;
}) {
  const at = (t: number) => `${(Math.min(Math.max(t, 0), duration) / duration) * 100}%`;
  const span = (a: number, b: number) => `${((Math.min(b, duration) - Math.max(a, 0)) / duration) * 100}%`;
  const gaps: [number, number][] = [];
  let from = 0;
  for (const tr of tracks) {
    if (tr.starts_at > from) gaps.push([from, tr.starts_at]);
    from = Math.max(from, tr.ends_at);
  }
  if (from < duration) gaps.push([from, duration]);
  return (
    <div className="relative h-[18px] overflow-hidden border-b border-ink text-scale">
      {gaps.map(([a, b]) => (
        <span key={a} aria-hidden className="absolute inset-y-0" style={{ left: at(a), width: span(a, b), backgroundImage: HATCH }} />
      ))}
      {tracks.map((tr) => (
        <button key={tr.index} type="button" onClick={() => onPick(tr)} {...help(`${trackNumber(tr)}: ${tr.title}${tr.make ? "" : " (left out)"}`)}
          aria-label={`Show the start of ${trackNumber(tr)}`}
          className={cx("absolute inset-y-0 truncate px-1 text-left",
            tr.starts_at > 0 && "border-l border-ink", tr.ends_at < duration && "border-r border-ink",
            tr.index === current ? "bg-ink text-paper" : "bg-panel hover:bg-hover",
            !tr.make && cx("line-through", tr.index !== current && "text-mute"))}
          style={{ left: at(tr.starts_at), width: span(tr.starts_at, tr.ends_at) }}>
          {trackNumber(tr)}
        </button>
      ))}
    </div>
  );
}
