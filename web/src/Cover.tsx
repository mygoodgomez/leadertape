// A release's cover, dithered, or a drawn record where there's none.

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { ownTask } from "./api";
import { ditherCover, type CoverPixels } from "./dither";
import { cx } from "./ui";

/** A record, in line, for a release without cover art. `turning`: it's being recorded, so it turns, at 33⅓.
 * When it stops, it stays at the angle it reached, as a record does, rather than jumping back. */
export function Disc({ className = "size-12", bare = false, turning = false }: { className?: string; bare?: boolean; turning?: boolean }) {
  const [turned, setTurned] = useState(turning);
  if (turning && !turned) setTurned(true);
  return (
    <div className={cx("grid shrink-0 place-items-center bg-panel", !bare && "border border-ink", className)}>
      <svg viewBox="0 0 32 32" className={cx("size-4/5 text-ink", turned && "disc-turn", turned && !turning && "disc-stopped")}
        aria-hidden fill="none"
        stroke="currentColor" strokeWidth="0.6">
        <circle cx="16" cy="16" r="14" />
        <circle cx="16" cy="16" r="11" strokeDasharray="1 1.5" />
        <circle cx="16" cy="16" r="8" strokeDasharray="1 1.5" />
        <circle cx="16" cy="16" r="5" />
        <circle cx="16" cy="16" r="1" fill="currentColor" />
        {/* A tick on the label: every ring is round, so without it a turning record would look still. */}
        <line x1="16" y1="12" x2="16" y2="14.2" strokeWidth="1.2" />
      </svg>
    </div>
  );
}

/** A release's cover, or a drawn record where there's none. `bare`: without its border, as in a grid of them.
 * Shown as a dither of itself (DitheredCover); art that arrives where there was none develops into it.
 * `turning`: the rip is being recorded, so the drawn record turns (a cover stays as it is). `lazy`: one of many, loaded
 * as it comes into view. */
export function Cover({ url, className = "size-12", bare = false, turning = false, lazy = false }: {
  url: string | null; className?: string; bare?: boolean; turning?: boolean; lazy?: boolean;
}) {
  const [failed, setFailed] = useState<string | null>(null);
  // Only art that appears while you look develops: not a cover that was there when the page drew it, nor one
  // changed for another.
  const [was, setWas] = useState(url);
  const [arrived, setArrived] = useState<string | null>(null);
  if (url !== was) {
    setWas(url);
    if (!was && url) setArrived(url);
  }
  if (!url || failed === url) return <Disc className={className} bare={bare} turning={turning} />;
  return <DitheredCover key={url} url={url} lazy={lazy} develop={arrived === url} onError={() => setFailed(url)}
    className={cx(!bare && "border border-ink", className)} />;
}

// How a cover comes up: loading (nothing, or the drawn record if it's developing); placeholder, coarse and finer,
// the steps of developing; done, its dither; plain, the image itself, if its pixels couldn't be read.
type CoverStage = "loading" | "placeholder" | "coarse" | "finer" | "done" | "plain";
const DEVELOP: Partial<Record<CoverStage, CoverStage>> = { placeholder: "coarse", coarse: "finer", finer: "done" };
const COARSENESS: Partial<Record<CoverStage, number>> = { coarse: 4, finer: 2, done: 1 };

// Pointed at, a cover comes up to the image itself through these, a step each REVEAL_MS: more colours, then finer
// cells (two to a cell as shown), then the image; about 0.3 s in all. On leaving, back down the same steps.
const REVEAL: { colours: number; finer: number }[] = [{ colours: 8, finer: 1 }, { colours: 16, finer: 2 }, { colours: 64, finer: 2 }];
const REVEAL_MS = 90;
const IMAGE = REVEAL.length + 1;                 // the step that's the image itself
/** The cover as a dither of itself (dither.ts) on a canvas over the image, made at the size it's shown: a cell to
 * each CSS pixel, or two for a big cover (96 px and up), so its pixels read; scaled up square, so it's crisp on a
 * Retina screen. Whole cells rarely fit the box exactly, so the canvas is a little bigger and centred on it, the
 * overflow split evenly and clipped, and placed on the screen's pixels as it's sized (from where the box is on the
 * screen, not only within it: the box can sit between pixels). The image takes exactly the canvas's place, so the dither and the image
 * are the same picture at the same size in the same place, and the one shows where the other was. Pointed at, or focused with the keyboard in the link or button around
 * it, it steps up to the image itself (REVEAL), and back down on leaving. The image stays in the page under the
 * canvas, ready for that. */
function DitheredCover({ url, develop, lazy, onError, className }: {
  url: string; develop: boolean; lazy: boolean; onError: () => void; className?: string;
}) {
  const box = useRef<HTMLSpanElement>(null);
  const img = useRef<HTMLImageElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const [cells, setCells] = useState<{ w: number; h: number; cell: number; x: number; y: number } | null>(null);
  const [stage, setStage] = useState<CoverStage>("loading");
  const [pixels, setPixels] = useState<CoverPixels | null>(null);
  // Pointed at, or the link or button it's in focused with the keyboard: on the way to the image (`reveal` 1 to
  // REVEAL's length), then the image (IMAGE). 0: its dither.
  const [wanted, setWanted] = useState(false);
  const [reveal, setReveal] = useState(0);
  useEffect(() => {
    const el = box.current!, around = el.closest<HTMLElement>("a, button");
    let pointed = false, focused = false;
    const update = () => setWanted(pointed || focused);
    const enter = () => { pointed = true; update(); };
    const leave = () => { pointed = false; update(); };
    const focus = () => { focused = !!around?.matches(":focus-visible"); update(); };
    const blur = () => { focused = false; update(); };
    el.addEventListener("pointerenter", enter);
    el.addEventListener("pointerleave", leave);
    around?.addEventListener("focus", focus);
    around?.addEventListener("blur", blur);
    if (around && document.activeElement === around) focus();
    return () => {
      el.removeEventListener("pointerenter", enter);
      el.removeEventListener("pointerleave", leave);
      around?.removeEventListener("focus", focus);
      around?.removeEventListener("blur", blur);
    };
  }, []);
  // A step at a time towards the image while it's wanted, and back towards the dither when it isn't: the first
  // step at once, the rest REVEAL_MS apart. At once with reduced motion; never for a cover still developing.
  useEffect(() => {
    const target = wanted ? IMAGE : 0;
    if (stage !== "done") { setReveal(0); return; }
    if (reveal === target) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setReveal(target); return; }
    const next = () => setReveal((r) => r + Math.sign(target - r));
    if (reveal === 0 || reveal === IMAGE) { next(); return; }
    const t = setTimeout(next, REVEAL_MS);
    return () => clearTimeout(t);
  }, [wanted, stage, reveal]);

  useLayoutEffect(() => {
    const el = box.current!;
    const place = () => {
      const style = getComputedStyle(el), r = el.getBoundingClientRect();
      // Inside its border, where it is on the screen.
      const left = r.left + parseFloat(style.borderLeftWidth), top = r.top + parseFloat(style.borderTopWidth);
      const width = r.width - parseFloat(style.borderLeftWidth) - parseFloat(style.borderRightWidth);
      const height = r.height - parseFloat(style.borderTopWidth) - parseFloat(style.borderBottomWidth);
      if (width <= 0 || height <= 0) return;
      const cell = Math.min(width, height) >= 96 ? 2 : 1;
      const w = Math.ceil(width / cell), h = Math.ceil(height / cell);
      // Centred, then onto the screen's pixel (from where the box is on the screen), so its cells stay crisp.
      const dpr = devicePixelRatio;
      const centre = (at: number, room: number) => Math.round((at + room / 2) * dpr) / dpr - at;
      const next = { w, h, cell, x: centre(left, width - w * cell), y: centre(top, height - h * cell) };
      setCells((c) => (c && (["w", "h", "cell", "x", "y"] as const).every((k) => c[k] === next[k]) ? c : next));
    };
    const ro = new ResizeObserver(place);
    ro.observe(el);
    // Moved to a screen with other pixels (a Retina screen and one that isn't), or zoomed: placed again.
    let screen: MediaQueryList | null = null;
    const watch = () => {
      screen?.removeEventListener("change", moved);
      screen = window.matchMedia(`(resolution: ${devicePixelRatio}dppx)`);
      screen.addEventListener("change", moved);
    };
    const moved = () => { watch(); place(); };
    watch();
    return () => { ro.disconnect(); screen?.removeEventListener("change", moved); };
  }, []);

  // Loaded, it's dithered from a bitmap of it: Safari can say an image has loaded before its pixels can be read, and
  // drawn then, it's black. A bitmap can be read once it's made. (Without one, the image itself.)
  const loaded = () => {
    const el = img.current;
    if (!el || stage !== "loading") return;
    const ready = (from: CoverPixels) => {
      setPixels(from);
      setStage((s) => s !== "loading" ? s
        : develop && !window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "placeholder" : "done");
    };
    ownTask(createImageBitmap(el)).then(ready, () => ready(el));        // (never drawn mid-key: see ownTask)
  };
  useLayoutEffect(() => {
    if (img.current?.complete && img.current.naturalWidth) loaded();       // already loaded, from the cache
  }, []);
  useEffect(() => () => { if (pixels instanceof ImageBitmap) pixels.close(); }, [pixels]);

  // Developing: the drawn record, a coarse dither, a finer one, then the cover's, in hard steps over 300 ms.
  useEffect(() => {
    const next = DEVELOP[stage];
    if (!next) return;
    const t = setTimeout(() => setStage(next), 100);
    return () => clearTimeout(t);
  }, [stage]);

  useLayoutEffect(() => {
    const coarse = COARSENESS[stage];
    const step = reveal >= 1 && reveal < IMAGE ? REVEAL[reveal - 1] : null;
    if (!coarse || reveal >= IMAGE || !cells || !pixels || !canvas.current) return;
    const w = step ? cells.w * step.finer : Math.ceil(cells.w / coarse), h = step ? cells.h * step.finer : Math.ceil(cells.h / coarse);
    try {
      const dither = ditherCover(pixels, url, w, h, step?.colours);
      canvas.current.width = w;
      canvas.current.height = h;
      canvas.current.getContext("2d")!.putImageData(dither, 0, 0);
    } catch {
      setStage("plain");        // its pixels couldn't be read: the image as it is
    }
  }, [stage, cells, url, reveal, pixels]);

  // The canvas's place, which the image takes too (see above).
  const placed = cells && { width: cells.w * cells.cell, height: cells.h * cells.cell, left: cells.x, top: cells.y };
  return (
    <span ref={box} data-dither={stage} data-reveal={reveal === IMAGE ? "image" : reveal || undefined}
      className={cx("cover relative block shrink-0 overflow-hidden bg-panel", className)}>
      <img ref={img} loading={lazy ? "lazy" : undefined} src={url} alt="" onLoad={loaded} onError={onError} style={placed ?? undefined}
        className={cx("block object-cover", placed ? "absolute max-w-none" : "size-full")} />
      {stage !== "plain" && placed && <canvas ref={canvas} aria-hidden className="cover-dither absolute" style={placed} />}
      {(stage === "placeholder" || (develop && stage === "loading")) && <Disc bare className="absolute inset-0 size-full" />}
    </span>
  );
}
