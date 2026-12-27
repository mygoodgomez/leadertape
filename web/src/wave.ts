// A waveform drawn from its peaks, and the hatching where no track is: the same on Review, in the close-ups, on Files
// and in the Recording box.

import type { Peaks, PlanTrack } from "./api";
import { colours, hatch } from "./canvas";

/** Colours read from CSS, so light and dark mode both work: ink, and orange for what's live or to check. */
export function palette() {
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
