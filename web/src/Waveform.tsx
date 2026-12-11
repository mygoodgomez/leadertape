// The recording as a waveform: an overview of the whole thing, and a zoomed view where each track's in and
// out points can be dragged. Drawn on canvases from the peaks the server computed when it analysed the
// recording. (Where one track's file ends and the next's may start is the server's business: dragging an
// edge past it moves it along.)

import { useEffect, useLayoutEffect, useRef, useState, type PointerEvent as ReactPointerEvent } from "react";
import type { Peaks, PlanTrack } from "./api";
import { player } from "./player";
import { useTheme } from "./theme";
import { CANVAS_FONT, Spinner, colours, cx } from "./ui";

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
  busy?: string | null;                          // shown over the zoomed view, such as while the audio loads
  current?: number | null;                       // the track the review is on, inverted in the names over the overview
  onView: (v: View) => void;
  onSelect: (edge: EdgeRef) => void;
  onSeek: (time: number) => void;
  onTrim?: (track: number, edge: Edge, time: number) => void;   // a track's start or end dragged to a new place
}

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
// The flags on each track's start and end, "START // A2" and "END // A1", along the top of the zoomed view, each
// on its track's side: as wide as their words (the canvas font is monospaced, 6px a letter and 1px between).
const DETAIL_H = 180;
const FLAG_H = 15, FLAG_Y = 0;
const flagText = (tr: PlanTrack, edge: Edge) => `${edge === "start" ? "START" : "END"} // ${trackNumber(tr)}`;
const flagW = (tr: PlanTrack, edge: Edge) => flagText(tr, edge).length * 7 + 9;
const MIN_SPAN = 2;
// The overview: the waveform, and a lane under it with a mark for each track's start and end, a stem down from
// the waveform with a small flag at its foot on the track's side, as the zoomed view's START and END flags hang low
// on theirs (so where one track ends and the next starts reads as ] [, however close).
const OVER_WAVE_H = 50, LANE_H = 8, OVER_H = OVER_WAVE_H + LANE_H;
const MARK_W = 5, MARK_TOP = OVER_WAVE_H, FLAG_TOP = OVER_H - 1 - MARK_W;

/** Colours read from CSS, so light and dark mode both work: ink, and orange for what's live or to check. */
function palette() {
  const c = colours();
  return { edge: c.ink, dragging: c.accent, excluded: c.line, wave: c.ink, pad: c.mute, outside: c.lineStrong, flagged: c.accent,
    play: c.accent, mark: c.accent, veil: c.panel, windowEdge: c.ink, text: c.mute, grid: c.lineStrong,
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

/** Where an in or out point's mark goes on the overview: its stem, kept on the canvas at either end. */
function markX(t: number, duration: number, width: number) {
  return Math.min(Math.max(0, Math.round((t / duration) * width)), width - 1);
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

/** The waveform: in proportion to the peaks, solid, with the quiet detail (the dB scale) behind it in hairlines.
 * `tracks` null: all of it is music (a made file's, as Done plays it). */
export function drawWave(ctx: CanvasRenderingContext2D, p: Peaks, tracks: PlanTrack[] | null, t0: number, t1: number,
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

  // The overview: the whole recording, with each track's in and out points and the zoomed window marked.
  useEffect(() => {
    if (!over.current || !width) return;
    const c = palette();
    const ctx = setup(over.current, width, OVER_H);
    drawWave(ctx, peaks, shown, 0, duration, width, 2, OVER_WAVE_H - 4);
    // The track changes to check, in orange, so they can be found from afar.
    ctx.fillStyle = c.flagged;
    for (const i of props.toCheck) {
      if (!shown[i + 1]) continue;
      const x = Math.round((changeAt(shown, i) / duration) * width);
      ctx.fillRect(x, 0, 1, OVER_WAVE_H);
      ctx.fillRect(x - 2, 0, 5, 3);
    }
    // The zoomed window: the rest veiled, the window outlined.
    const x0 = Math.round((view.t0 / duration) * width), x1 = Math.max(x0 + 3, Math.round((view.t1 / duration) * width));
    ctx.fillStyle = c.veil;
    ctx.globalAlpha = 0.4;
    ctx.fillRect(0, 0, x0, OVER_H);
    ctx.fillRect(x1, 0, width - x1, OVER_H);
    ctx.globalAlpha = 1;
    // Each track's start and end, in the lane under the waveform: filled where set by hand, hollow where
    // automatic, as on the zoomed view's START and END flags; orange while dragged and while selected. Over the
    // veil, since the ones outside the zoomed window are the ones to find; the live ones last, so they're on
    // top where marks touch.
    const marks = shown.flatMap((tr) => (["start", "end"] as const).map((edge) => ({
      edge, x: markX(edge === "start" ? tr.starts_at : tr.ends_at, duration, width),
      set: edge === "start" ? tr.start_set : tr.end_set, on: isLive(tr.index, edge),
    }))).sort((a, b) => +a.on - +b.on);
    for (const { edge, x, set, on } of marks) {
      ctx.fillStyle = on ? c.dragging : c.edge;
      ctx.fillRect(x, MARK_TOP, 1, FLAG_TOP - MARK_TOP);
      const fx = edge === "start" ? x : x - MARK_W + 1;
      if (set || on) ctx.fillRect(fx, FLAG_TOP, MARK_W, MARK_W);
      else {
        ctx.fillStyle = c.veil;
        ctx.fillRect(fx, FLAG_TOP, MARK_W, MARK_W);
        ctx.strokeStyle = c.edge;
        ctx.lineWidth = 1;
        ctx.strokeRect(fx + 0.5, FLAG_TOP + 0.5, MARK_W - 1, MARK_W - 1);
      }
    }
    ctx.strokeStyle = c.windowEdge;
    ctx.lineWidth = 1;
    ctx.strokeRect(x0 + 0.5, 0.5, x1 - x0 - 1, OVER_H - 1);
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
    // automatic, with a START or END flag on the track's side (filled where set by hand); orange while dragged
    // and while selected (for the arrow keys).
    ctx.lineWidth = 1;
    ctx.save();
    ctx.letterSpacing = "1px";
    ctx.textBaseline = "middle";
    ctx.textAlign = "center";
    for (const tr of shown) {
      for (const [edge, at, set] of [["start", tr.starts_at, tr.start_set], ["end", tr.ends_at, tr.end_set]] as const) {
        const w = flagW(tr, edge);
        if (at < t0 - w * (t1 - t0) / width || at > t1 + w * (t1 - t0) / width) continue;
        const x = Math.round(tx(at));
        const dragging = isLive(tr.index, edge);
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
        ctx.fillText(flagText(tr, edge), fx + w / 2 + 0.5, FLAG_Y + FLAG_H / 2 + 0.5);
      }
    }
    ctx.restore();
    ctx.lineWidth = 1;
    ctx.fillStyle = c.mark;
    for (const m of props.marks ?? []) {
      if (m < t0 || m > t1) continue;
      ctx.fillRect(Math.round(tx(m)), DETAIL_H - 9, 1, 9);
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

  const onDetailDown = (e: ReactPointerEvent<HTMLDivElement>) => {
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

  /** The in or out point whose mark is under the pointer, in the overview's lane: on its flag or stem, else
   * the nearest within a few pixels. */
  const markAt = (e: ReactPointerEvent<HTMLDivElement>): EdgeAt | null => {
    const r = e.currentTarget.getBoundingClientRect();
    if (e.clientY - r.top < OVER_WAVE_H) return null;
    const x = e.clientX - r.left;
    const reach = e.pointerType === "touch" ? 8 : 3;
    let best: EdgeAt | null = null, bestD = Infinity;
    for (const tr of shown) {
      for (const [edge, t] of [["start", tr.starts_at], ["end", tr.ends_at]] as const) {
        const at = markX(t, duration, r.width);
        const [a, b] = edge === "start" ? [at, at + MARK_W] : [at - MARK_W + 1, at + 1];
        const d = x < a ? a - x : x > b ? x - b : 0;
        if (d <= reach && d < bestD) [best, bestD] = [{ track: tr.index, edge, t }, d];
      }
    }
    return best;
  };

  const onOverviewDown = (e: ReactPointerEvent<HTMLDivElement>) => {
    // On an in or out point's mark: select it (for the arrow keys) and bring it into the middle of the zoomed view.
    const mark = markAt(e);
    if (mark) {
      props.onSelect({ track: mark.track, edge: mark.edge });
      const span = view.t1 - view.t0;
      props.onView(clampView(mark.t - span / 2, span));
      return;
    }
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
        aria-label="Whole recording: click to bring a place into the zoomed view, or a track's start or end (the marks under the waveform) to select it"
        onPointerDown={onOverviewDown}
        onPointerMove={(e) => panning.current && centreOn(e)}
        onPointerUp={() => { panning.current = false; }}>
        <canvas ref={over} className="absolute inset-0" />
        <canvas ref={overPlay} className="pointer-events-none absolute inset-0" />
      </div>
      <div ref={wheelBox} className="relative touch-none border-t border-ink" style={{ height: DETAIL_H + AXIS_H, cursor: (trimDrag && !trimDrag.saving) || hoverEdge ? "ew-resize" : "text" }}
        aria-label="Zoomed view: drag a track's start or end to adjust it (the arrow keys nudge the one selected), click to listen from there"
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

const HATCH = "repeating-linear-gradient(-45deg, var(--line-strong) 0 1px, transparent 1px 5px)";

/** Over the overview, each track's number across its part of the recording, the track the review is on inverted;
 * hatched where no track is, such as the flip. A number brings its track's start into view. */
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
    <div className="relative h-[18px] overflow-hidden border-b border-ink text-[0.62rem] tracking-[0.1em]">
      {gaps.map(([a, b]) => (
        <span key={a} aria-hidden className="absolute inset-y-0" style={{ left: at(a), width: span(a, b), backgroundImage: HATCH }} />
      ))}
      {tracks.map((tr) => (
        <button key={tr.index} type="button" onClick={() => onPick(tr)} title={`${trackNumber(tr)}: ${tr.title}`}
          aria-label={`Show the start of ${trackNumber(tr)}`}
          className={cx("absolute inset-y-0 truncate px-1 text-left transition-colors",
            tr.starts_at > 0 && "border-l border-ink",
            tr.index === current ? "bg-ink text-paper" : "bg-panel hover:bg-ink/[0.07]")}
          style={{ left: at(tr.starts_at), width: span(tr.starts_at, tr.ends_at) }}>
          {trackNumber(tr)}
        </button>
      ))}
    </div>
  );
}
