// Drawing on a canvas: the page's colours and font, a canvas as wide as its box, and the hairlines the quiet detail of
// a waveform is filled with.

import { useLayoutEffect, useState, type RefObject } from "react";

/** The page's colours, from its CSS, for drawing on canvases (light or dark as the page is). */
export function colours() {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string) => css.getPropertyValue(name).trim();
  return {
    ink: v("--ink"), ink2: v("--ink-2"), mute: v("--mute"), faint: v("--faint"), line: v("--line"),
    lineStrong: v("--line-strong"), accent: v("--accent"), panel: v("--panel"), paper: v("--paper"),
  };
}

/** The page's font, for words drawn on a canvas. */
export const CANVAS_FONT = `10px "JetBrains Mono Variable", ui-monospace, Menlo, monospace`;

/** How wide an element is (px), kept as it changes: a canvas is drawn as wide as its box. */
export function useWidth(ref: RefObject<HTMLElement | null>) {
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

/** A canvas made ready to draw on, `width` by `height` px at the screen's own resolution, and cleared. */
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

const SPLIT = "SPLIT";
export const SPLIT_W = flagWidth(SPLIT), SPLIT_H = 17;   // (px) as a start's flag is

/** The flag of a split set while recording, its left edge on what it marks. */
export function splitFlag(ctx: CanvasRenderingContext2D, x: number, y: number, c: { ink: string; panel: string }) {
  flag(ctx, SPLIT, x, y, c);
}

/** (px) How wide a flag with these words is. */
export function flagWidth(words: string) {
  return words.length * 6 + 12;
}

/** A flag with these words, its left edge at x. */
export function flag(ctx: CanvasRenderingContext2D, words: string, x: number, y: number, c: { ink: string; panel: string }) {
  const w = flagWidth(words);
  ctx.save();
  ctx.setLineDash([]);
  ctx.lineWidth = 1;
  ctx.fillStyle = c.panel;
  ctx.fillRect(x, y, w, SPLIT_H);
  ctx.strokeStyle = c.ink;
  ctx.strokeRect(x + 0.5, y + 0.5, w - 1, SPLIT_H - 1);
  ctx.fillStyle = c.ink;
  ctx.font = CANVAS_FONT;
  ctx.textAlign = "center";
  ctx.textBaseline = "middle";
  ctx.fillText(words, x + w / 2, y + SPLIT_H / 2 + 0.5);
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
