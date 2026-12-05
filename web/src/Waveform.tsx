// The recording as a waveform: an overview of the whole thing, and a zoomed view where splits can be
// dragged. Drawn on canvases from the peaks the server computed when it analysed the recording.

import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import type { Peaks, PlanTrack } from "./api";
import { player } from "./player";
import { CANVAS_FONT, Spinner, colours } from "./ui";

export interface View {
  t0: number;
  t1: number;
}

interface Props {
  peaks: Peaks;
  duration: number;
  tracks: PlanTrack[];
  view: View;
  selected: number | null;                       // the selected split
  dragTimes: Record<number, number>;             // splits being moved, not saved yet
  marks?: number[];                              // clicks that declick will repair
  busy?: string | null;                          // shown over the zoomed view, such as while the audio loads
  onView: (v: View) => void;
  onSelect: (split: number) => void;
  onMove: (split: number, time: number) => void;
  onDrag: (split: number, time: number | null) => void;
  onSeek: (time: number) => void;
  onTrim?: (track: number, edge: Edge, time: number) => void;   // a track's start or end dragged to a new place
}

export type Edge = "start" | "end";

/** Where a track's start or end can be dragged to: 1 s from its other edge, and up to the split beside it or
 * past it, pushing the split and the next track's start (or the one before's end) along, as far as they can go. */
function edgeRange(tracks: PlanTrack[], i: number, edge: Edge): [number, number] {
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
// The IN and OUT flags on each track's start and end, near the bottom of the zoomed view.
const DETAIL_H = 232;
const FLAG_H = 15, FLAG_Y = DETAIL_H - 14 - FLAG_H, FLAG_W = { start: 23, end: 30 };
const MIN_SPAN = 2;

/** Colours read from CSS, so light and dark mode both work: ink, and orange for what's live or to check. */
function palette() {
  const c = colours();
  return { edge: c.ink, dragging: c.accent, excluded: c.line, wave: c.ink, pad: c.mute, outside: c.lineStrong, split: c.ink, flagged: c.accent, selected: c.accent,
    candidate: c.accent, play: c.accent, mark: c.accent, veil: c.panel, windowEdge: c.ink, text: c.mute, grid: c.lineStrong,
    axis: c.ink };
}

/** Horizontal hairlines, one device pixel every three, in a colour: the quiet detail's fill. */
function hatch(ctx: CanvasRenderingContext2D, colour: string) {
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

function useWidth(ref: React.RefObject<HTMLElement | null>) {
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

function setup(canvas: HTMLCanvasElement, width: number, height: number) {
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

/** Where each moment belongs: a track's music, the padding kept around it, or nothing kept. */
function regionAt(tracks: PlanTrack[], t: number): "music" | "pad" | "outside" {
  for (const tr of tracks) {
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

/** The waveform: in proportion to the peaks, solid, with the quiet detail (the dB scale) behind it in hairlines. */
function drawWave(ctx: CanvasRenderingContext2D, p: Peaks, tracks: PlanTrack[], t0: number, t1: number,
                  width: number, top: number, height: number) {
  const c = palette();
  const n = p.data.length / 2;
  const mid = top + height / 2;
  const half = height / 2 - 1;
  const { linear, db } = heightTables(p);
  const perPx = (t1 - t0) / width;
  const fills = {
    music: [hatch(ctx, c.wave), c.wave], pad: [hatch(ctx, c.pad), c.pad], outside: [hatch(ctx, c.outside), c.outside],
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
    const region = regionAt(tracks, ta + perPx / 2);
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
  const { peaks, duration, tracks, view, selected, dragTimes } = props;
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box);
  const over = useRef<HTMLCanvasElement>(null);
  const overPlay = useRef<HTMLCanvasElement>(null);
  const detail = useRef<HTMLCanvasElement>(null);
  const detailPlay = useRef<HTMLCanvasElement>(null);
  const [hoverSplit, setHoverSplit] = useState(false);
  const drag = useRef<{ split: number; moved: boolean } | null>(null);
  const [trimDrag, setTrimDrag] = useState<{ track: number; edge: Edge; t: number; moved: boolean; saving?: boolean } | null>(null);
  // A dropped start or end stays where it was dropped until the saved plan comes back (or, failing that, a moment).
  useEffect(() => setTrimDrag((d) => (d?.saving ? null : d)), [tracks]);
  useEffect(() => {
    if (!trimDrag?.saving) return;
    const t = setTimeout(() => setTrimDrag(null), 4000);
    return () => clearTimeout(t);
  }, [trimDrag?.saving]);
  const panning = useRef(false);
  const OVER_H = 60, AXIS_H = 18;

  const splits = tracks.flatMap((t) => (t.split_after ? [t.split_after] : []));
  // The tracks as drawn: with a start or end being dragged where it's been dragged to.
  // Pushed past the split beside it, the split and the other track's edge go along.
  const push = trimDrag ? pushed(tracks, trimDrag.track, trimDrag.edge, trimDrag.t) : null;
  const moveEdge = (t: PlanTrack, edge: Edge, at: number): PlanTrack => edge === "start"
    ? { ...t, starts_at: at, music_start: Math.max(t.music_start, at) }
    : { ...t, ends_at: at, music_end: Math.min(t.music_end, at) };
  const shown = trimDrag
    ? tracks.map((t) => t.index === trimDrag.track ? moveEdge(t, trimDrag.edge, trimDrag.t)
      : push?.moves && t.index === push.neighbour ? moveEdge(t, push.edge, trimDrag.t) : t)
    : tracks;
  const splitTime = (i: number) => dragTimes[i] ?? (push?.split === i ? trimDrag!.t : splits.find((s) => s.index === i)!.time);

  // The overview: the whole recording, with the zoomed window marked.
  useEffect(() => {
    if (!over.current || !width) return;
    const c = palette();
    const ctx = setup(over.current, width, OVER_H);
    drawWave(ctx, peaks, shown, 0, duration, width, 2, OVER_H - 4);
    for (const s of splits) {
      const x = Math.round((splitTime(s.index) / duration) * width);
      ctx.fillStyle = s.flagged ? c.flagged : s.index === selected ? c.selected : c.split;
      ctx.fillRect(x, 0, 1, OVER_H);
      ctx.fillRect(x - 2, 0, 5, 3);
    }
    // The zoomed window: the rest veiled, the window outlined.
    const x0 = Math.round((view.t0 / duration) * width), x1 = Math.max(x0 + 3, Math.round((view.t1 / duration) * width));
    ctx.fillStyle = c.veil;
    ctx.globalAlpha = 0.4;
    ctx.fillRect(0, 0, x0, OVER_H);
    ctx.fillRect(x1, 0, width - x1, OVER_H);
    ctx.globalAlpha = 1;
    ctx.strokeStyle = c.windowEdge;
    ctx.lineWidth = 1;
    ctx.strokeRect(x0 + 0.5, 0.5, x1 - x0 - 1, OVER_H - 1);
  });

  // The zoomed view: waveform, time axis, splits with handles, and other places a split could go.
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
    // What no track keeps, between one's end and the next's start: hatched, so the edges read as edges.
    ctx.save();
    ctx.strokeStyle = c.excluded;
    ctx.lineWidth = 1;
    const kept = shown.map((tr) => [tx(tr.starts_at), tx(tr.ends_at)] as const);
    const gaps: [number, number][] = [];
    let from = tx(0);
    for (const [a, b] of kept) {
      if (a > from) gaps.push([from, a]);
      from = Math.max(from, b);
    }
    if (from < tx(duration)) gaps.push([from, tx(duration)]);
    for (const [a, b] of gaps) {
      const lo = Math.max(0, a), hi = Math.min(width, b);
      if (hi <= lo) continue;
      ctx.save();
      ctx.beginPath();
      ctx.rect(lo, 0, hi - lo, DETAIL_H);
      ctx.clip();
      ctx.beginPath();
      for (let x = Math.floor(lo / 6) * 6 - DETAIL_H; x < hi; x += 6) {
        ctx.moveTo(x + 0.5, DETAIL_H);
        ctx.lineTo(x + 0.5 + DETAIL_H, 0);
      }
      ctx.stroke();
      ctx.restore();
    }
    ctx.restore();
    drawWave(ctx, peaks, shown, t0, t1, width, 6, DETAIL_H - 12);
    // Each track's start and end: a line the height of the view, solid where set by hand and dashed where
    // automatic, with an IN or OUT flag on the track's side (filled where set by hand); orange while dragged.
    ctx.lineWidth = 1;
    ctx.save();
    ctx.letterSpacing = "1px";
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";
    for (const tr of shown) {
      for (const [edge, at, set] of [["start", tr.starts_at, tr.start_set], ["end", tr.ends_at, tr.end_set]] as const) {
        const w = FLAG_W[edge];
        if (at < t0 - w * (t1 - t0) / width || at > t1 + w * (t1 - t0) / width) continue;
        const x = Math.round(tx(at));
        const dragging = trimDrag?.track === tr.index && trimDrag.edge === edge
          || (push?.moves && push.neighbour === tr.index && push.edge === edge);
        const colour = dragging ? c.dragging : c.edge;
        ctx.fillStyle = colour;
        if (set || dragging) ctx.fillRect(x, 0, 1, DETAIL_H);
        else for (let y = 0; y < DETAIL_H; y += 6) ctx.fillRect(x, y, 1, 4);
        const fx = edge === "start" ? x : x - w + 1;
        if (set || dragging) {
          ctx.fillRect(fx, FLAG_Y, w, FLAG_H);
          ctx.fillStyle = dragging ? "#fff" : c.veil;
        } else {
          ctx.fillStyle = c.veil;
          ctx.fillRect(fx, FLAG_Y, w, FLAG_H);
          ctx.strokeStyle = colour;
          ctx.strokeRect(fx + 0.5, FLAG_Y + 0.5, w - 1, FLAG_H - 1);
          ctx.fillStyle = colour;
        }
        ctx.fillText(edge === "start" ? "IN" : "OUT", fx + w / 2 + 0.5, FLAG_Y + FLAG_H / 2 + 0.5);
      }
    }
    ctx.restore();
    ctx.lineWidth = 1;
    ctx.fillStyle = c.mark;
    for (const m of props.marks ?? []) {
      if (m < t0 || m > t1) continue;
      ctx.fillRect(Math.round(tx(m)), DETAIL_H - 9, 1, 9);
    }
    for (const s of splits) {
      const t = splitTime(s.index);
      if (t < t0 || t > t1) continue;
      const x = Math.round(tx(t));
      const colour = s.index === selected ? c.selected : s.flagged ? c.flagged : c.split;
      ctx.fillStyle = colour;
      if (s.flagged && s.index !== selected) {
        for (let y = 0; y < DETAIL_H; y += 4) ctx.fillRect(x, y, 1, 2);
        ctx.strokeStyle = colour;
        ctx.lineWidth = 1;
        ctx.fillStyle = c.veil;
        ctx.fillRect(x - 4, 0, 9, 15);
        ctx.strokeRect(x - 3.5, 0.5, 8, 14);
      } else {
        ctx.fillRect(x, 0, 1, DETAIL_H);
        ctx.fillRect(x - 4, 0, 9, 15);
      }
      if (s.index === selected && s.flagged) {
        for (const ct of s.candidates) {
          if (ct < t0 || ct > t1) continue;
          const cx = tx(ct);
          ctx.fillStyle = c.candidate;
          ctx.beginPath();
          ctx.moveTo(cx, DETAIL_H - 9);
          ctx.lineTo(cx - 5, DETAIL_H);
          ctx.lineTo(cx + 5, DETAIL_H);
          ctx.fill();
        }
      }
    }
  });

  // The playhead, on its own canvases, redrawn every frame while playing.
  useEffect(() => {
    if (!width) return;
    let raf = 0;
    const c = palette();
    const draw = () => {
      const pos = player.position();
      for (const [canvas, h, a, b] of [[overPlay.current, OVER_H, 0, duration], [detailPlay.current, DETAIL_H, view.t0, view.t1]] as const) {
        if (!canvas) continue;
        const ctx = setup(canvas, width, h);
        if (pos !== null && pos >= a && pos <= b) {
          ctx.fillStyle = c.play;
          const x = Math.round(((pos - a) / (b - a)) * width);
          ctx.fillRect(x, 0, 2, h);
          ctx.fillRect(x - 2, 0, 6, 4);
        }
      }
      raf = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(raf);
  }, [width, view.t0, view.t1, duration]);

  const timeAt = (e: ReactPointerEvent<HTMLElement>, a: number, b: number) => {
    const r = e.currentTarget.getBoundingClientRect();
    return a + ((e.clientX - r.left) / r.width) * (b - a);
  };

  const nearSplit = (e: ReactPointerEvent<HTMLElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - r.left;
    let best: number | null = null, dist = HANDLE_PX * (e.pointerType === "touch" ? 2.5 : 1);
    for (const s of splits) {
      const sx = ((splitTime(s.index) - view.t0) / (view.t1 - view.t0)) * r.width;
      if (Math.abs(sx - x) <= dist) {
        best = s.index;
        dist = Math.abs(sx - x);
      }
    }
    return best;
  };

  /** The track start or end under the pointer, if any. Where a split is just as close, the lower half of
   * the view goes to the start or end (its IN or OUT flag is down there) and the upper half to the split. */
  const nearEdge = (e: ReactPointerEvent<HTMLElement>): { track: number; edge: Edge } | null => {
    if (!props.onTrim) return null;
    const r = e.currentTarget.getBoundingClientRect();
    const x = e.clientX - r.left;
    const edges = tracks.flatMap((tr) => [
      { track: tr.index, edge: "start" as Edge, d: Math.abs(((tr.starts_at - view.t0) / (view.t1 - view.t0)) * r.width - x) },
      { track: tr.index, edge: "end" as Edge, d: Math.abs(((tr.ends_at - view.t0) / (view.t1 - view.t0)) * r.width - x) },
    ]);
    // On an IN or OUT flag: that edge.
    const y = e.clientY - r.top;
    if (y >= FLAG_Y && y <= FLAG_Y + FLAG_H) {
      const flag = edges.find((c) => {
        const at = (((c.edge === "start" ? tracks[c.track].starts_at : tracks[c.track].ends_at) - view.t0) / (view.t1 - view.t0)) * r.width;
        return c.edge === "start" ? x >= at && x <= at + FLAG_W.start : x <= at && x >= at - FLAG_W.end;
      });
      if (flag) return { track: flag.track, edge: flag.edge };
    }
    const best = edges.filter((c) => c.d <= HANDLE_PX * (e.pointerType === "touch" ? 2.5 : 1)).sort((a, b) => a.d - b.d)[0];
    if (!best || (nearSplit(e) !== null && y < DETAIL_H / 2)) return null;
    return { track: best.track, edge: best.edge };
  };

  const nearCandidate = (e: ReactPointerEvent<HTMLElement>) => {
    const s = splits.find((s) => s.index === selected);
    if (!s || !s.flagged) return null;
    const r = e.currentTarget.getBoundingClientRect();
    if (e.clientY - r.top < DETAIL_H - 22) return null;
    const x = e.clientX - r.left;
    return s.candidates.find((ct) => Math.abs(((ct - view.t0) / (view.t1 - view.t0)) * r.width - x) < 8) ?? null;
  };

  const clampView = (t0: number, span: number): View => {
    span = Math.min(Math.max(span, MIN_SPAN), duration);
    t0 = Math.min(Math.max(0, t0), duration - span);
    return { t0, t1: t0 + span };
  };

  const onDetailDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    const cand = nearCandidate(e);
    if (cand !== null && selected !== null) {
      props.onMove(selected, cand);
      return;
    }
    const edge = nearEdge(e);
    if (edge) {
      e.currentTarget.setPointerCapture(e.pointerId);
      const tr = tracks[edge.track];
      setTrimDrag({ ...edge, t: edge.edge === "start" ? tr.starts_at : tr.ends_at, moved: false });
      return;
    }
    const s = nearSplit(e);
    if (s !== null) {
      e.currentTarget.setPointerCapture(e.pointerId);
      drag.current = { split: s, moved: false };
      props.onSelect(s);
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
    if (drag.current) {
      drag.current.moved = true;
      const t = Math.min(Math.max(timeAt(e, view.t0, view.t1), view.t0), view.t1);
      props.onDrag(drag.current.split, t);
      return;
    }
    setHoverSplit(nearEdge(e) !== null || nearSplit(e) !== null || nearCandidate(e) !== null);
  };

  const onDetailUp = () => {
    if (trimDrag && !trimDrag.saving) {
      if (trimDrag.moved) {
        props.onTrim?.(trimDrag.track, trimDrag.edge, trimDrag.t);
        setTrimDrag({ ...trimDrag, saving: true });
      } else setTrimDrag(null);
      return;
    }
    const d = drag.current;
    drag.current = null;
    if (d?.moved && dragTimes[d.split] !== undefined) props.onMove(d.split, dragTimes[d.split]);
    else if (d) props.onDrag(d.split, null);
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
      const next = span * Math.exp(e.deltaY * 0.01);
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

  return (
    <div ref={box} className="select-none">
      <div className="relative cursor-pointer" style={{ height: OVER_H }} aria-label="Whole recording"
        onPointerDown={(e) => { panning.current = true; e.currentTarget.setPointerCapture(e.pointerId); centreOn(e); }}
        onPointerMove={(e) => panning.current && centreOn(e)}
        onPointerUp={() => { panning.current = false; }}>
        <canvas ref={over} className="absolute inset-0" />
        <canvas ref={overPlay} className="pointer-events-none absolute inset-0" />
      </div>
      <div ref={wheelBox} className="relative mt-3 touch-none" style={{ height: DETAIL_H + AXIS_H, cursor: drag.current || (trimDrag && !trimDrag.saving) || hoverSplit ? "ew-resize" : "text" }}
        aria-label="Zoomed view: drag an in or out point to adjust it, click to listen from there"
        onPointerDown={onDetailDown} onPointerMove={onDetailMove} onPointerUp={onDetailUp} onPointerCancel={onDetailUp}>
        <canvas ref={detail} className="absolute inset-0" />
        <canvas ref={detailPlay} className="pointer-events-none absolute inset-x-0 top-0" />
        {props.busy && (
          <div className="pointer-events-none absolute inset-x-0 top-0 grid place-items-center" style={{ height: DETAIL_H }}
            role="status" aria-live="polite">
            <div className="flex items-center gap-3 border border-ink bg-panel px-4 py-2 text-sm">
              <Spinner className="text-accent-ink" /> {props.busy}
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
