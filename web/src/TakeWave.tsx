// The last six minutes of the take, as it records.

import { memo, useEffect, useRef, type RefObject } from "react";
import { CANVAS_FONT, colours, hatch, setup, SPLIT_H, SPLIT_W, splitFlag, useWidth } from "./canvas";
import { duration } from "./format";
import { FRAME_S, pos, TARGET, WINDOW_FRAMES, WINDOW_S, type Recent } from "./take";
import { useTheme } from "./theme";

// New audio is drawn at Now, NOW_AT of the way across, and slides left; what's right of Now stays empty.
const NOW_AT = 0.84;
const AXIS_H = 22;                    // (px) under the waveform: each minute's time

/** The last six minutes of the take, drawn as the rip's waveform is: the loudest peak in each pixel's time, solid in
 * proportion to full scale, with the quiet detail (the meters' dB scale) behind it in hairlines. The newest audio is
 * at the Now line ("End" once it's stopped) and slides left; until six minutes have passed, it starts at a dashed
 * "Start". Each minute's time under it, and a flag at each split set (`splits`, s). Drawn in an animation frame when
 * there's something new (so not while the tab is hidden), and never because something else on the page changed. */
export const TakeWave = memo(function TakeWave({ recent, ended, splits, height = 150 }: {
  recent: RefObject<Recent>; ended: boolean; splits: number[]; height?: number;
}) {
  const theme = useTheme();     // redrawn in the page's colours when light or dark changes
  const ref = useRef<HTMLCanvasElement>(null);
  const pressedLabel = useRef<HTMLSpanElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box);
  const now = Math.floor(width * NOW_AT);                   // (px) Now: the audio is drawn in the columns left of it

  useEffect(() => {
    let frame = 0, drawn = -1;
    const draw = () => {
      frame = requestAnimationFrame(draw);
      const canvas = ref.current, r = recent.current;
      if (!canvas || !width || r.frames === drawn) return;
      drawn = r.frames;
      const full = height + AXIS_H, dpr = window.devicePixelRatio || 1;
      let ctx: CanvasRenderingContext2D;
      if (canvas.width === Math.round(width * dpr) && canvas.height === Math.round(full * dpr)) {
        ctx = canvas.getContext("2d")!;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, width, full);
      } else ctx = setup(canvas, width, full);
      const c = colours();
      const perPx = WINDOW_S / now;                         // (s) a pixel's time
      const total = r.frames * FRAME_S;                     // (s) recorded
      const xOf = (t: number) => now - (total - t) / perPx;
      const mid = height / 2, half = mid - 6;

      ctx.font = CANVAS_FONT;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      for (let m = Math.max(0, Math.ceil((total - WINDOW_S) / 60)); m * 60 <= total; m++) {
        const x = Math.round(xOf(m * 60));
        if (x < 0) continue;
        ctx.fillStyle = c.line;                             // a hairline at each minute, and its time under it
        ctx.fillRect(x, 0, 1, height);
        ctx.fillStyle = c.lineStrong;
        ctx.fillRect(x, height, 1, 4);
        if (x >= 16 && x <= now - 16) {
          ctx.fillStyle = c.mute;
          ctx.fillText(duration(m * 60), x, height + 7);
        }
      }
      ctx.fillStyle = c.lineStrong;
      ctx.fillRect(0, height, width, 1);
      ctx.strokeStyle = c.line;                             // the band the loudest parts should peak in
      ctx.setLineDash([2, 3]);
      for (const db of TARGET) {
        const y = pos(db) * half;
        ctx.beginPath(); ctx.moveTo(0, mid - y); ctx.lineTo(now, mid - y); ctx.moveTo(0, mid + y); ctx.lineTo(now, mid + y); ctx.stroke();
      }
      // Each column: the loudest of the frames in its time.
      const detail = hatch(ctx, c.ink);
      const first = Math.max(0, r.frames - WINDOW_FRAMES);
      for (let x = 0; x < now; x++) {
        const end = Math.floor((total - (now - x - 1) * perPx) / FRAME_S);   // (frames) the column's time
        if (end <= first) continue;                         // before Record was pressed, or six minutes ago
        const a = Math.max(first, Math.floor((total - (now - x) * perPx) / FRAME_S));
        const b = Math.min(r.frames, Math.max(a + 1, end));
        let peak = -Infinity;
        for (let f = a; f < b; f++) peak = Math.max(peak, r.peaks[f % WINDOW_FRAMES]);
        if (!Number.isFinite(peak)) continue;
        const quiet = Math.max(0.5, pos(peak) * half);
        const loud = Math.max(0.5, Math.min(1, 10 ** (peak / 20)) * half);
        ctx.fillStyle = detail;
        ctx.fillRect(x, mid - quiet, 1, 2 * quiet);
        ctx.fillStyle = c.ink;
        ctx.fillRect(x, mid - loud, 1, 2 * loud);
      }
      const pressed = Math.round(xOf(0));                   // the "Start" marker, until it's slid out of view
      const label = pressedLabel.current;
      if (pressed > 0) {
        ctx.strokeStyle = c.mute;
        ctx.setLineDash([3, 3]);
        ctx.beginPath(); ctx.moveTo(pressed + 0.5, 0); ctx.lineTo(pressed + 0.5, height); ctx.stroke();
      }
      ctx.setLineDash([]);
      if (label) {
        label.hidden = pressed <= 0;
        label.style.left = `${pressed}px`;
        label.style.transform = pressed < 120 ? "none" : "translateX(-100%)";
      }
      for (const t of splits) {                             // along the bottom: "Now" has the top
        const x = Math.round(xOf(t));
        if (x < -SPLIT_W) continue;
        ctx.fillStyle = c.ink;
        ctx.fillRect(x, 0, 1, height);
        splitFlag(ctx, x, height - SPLIT_H, c);
      }
      ctx.fillStyle = c.accent;                             // Now
      ctx.fillRect(now, 0, 1, height);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [recent, width, height, now, theme, splits]);

  return (
    <div ref={box} className="relative">
      <canvas ref={ref} className="block" aria-label={waveSaid(splits)} style={{ height: height + AXIS_H }} />
      <span ref={pressedLabel} hidden className="absolute bottom-[30px] caps px-2 whitespace-nowrap text-ink-2">
        Start
      </span>
      <span className="absolute top-2 caps pl-2 text-accent-ink" style={{ left: now }}>
        {ended ? "End" : "Now"}
      </span>
    </div>
  );
});

const waveSaid = (splits: number[]) =>
  `The recording's waveform${splits.length ? `, split at ${splits.map((t) => duration(t)).join(", ")}` : ""}`;
