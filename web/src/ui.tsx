// Small building blocks shared by the screens.

import { useEffect, useId, useLayoutEffect, useRef, useState, type ButtonHTMLAttributes, type KeyboardEvent, type MouseEvent as ReactMouseEvent, type ReactNode } from "react";
import { createPortal, flushSync } from "react-dom";
import { YOUR_TURN, ownTask, type Job, type Status } from "./api";
import { ditherCover, type CoverPixels } from "./dither";
import { host } from "./host";
import { TickPacer } from "./ticks";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

/** What a button does, which decides how it looks: the same kind looks the same on every page.
 * - `primary`: solid ink. What the page is for next, and Stop. One to a page.
 * - `record`: solid orange. Record, and nothing else.
 * - `secondary`: an ink outline. Anything else that does something.
 * - `quiet`: [ in brackets ]. Going back, cancelling, small things inside a box, and anything undo puts back.
 * - `away`: quiet, with a trash can, and hazard tape under it when it's pointed at. It takes something away.
 * - `sure`: an outline with hazard tape down its side. The button that really does what `away` asked for. */
type Variant = "primary" | "record" | "secondary" | "quiet" | "away" | "sure";

/** Text in brackets, [ like this ]: under the pointer it keeps still, and its brackets go from faint to ink.
 * For buttons and links that aren't Buttons, with `Brackets` inside. */
const BRACKET_SHAPE = "group/b inline-flex items-center gap-2 whitespace-nowrap";
export const BRACKETED = cx(BRACKET_SHAPE, "text-ink");

/** The brackets around a bracketed button's text, faint until the pointer is over it. They and what's between them
 * are what answers a click, not the button's room around them (index.css, `[data-brackets]`). */
export function Brackets({ children }: { children: ReactNode }) {
  const bracket = "text-faint transition-colors group-hover/b:text-ink group-focus-visible/b:text-ink group-disabled/b:text-faint";
  return (
    <span data-brackets className="relative inline-flex items-center gap-2">
      <span aria-hidden className={bracket}>[</span>{children}<span aria-hidden className={bracket}>]</span>
    </span>
  );
}

/** A button, by what it does (`Variant`). Under the pointer it turns over, ink to panel and panel to ink; a bracketed
 * one keeps still. Pressed, it goes down a pixel. Off, its edge is dashed and its words are mute; busy, it keeps its
 * look and has a spinner. `small`: in a row or a box's title. */
export function Button({
  variant = "secondary",
  busy = false,
  small = false,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean; small?: boolean }) {
  const outline = "border border-ink bg-panel text-ink enabled:hover:bg-ink enabled:hover:text-paper";
  const looks: Record<Variant, string> = {
    primary: "border border-ink bg-ink text-paper enabled:hover:bg-panel enabled:hover:text-ink",
    record: "border border-accent bg-accent font-bold text-on-accent enabled:hover:border-ink enabled:hover:bg-ink enabled:hover:text-paper",
    secondary: outline,
    quiet: BRACKETED,
    away: BRACKETED,
    sure: outline,
  };
  const bracketed = variant === "quiet" || variant === "away";
  const off = !!rest.disabled && !busy;
  const size = variant === "record" ? "h-record px-5 text-lg" : small ? "h-small text-xs" : "h-control text-sm";
  return (
    <button
      data-variant={variant}
      data-away={variant === "away" ? "" : undefined}
      className={cx(
        "inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap transition-colors select-none enabled:active:translate-y-px",
        size,
        bracketed ? "px-1.5" : variant === "sure" ? "pr-3" : variant === "record" ? undefined : small ? "px-2" : "px-3",
        off ? (bracketed ? cx(BRACKET_SHAPE, "text-mute") : "border border-dashed border-faint bg-panel text-mute") : looks[variant],
        className,
      )}
      disabled={busy || rest.disabled}
      {...rest}
    >
      {variant === "sure" && <span aria-hidden className={cx("tape mr-1 w-3.5 self-stretch border-r border-ink", off && "invisible")} />}
      {bracketed
        ? <Brackets>{busy ? <Spinner /> : variant === "away" && <Icon name="trash" className="size-3.5" />}{children}</Brackets>
        : <>{busy && <Spinner />}{children}</>}
    </button>
  );
}

/** Braille dots turning, as in a terminal. */
export function Spinner({ className }: { className?: string }) {
  return <span aria-hidden className={cx("spin inline-block w-[1ch] shrink-0 text-center leading-none", className)} />;
}

/** While the audio interfaces are being asked for: the spinner, and what it's waiting on. */
export function LoadingInterfaces({ className }: { className?: string }) {
  return <span role="status" className={cx("flex items-center gap-2 text-sm text-mute", className)}><Spinner /> Loading interfaces</span>;
}

const paths = {
  check: "M3.5 8.5l3 3 6-7",
  cross: "M4 4l8 8M12 4l-8 8",
  back: "M10 3L5 8l5 5",
  play: "M5 3.5v9l7.5-4.5z",
  pause: "M4.75 3.5h1.5v9h-1.5zM9.75 3.5h1.5v9h-1.5z",     // two filled bars, as heavy as play
  folder: "M2 3h4.5l1.5 1.5h6V13H2z",
  more: "M3.5 8h.01M8 8h.01M12.5 8h.01",
  upload: "M8 11V3M4.5 6.5L8 3l3.5 3.5M3 13h10",
  alert: "M8 6v3.5M8 11.5v.01M8 2L1.5 13.5h13z",
  external: "M9 3h4v4M13 3L7.5 8.5M11 9.5V13H3V5h3.5",
  search: "M7 2.5a4.5 4.5 0 1 1 0 9a4.5 4.5 0 0 1 0-9zM10.5 10.5l3 3",
  dot: "M8 8h.01",
  close: "M4.5 4.5l7 7M11.5 4.5l-7 7",
  reset: "M2 8a6 6 0 1 0 6-6 6.5 6.5 0 0 0-4.5 1.8L2 5.3M2 2v3.3h3.3",
  note: "M6 11.5V3.5l7-1.5v8M6 11.5a2 2 0 1 1-4 0 2 2 0 0 1 4 0zM13 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0z",
  text: "M3 4h10M3 8h10M3 12h6",
  image: "M2.5 3.5h11v9h-11zM2.5 10.5l3-3 3 3 2-2 3 3M10.5 6.5v.01",
  sidebar: "M2.5 3.5h11v9h-11zM6.5 3.5v9",
  plus: "M8 3v10M3 8h10",
  chevron: "M4 6.5l4 4 4-4",
  trash: "M2.5 4.5h11M6 4.5v-2h4v2M4 4.5v9h8v-9M6.75 7v4M9.25 7v4",
  flip: "M2.5 5.5h11M10.5 2.5l3 3M13.5 10.5h-11M5.5 13.5l-3-3",
  headphones: "M2.5 10.5V8a5.5 5.5 0 0 1 11 0v2.5M2.5 9.5h2.5v4h-2.5zM11 9.5h2.5v4H11z",
} as const;

export function Icon({ name, className = "size-4" }: { name: keyof typeof paths; className?: string }) {
  const filled = name === "play" || name === "pause";
  return (
    <svg className={className} viewBox="0 0 16 16" aria-hidden data-icon={name}
      fill={filled ? "currentColor" : "none"} stroke="currentColor"
      strokeWidth={name === "dot" ? 4 : name === "more" ? 2 : 1.25} strokeLinecap="square" strokeLinejoin="miter">
      <path d={paths[name]} />
    </svg>
  );
}

/** Leadertape's mark: half a record, in pixels, turning into level bars; the one orange for its label.
 *  On a 16-unit grid, so its size is a multiple of 16px (not `size-4`, which is 15px here): between pixels, Safari fills
 *  every one a square touches. index.html's favicon is the same drawing. */
export function Mark({ className }: { className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} aria-hidden shapeRendering="crispEdges">
      <path className="fill-ink" d="M6 1h2v1H6zM4 2h2v1H4zM3 3h1v1H3zM2 4h1v2H2zM1 6h1v4H1zM2 10h1v2H2zM3 12h1v1H3zM4 13h2v1H4zM6 14h2v1H6zM9 1h1v14H9zM11 2h1v12h-1zM13 4h1v8h-1z" />
      <rect x="6" y="6" width="2" height="4" className="fill-accent" />
    </svg>
  );
}

// Drawn in pixels on the mark's 16-unit grid, so at 16px each square is one pixel, as the mark is.
const pixels = {
  // The mark made whole: the record without its level bars, its label the one orange (`accent` below).
  record: "M6 1h4v1H6zM4 2h2v1H4zM10 2h2v1h-2zM3 3h1v1H3zM12 3h1v1h-1zM2 4h1v2H2zM13 4h1v2h-1zM1 6h1v4H1zM14 6h1v4h-1zM2 10h1v2H2zM13 10h1v2h-1zM3 12h1v1H3zM12 12h1v1h-1zM4 13h2v1H4zM10 13h2v1h-2zM6 14h4v1H6z",
  eye: "M5 4h6v1H5zM3 5h2v1H3zM11 5h2v1h-2zM2 6h1v1H2zM13 6h1v1h-1zM1 7h1v2H1zM14 7h1v2h-1zM2 9h1v1H2zM13 9h1v1h-1zM3 10h2v1H3zM11 10h2v1h-2zM5 11h6v1H5zM6 6h4v4H6z",
  gear: "M6 4h4v1H6zM5 5h6v1H5zM4 6h2v4H4zM10 6h2v4h-2zM5 10h6v1H5zM6 11h4v1H6zM7 2h2v2H7zM7 12h2v2H7zM2 7h2v2H2zM12 7h2v2h-2zM3 3h2v2H3zM11 3h2v2h-2zM3 11h2v2H3zM11 11h2v2h-2z",
} as const;

/** An icon in pixels, in the ink around it (so it turns over with a selected row): the sidebar's, collapsed. Sized
 * as the mark is. */
export function PixelIcon({ name, className = "size-[16px]" }: { name: keyof typeof pixels; className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} aria-hidden shapeRendering="crispEdges">
      <path className="fill-current" d={pixels[name]} />
      {name === "record" && <rect x="6" y="6" width="4" height="4" className="fill-accent" />}
    </svg>
  );
}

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

/** How a label looks, which says what it means before its words or its colour do: solid ink, your turn; a dot on
 * orange at its left, recording; an orange edge and a spinner, working by itself; an ink edge, done; a dashed one,
 * waiting, or stopped; hazard tape at its left, failed. (`Chip` draws them.) */
type Look = "turn" | "live" | "working" | "done" | "waiting" | "failed";
const LOOKS: Record<Look, string> = {
  turn: "border-ink bg-ink text-paper",
  live: "border-ink bg-panel text-ink",
  working: "border-accent bg-panel text-ink",
  done: "border-ink bg-panel text-ink",
  waiting: "border-dashed border-faint bg-panel text-mute",
  failed: "border-ink bg-panel text-ink",
};
// A new rip (no recording yet) has no chip: it's New rip with its release info filled in.
const statusLook: Record<Exclude<Status, "new">, [string, Look]> = {
  recording: ["Recording", "live"],
  recorded: ["Recorded", "turn"],
  queued: ["Waiting", "waiting"],
  analysing: ["ID'ing tracks", "working"],
  review: ["Ready to review", "turn"],
  rendering: ["Making files", "working"],
  done: ["Done", "done"],
  failed: ["Failed", "failed"],
  cancelled: ["Stopped", "waiting"],
  interrupted: ["Interrupted", "waiting"],
};

/** Whether a rip waits on you (its chip is a "your turn" one): it needs release info or a look, or it's ready to
 * review. The sidebar's "To review" count is these (the server's YOUR_TURN). */
export function yourTurn(job: Pick<Job, "status">): boolean {
  return YOUR_TURN.includes(job.status);
}

/** A rip's status, as the list and its page show it: what it's doing, or what it's waiting for. `saving`: it's
 * recording, and the recorder is stopping or saving (the server's status is still `recording`). */
export function StatusChip({ job, saving = false }: { job: Pick<Job, "status" | "tracklist" | "take_problem">; saving?: boolean }) {
  if (job.status === "new") return null;
  const [shown, look] = saving && job.status === "recording" ? ["Saving", "working" as const] : statusLook[job.status];
  const label = job.status !== "recorded" ? shown
    : job.take_problem ? "Check the recording" : !job.tracklist ? "Needs release info" : shown;
  return <Chip look={look} spinner>{label}</Chip>;
}

const DECODE_STEPS = 5;
const DECODE_STEP_MS = 80;

/** A chip's words, which, when they change, resolve out of braille noise (the spinner's dots) left to right in a
 * few hard steps, about 400 ms in all. Only a change does it: not the first time the words are shown, nor the
 * same words again. The real words stay in the page throughout, see-through while the noise is drawn over them,
 * so what's read out and what's matched on is always the words themselves; the noise is drawn by CSS (index.css's
 * .decode) and hidden from screen readers. Those who'd rather nothing moved just see the new words. */
function Decode({ text }: { text: string }) {
  const shown = useRef(text);
  const [step, setStep] = useState<number | null>(null);
  useLayoutEffect(() => {
    if (shown.current === text) return;
    shown.current = text;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    // Before the browser paints the new words, so their first frame is already noise.
    setStep(0);
    let n = 0;
    const timer = window.setInterval(() => {
      n += 1;
      if (n >= DECODE_STEPS) window.clearInterval(timer);
      setStep(n < DECODE_STEPS ? n : null);
    }, DECODE_STEP_MS);
    return () => {
      window.clearInterval(timer);
      setStep(null);
    };
  }, [text]);
  if (step === null) return <span>{text}</span>;
  // Fresh noise at each step, so it churns. Spaces stay spaces.
  const chars = [...text];
  const locked = Math.round((chars.length * step) / DECODE_STEPS);
  return (
    <span className="relative">
      <span className="text-transparent">{text}</span>
      <span aria-hidden className="decode">
        {chars.map((c, i) => (
          <span key={i} data-c={i < locked || c === " " ? c : String.fromCharCode(0x2801 + Math.floor(Math.random() * 255))} />
        ))}
      </span>
    </span>
  );
}

/** A word or two in a box whose shape says what they mean (`Look`): a rip's status, and for a part of something, a
 * track "Made", "Cleaning", "Waiting", or the recording's REC. `spinner`: working, it has one. */
export function Chip({ look, spinner = false, children }: { look: Look; spinner?: boolean; children: ReactNode }) {
  return (
    <span data-look={look} className={cx("caps inline-flex h-small shrink-0 items-stretch border", LOOKS[look])}>
      {look === "live" && (
        <span aria-hidden className="grid w-5 shrink-0 place-items-center border-r border-ink bg-accent">
          <span className="size-2 rounded-full bg-on-accent" />
        </span>
      )}
      {look === "failed" && <span aria-hidden className="tape w-3 shrink-0 border-r border-ink" />}
      <span className="inline-flex items-center gap-1.5 px-2">
        {spinner && look === "working" && <Spinner className="text-accent-ink" />}
        {typeof children === "string" ? <Decode text={children} /> : children}
      </span>
    </span>
  );
}

/** How far something has got, 0–1: upright ticks filling a hairline box, orange while it goes, grey once it has
 * stopped. A tick (4 px, then a gap of 2) shows whole or not at all: as many whole ticks as fit in the box make a
 * row (n of them take 6n − 2 px), centred, the spare split between the ends (in CSS, worked out again as the box
 * changes width). Lit, the fraction of them rounded down, but one as soon as it has started, and all only at 1, so
 * it never looks done early; and never more than one tick lit at once: when how far it has got jumps, the bar
 * catches up a tick at a time (`TickPacer` in ticks.ts, which counts the ticks the row holds as it changes). The
 * Dock icon's bar steps the same way (`DockBar` in mac/Sources/Leadertape/Dock.swift). `aria-valuenow` is the true
 * percentage. */
export function ProgressBar({ fraction, label, stopped = false, className }: {
  fraction: number; label: string; stopped?: boolean; className?: string;
}) {
  const f = Math.min(1, Math.max(0, fraction));
  const percent = Math.round(f * 100);
  const row = useRef<HTMLDivElement>(null);
  const [fits, setFits] = useState(0);
  const [pacer] = useState(() => new TickPacer());
  const [lit, setLit] = useState(0);
  // The ticks the row holds (its width is 6n − 2 px), now and as it changes width.
  useLayoutEffect(() => {
    const el = row.current;
    if (!el) return;
    const measure = () => setFits(Math.max(0, Math.round((el.getBoundingClientRect().width + 2) / 6)));
    measure();
    const watch = new ResizeObserver(measure);
    watch.observe(el);
    return () => watch.disconnect();
  }, []);
  // Lit at once as far as the pacer says, then a tick at a time as it's due, each in a frame of its own.
  useLayoutEffect(() => {
    let timer: number | undefined, frame: number | undefined;
    const next = () => {
      const due = pacer.due;
      if (due === null) return;
      timer = window.setTimeout(() => {
        frame = requestAnimationFrame(() => {
          pacer.step(performance.now());
          // The next step first, then the drawing: a report waiting to be drawn is drawn with this tick, and that
          // starts the steps afresh (this effect again), ending the one set here. Set after, it would go on beside
          // them, two ticks a frame.
          next();
          flushSync(() => setLit(pacer.lit));
        });
      }, Math.max(0, due - performance.now()));
    };
    pacer.fit(fits);
    pacer.report(f, performance.now());
    setLit(pacer.lit);
    next();
    return () => {
      window.clearTimeout(timer);
      if (frame !== undefined) cancelAnimationFrame(frame);
    };
  }, [pacer, fits, f]);
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}
      className={cx("h-4 border border-ink bg-panel p-px", className)}>
      <div ref={row} className="h-full" style={{ width: "calc(round(down, 100% + 2px, 6px) - 2px)",
        marginLeft: "round(down, (100% + 2px - round(down, 100% + 2px, 6px)) / 2, 1px)" }}>
        <div className="h-full" style={{ width: lit > 0 ? `${6 * lit - 2}px` : "0px",
          backgroundImage: `repeating-linear-gradient(to right, var(${stopped ? "--mute" : "--accent"}) 0 4px, transparent 4px 6px)` }} />
      </div>
    </div>
  );
}

/** How far one part of something has got, 0–1, as a thin orange line: the track being made. */
export function LineBar({ fraction, label, className }: { fraction: number | null; label: string; className?: string }) {
  const percent = Math.round((fraction ?? 0) * 100);
  return (
    <span role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}
      className={cx("block h-1 bg-ink/10", className)}>
      <span className="block h-full bg-accent transition-[width] duration-300 ease-linear" style={{ width: `${percent}%` }} />
    </span>
  );
}

/** Something said about the page in a quiet box: what happened to a make, what the report has to check. */
export function Note({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("border border-faint bg-panel px-4 py-3 text-sm", className)}>{children}</div>;
}

/** A small × that removes something (a file, a rip). */
export function RemoveButton({ label, title, onClick, small = false }: {
  label: string; title: string; onClick: () => void; small?: boolean;
}) {
  return (
    <button type="button" onClick={onClick} aria-label={label} {...help(title)}
      className={cx("grid shrink-0 place-items-center text-mute transition-colors hover:text-ink", small ? "size-4" : "size-7")}>
      <Icon name="close" className={small ? "size-3" : "size-3.5"} />
    </button>
  );
}

/** A setting's name and its control, as a row of a two-column grid (the page around it sizes the columns);
 * stacked on a phone. */
export function Row({ label, tip, children, className }: { label: string; tip?: string; children: ReactNode; className?: string }) {
  return (
    <div className="grid gap-1.5 sm:contents">
      <div className="caps text-mute"><Tip tip={tip}>{label}</Tip></div>
      <div className={cx("min-w-0", className)}>{children}</div>
    </div>
  );
}

/** A small label in its own cell at the start of a boxed control, such as POS before the playhead's time. */
export function Tag({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span aria-hidden className={cx("grid shrink-0 place-items-center border-r border-ink px-1.5 caps text-mute", className)}>
      {children}
    </span>
  );
}

/** Options side by side in an ink box, the chosen one inverted; with `tag`, a label cell before them. */
export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
  small = false,
  tag,
  fill = false,
}: {
  value: T | null;                 // null: none of them
  options: { value: T; label: string; hint?: string; disabled?: string }[];   // hint: what it is; disabled: why not. On hover
  onChange: (v: T) => void;
  label: string;
  small?: boolean;
  tag?: string;
  fill?: boolean;                  // as wide as there's room for, each option as wide as the next
}) {
  return (
    <div role="radiogroup" aria-label={label} className={cx("items-stretch border border-ink bg-panel", fill ? "flex w-full" : "inline-flex")}>
      {tag && <Tag>{tag}</Tag>}
      {options.map((o, i) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value}
          disabled={!!o.disabled} {...help(o.disabled ?? o.hint)}
          onClick={() => onChange(o.value)}
          className={cx(
            "whitespace-nowrap transition-colors", small ? "h-small text-xs" : "h-[30px] text-sm",   // as tall as a Button, border and all
            fill ? "flex-1 basis-0" : small ? "px-2" : "px-3",
            i > 0 && "border-l border-ink",
            value === o.value ? "bg-ink text-paper"
              : o.disabled ? "cursor-not-allowed text-mute"
              : "text-ink-2 hover:bg-hover hover:text-ink",
          )}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

/** A row of tabs that are links (Settings' panes), in an ink box as Segmented's options are, the one shown
 * inverted. */
export function Tabs({ label, tabs, current }: {
  label: string; tabs: { id: string; label: string; href: string }[]; current: string;
}) {
  return (
    <nav aria-label={label} className="inline-flex items-stretch border border-ink bg-panel">
      {tabs.map((t, i) => (
        <a key={t.id} href={t.href} aria-current={t.id === current ? "page" : undefined}
          className={cx("grid h-[30px] place-items-center px-3.5 text-sm whitespace-nowrap transition-colors",
            i > 0 && "border-l border-ink",
            t.id === current ? "bg-ink text-paper" : "text-ink-2 hover:bg-hover hover:text-ink")}>
          {t.label}
        </a>
      ))}
    </nav>
  );
}

/** A number typed, kept as the field is left if it's one it can be; its unit after it. */
export function NumberField({ label, value, step, min, max, onCommit }: {
  label: string; value: number; step: number; min: number; max: number; onCommit: (v: number) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-xs">
      <input type="number" defaultValue={value} key={value} step={step} min={min} max={max}
        onBlur={(e) => {
          const v = Number(e.target.value);
          if (Number.isFinite(v) && v !== value && v >= min && v <= max) onCommit(v);
        }}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        className="tabular h-control w-[58px] border border-ink bg-panel px-2 text-sm focus:bg-paper focus:outline-none" />
      <span className="text-mute">{label}</span>
    </label>
  );
}

/** On or off: a square that slides along a hairline box, the box filled in ink when on. One that stands for several others
 * has a third way to be, "some": its square halfway, in ink. Pressed there, it's on. */
export function Switch({ checked, onChange, label, disabled }: {
  checked: boolean | "some"; onChange: (v: boolean) => void; label: string; disabled?: boolean;
}) {
  const on = checked === true, some = checked === "some";
  return (
    <button type="button" role="switch" aria-checked={some ? "mixed" : on} aria-label={label} onClick={() => onChange(!on)}
      disabled={disabled}
      className={cx("relative h-[18px] w-[36px] shrink-0 border transition-colors disabled:cursor-not-allowed",
        disabled ? "border-dashed border-faint bg-panel" : on ? "border-ink bg-ink" : "border-ink bg-panel hover:bg-hover")}>
      <span className={cx("absolute top-[2px] left-[2px] size-[12px] transition-transform", on ? "translate-x-[18px]" : some && "translate-x-[9px]",
        disabled ? "border border-faint bg-panel" : on ? "bg-paper" : some ? "bg-ink" : "border border-ink bg-panel")} />
    </button>
  );
}

/** Which rows of a list to include, such as which tracks to make: a square, ticked on ink when it's in. `onInk`: on a
 * row that's turned over. */
export function Checkbox({ checked, onChange, label, onInk = false, ...rest }: {
  checked: boolean; onChange: (v: boolean) => void; label: string; onInk?: boolean;
} & Record<`data-${string}`, string> & { "aria-description"?: string }) {
  return (
    <button type="button" role="checkbox" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)} {...rest}
      className={cx("grid size-[15px] shrink-0 place-items-center border transition-colors",
        onInk ? "border-paper text-paper" : cx("border-ink", checked ? "bg-ink text-paper" : "bg-panel hover:bg-hover"))}>
      {checked && <Icon name="check" className="size-3" />}
    </button>
  );
}

/** What an element is for, or why it can't be used now, in a help balloon, as System 7's were: a box with a hard
 * shadow and a stepped tail pointing at it. Spread it on the element in place of `title`, which would show the
 * browser's own tooltip: `<button {...help("Open the folder")}>`. Nothing for no text, so `help(why)` can be given
 * a reason that's only sometimes there. The text is the element's description for screen readers too.
 *
 * It comes up when the pointer has rested on the element for a moment: `quick` (a label that's there to explain
 * itself) after 300 ms, anything else (a button, a name cut short) after 900 ms, so moving to a button to press it
 * doesn't bring one up on the way. Just after one has gone, the next comes up at once, so a row of them can be
 * read along. From the keyboard, it comes up with the focus. A disabled control can't give a reason itself in
 * every browser: put `help` on a wrapper round it. `Balloons`, once on the page, shows them. */
export function help(text: string | null | undefined, quick = false): Record<string, string> {
  if (!text) return {};
  return { "data-tip": text, "aria-description": text, ...(quick && { "data-tip-quick": "" }) };
}

/** A label with a dotted underline whose explanation comes up in a help balloon, sooner than a button's. It takes
 * the focus, so the explanation is there from the keyboard too, at the cost of a tab stop each. */
export function Tip({ tip, children, className }: { tip?: string; children: ReactNode; className?: string }) {
  if (!tip) return <span className={className}>{children}</span>;
  return (
    <span tabIndex={0} {...help(tip, true)}
      className={cx("cursor-help underline decoration-line-strong decoration-dotted underline-offset-4", className)}>
      {children}
    </span>
  );
}

const QUICK_MS = 300, SLOW_MS = 900, WARM_MS = 500;

/** Shows the help balloons (see `help`), one at a time, for the whole page: by the pointer resting on an element
 * with one, or by the keyboard's focus coming to it. It goes on leaving, pressing, Escape, the element scrolling or
 * the window changing size. Escape puts one the keyboard brought up away on its own, so a modal it's in stays. */
export function Balloons() {
  const [shown, setShown] = useState<{ el: HTMLElement; text: string; n: number; at: Point | null } | null>(null);
  useEffect(() => {
    let current: HTMLElement | null = null, pending: HTMLElement | null = null, pressed: HTMLElement | null = null;
    let pressedAt: Point | null = null, pointer: Point | null = null, downAt = -Infinity;
    let byKeyboard = false, timer = 0, closedAt = -Infinity, opened = 0;
    const tipped = (t: EventTarget | null) => (t instanceof Element ? t.closest<HTMLElement>("[data-tip]") : null);
    const open = (el: HTMLElement) => {
      pending = null;
      current = el;
      // A balloon of its own, not the last one moved; pointing where the pointer is, if it brought it up.
      setShown({ el, text: el.dataset.tip!, n: ++opened, at: byKeyboard ? null : pointer });
    };
    const close = () => {
      clearTimeout(timer);
      pending = null;
      if (!current) return;
      current = null;
      closedAt = performance.now();
      setShown(null);
    };
    const later = (el: HTMLElement, wait: number, keyboard: boolean) => {
      clearTimeout(timer);
      pending = el;
      byKeyboard = keyboard;
      if (wait <= 0) open(el);
      else timer = window.setTimeout(() => open(el), wait);
    };
    const quick = (el: HTMLElement) => "tipQuick" in el.dataset;
    const over = (e: PointerEvent) => {
      pointer = { x: e.clientX, y: e.clientY };
      const el = tipped(e.target);
      if (e.pointerType === "touch" || !el || el === current || el === pending || el === pressed || pressedAt) return;
      if (current) close();
      later(el, performance.now() - closedAt < WARM_MS ? 0 : quick(el) ? QUICK_MS : SLOW_MS, false);
    };
    const out = (e: PointerEvent) => {
      const el = tipped(e.target);
      if (!el || (e.relatedTarget instanceof Node && el.contains(e.relatedTarget))) return;
      if (el === pressed) pressed = null;
      if (el === pending && !byKeyboard) { clearTimeout(timer); pending = null; }
      if (el === current && !byKeyboard) close();
    };
    // A press puts it away, and none comes up (nor by the click's focus) until the pointer moves on: what was
    // pressed may be drawn afresh under it.
    const down = (e: PointerEvent) => {
      pressedAt = { x: e.clientX, y: e.clientY };
      downAt = performance.now();
      const el = tipped(e.target);
      if (!el) return;
      pressed = el;
      if (el === current || el === pending) close();
    };
    const move = (e: PointerEvent) => {
      pointer = { x: e.clientX, y: e.clientY };
      if (!pressedAt || Math.hypot(e.clientX - pressedAt.x, e.clientY - pressedAt.y) <= 3) return;
      pressedAt = null;
      over(e);                                                // what it's on now, as if just come to
    };
    // The keyboard's focus: not a click's, nor one a click brings about (a modal focusing its first button).
    const focusIn = (e: FocusEvent) => {
      const el = tipped(e.target);
      if (!el || el === pressed || performance.now() - downAt < 300) return;
      if (el === current) { byKeyboard = true; return; }
      if (current) close();
      later(el, quick(el) ? 0 : SLOW_MS, true);
    };
    const focusOut = (e: FocusEvent) => {
      const el = tipped(e.target);
      if (el && el === pressed) pressed = null;
      if (el && byKeyboard && (el === current || el === pending)) close();
    };
    const key = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape" || !(current || pending)) return;
      if (current && byKeyboard) { e.preventDefault(); e.stopPropagation(); }
      close();
    };
    // Only a scroll that moves it: a name scrolling inside something else's box leaves it be.
    const scroll = (e: Event) => {
      const el = current ?? pending;
      if (el && (e.target === document || (e.target instanceof Node && e.target.contains(el)))) close();
    };
    // Gone from the page (a re-render, another page), or its text changed or taken away while it showed.
    const watch = window.setInterval(() => {
      if (!current) return;
      if (!current.isConnected || !current.dataset.tip) close();
      else setShown((s) => (s && s.el === current && s.text !== current.dataset.tip ? { ...s, text: current.dataset.tip! } : s));
    }, 250);
    const on = [
      ["pointerover", over], ["pointerout", out], ["pointerdown", down], ["pointermove", move], ["focusin", focusIn],
      ["focusout", focusOut],
      ["keydown", key], ["scroll", scroll],
    ] as const;
    for (const [type, f] of on) document.addEventListener(type, f as EventListener, { capture: true, passive: type !== "keydown" });
    window.addEventListener("resize", close);
    return () => {
      clearTimeout(timer);
      clearInterval(watch);
      for (const [type, f] of on) document.removeEventListener(type, f as EventListener, { capture: true });
      window.removeEventListener("resize", close);
    };
  }, []);
  // In the modal it's for, if it's in one: outside it, the page is inert.
  return shown && createPortal(<Balloon key={shown.n} anchor={shown.el} at={shown.at}>{shown.text}</Balloon>, shown.el.closest("dialog") ?? document.body);
}

type Point = { x: number; y: number };

/** A help balloon: shown below what it's for (above it, where there's no room below), with its tail's point just
 * under the start of it, or, on something wide or wrapped over lines, under where the pointer is (`at`), on the
 * line it's on. Shifted along to stay in the window, the tail still pointing there. It's a popover, in the top
 * layer, so no box's overflow clips it and it shows over a modal. Placed once it's showing, as its size is only
 * known then. */
function Balloon({ anchor, at: pointer, children }: { anchor: HTMLElement; at: Point | null; children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  const tail = useRef<SVGSVGElement>(null);
  useLayoutEffect(() => {
    const el = ref.current!;
    if (!el.showPopover) return;
    if (!el.matches(":popover-open")) el.showPopover();
    const lines = [...anchor.getClientRects()];
    const at = (pointer && lines.find((r) => pointer.y >= r.top - 1 && pointer.y <= r.bottom + 1)) || anchor.getBoundingClientRect();
    const box = el.getBoundingClientRect(), width = Math.ceil(box.width), height = box.height;   // whole px: `margin` holds
    const margin = 6, gap = 2, inset = 14;                    // the tail's point is `inset` in from the balloon's left
    const point = pointer && (at.width > 48 || lines.length > 1)
      ? Math.max(at.left + 4, Math.min(pointer.x, at.right - 4)) : at.left + Math.min(at.width / 2, 10);
    const left = Math.max(margin, Math.min(point - inset, window.innerWidth - margin - width));
    const below = at.bottom + gap + height <= window.innerHeight - margin || at.top - gap - height < margin;
    el.dataset.side = below ? "below" : "above";
    el.style.left = `${Math.round(left)}px`;
    el.style.top = `${Math.round(below ? at.bottom + gap : at.top - gap - height)}px`;
    tail.current!.style.marginLeft = `${Math.round(Math.max(2, Math.min(point - left, width - 18)))}px`;
  });
  return (
    <div ref={ref} role="tooltip" popover="manual"
      className="group pointer-events-none fixed inset-auto m-0 hidden flex-col overflow-visible border-0 bg-transparent p-0 text-left text-xs font-normal tracking-normal whitespace-pre-line text-ink normal-case data-[side=above]:flex-col-reverse [&:popover-open]:flex">
      {/* The tail, in whole steps: a staircase from the box up to a point, upside down above the label. */}
      <svg ref={tail} aria-hidden width="22" height="14" viewBox="0 0 11 7" shapeRendering="crispEdges"
        className="relative -mb-px block shrink-0 fill-ink group-data-[side=above]:mt-[-1px] group-data-[side=above]:mb-0 group-data-[side=above]:-scale-y-100">
        <path d="M0 0h1v1h1v1h1v1h1v1h1v1h1v1H4V6H3V4H2V3H1V1H0z" />
      </svg>
      <div className="w-max max-w-[46ch] border border-ink bg-panel px-2.5 py-2 leading-snug [overflow-wrap:anywhere] shadow-[2px_2px_0_var(--ink)]">{children}</div>
    </div>
  );
}

/** A command in a `Menu`. */
export type MenuItem = { label: string; run: () => void };

/** A menu of commands, as a Mac's: opened by a "More" button (⋯) or by a right-click, over everything else.
 * `useMenu(label, items)` gives the button's props (`button`, for a `<button>` that says what it's for with an
 * aria-label), `onContextMenu` for what a right-click opens it on, whether it's `open`, and the `element` to put
 * on the page. The first item takes the focus; the arrow keys, Home and End move along them, Enter (or a click)
 * runs one, and Escape, Tab, a click outside, scrolling or resizing the window close it. Space closes it too, and
 * is the page's (on Review, play and pause), never a click on an item. Closed by the keyboard or
 * by running an item, the focus goes back to what opened it. */
export function useMenu(label: string, items: MenuItem[]) {
  const [at, setAt] = useState<{ x: number; y: number; under: DOMRect | null; from: HTMLElement | null } | null>(null);
  const close = (refocus: boolean) => {
    if (refocus && at?.from?.isConnected) at.from.focus();
    setAt(null);
  };
  const button = {
    type: "button" as const, "aria-haspopup": "menu" as const, "aria-expanded": at !== null,
    onClick: (e: ReactMouseEvent<HTMLElement>) => {
      if (at) return close(false);
      const r = e.currentTarget.getBoundingClientRect();
      setAt({ x: r.right, y: r.bottom, under: r, from: e.currentTarget });
    },
  };
  const onContextMenu = (e: ReactMouseEvent<HTMLElement>) => {
    e.preventDefault();
    setAt({ x: e.clientX, y: e.clientY, under: null, from: document.activeElement as HTMLElement | null });
  };
  const element = at && createPortal(
    <MenuList label={label} items={items} at={at} onClose={close} />,
    at.from?.closest("dialog") ?? document.body);
  return { open: at !== null, button, onContextMenu, element };
}

function MenuList({ label, items, at, onClose }: {
  label: string; items: MenuItem[]; at: { x: number; y: number; under: DOMRect | null; from: HTMLElement | null };
  onClose: (refocus: boolean) => void;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const shut = useRef(onClose);
  shut.current = onClose;
  // In the top layer, so no box's overflow clips it; under its button, its right edge on the button's (or at
  // the pointer), moved to stay in the window, above the button if there's no room below.
  useLayoutEffect(() => {
    const el = ref.current!;
    if (el.showPopover && !el.matches(":popover-open")) el.showPopover();
    const { width, height } = el.getBoundingClientRect();
    const margin = 6;
    let left = at.under ? at.x - width : at.x, top = at.y + (at.under ? 2 : 0);
    if (top + height > window.innerHeight - margin) top = at.under ? at.under.top - 2 - height : at.y - height;
    left = Math.max(margin, Math.min(left, window.innerWidth - margin - width));
    el.style.left = `${Math.round(left)}px`;
    el.style.top = `${Math.round(Math.max(margin, top))}px`;
    el.querySelector<HTMLElement>('[role="menuitem"]')?.focus();
  }, [at]);
  useEffect(() => {
    const outside = (e: Event) => {
      const t = e.target as Node;
      if (ref.current?.contains(t)) return;
      if (at.under && at.from?.contains(t)) return;      // its button opens and closes it itself (a right-click's
                                                         // `from` is only where the focus was: maybe the whole page)
      shut.current(false);
    };
    const gone = () => shut.current(false);
    document.addEventListener("pointerdown", outside, true);
    document.addEventListener("scroll", gone, true);
    window.addEventListener("resize", gone);
    window.addEventListener("blur", gone);
    return () => {
      document.removeEventListener("pointerdown", outside, true);
      document.removeEventListener("scroll", gone, true);
      window.removeEventListener("resize", gone);
      window.removeEventListener("blur", gone);
    };
  }, [at]);
  const onKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const all = [...ref.current!.querySelectorAll<HTMLElement>('[role="menuitem"]')];
    const i = all.indexOf(document.activeElement as HTMLElement);
    const to = e.key === "ArrowDown" ? (i + 1) % all.length : e.key === "ArrowUp" ? (i - 1 + all.length) % all.length
      : e.key === "Home" ? 0 : e.key === "End" ? all.length - 1 : null;
    if (e.key === " ") {          // not a click on the item: Space is the page's (play and pause), so it closes the
      e.preventDefault();         // menu and goes on to the page
      onClose(true);
      return;
    }
    e.stopPropagation();          // the page's own shortcuts leave the menu's keys alone
    if (to !== null) {
      e.preventDefault();
      all[to]?.focus();
    } else if (e.key === "Escape") {
      e.preventDefault();
      onClose(true);
    } else if (e.key === "Tab") {
      e.preventDefault();
      onClose(true);
    }
  };
  return (
    <div ref={ref} role="menu" aria-label={label} popover="manual" onKeyDown={onKeyDown}
      className="fixed inset-auto m-0 min-w-44 border border-ink bg-panel p-0 py-1 text-sm text-ink shadow-[2px_2px_0_var(--ink)]">
      {items.map((item) => (
        <button key={item.label} type="button" role="menuitem" tabIndex={-1}
          className="block w-full px-3 py-1.5 text-left whitespace-nowrap outline-none hover:bg-ink hover:text-paper focus:bg-ink focus:text-paper"
          onClick={() => { onClose(true); item.run(); }}>
          {item.label}
        </button>
      ))}
    </div>
  );
}

/** Hairlines stacked, either side of a title. */
export function Stripes({ className }: { className?: string }) {
  return (
    <span aria-hidden className={cx("h-[13px] min-w-3 flex-1", className)}
      style={{ backgroundImage: "repeating-linear-gradient(to bottom, var(--ink) 0 1px, transparent 1px 3px)" }} />
  );
}

/** A window's title bar: a square, hairlines either side of the spaced-out title, and anything else at the end. A
 * window over the page has its close button where the square is (`onClose`).
 * `live`: the square is orange, as it's recording.
 * `squeeze`: short of room, the aside narrows too (a part of it marked `truncate` gives way), rather than
 * running out of the bar. */
export function TitleBar({ title, aside, className, squeeze = false, live = false, onClose }: {
  title: ReactNode; aside?: ReactNode; className?: string; squeeze?: boolean; live?: boolean; onClose?: () => void;
}) {
  return (
    <div className={cx("flex h-control items-center gap-2 border-b border-ink px-2", className)}>
      {onClose ? (
        <button type="button" onClick={onClose} aria-label="Close" {...help("Close (Esc)")}
          className="-ml-1 grid size-small shrink-0 place-items-center border border-ink transition-colors hover:bg-ink hover:text-paper">
          <Icon name="close" className="size-3.5" />
        </button>
      ) : <span aria-hidden className={cx("mx-0.5 size-[9px] shrink-0", live ? "bg-accent" : "bg-ink")} />}
      <Stripes className="max-w-24 sm:max-w-none" />
      <h2 className="caps-wide shrink-0 px-1">{title}</h2>
      <Stripes />
      {aside && <div className={cx("flex min-w-0 items-center gap-2 pl-1 text-xs text-mute", !squeeze && "shrink-0")}>{aside}</div>}
    </div>
  );
}

/** A window on the page: a hairline box with a title bar. */
export function Section({ title, aside, children, className, bodyClassName, id, live }: {
  title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string; bodyClassName?: string; id?: string; live?: boolean;
}) {
  return (
    <section id={id} className={cx("mt-8 scroll-mt-14 scroll-mb-20 border border-ink bg-panel", className)}>
      {title && <TitleBar title={title} aside={aside} live={live} />}
      <div className={bodyClassName ?? "p-4 sm:p-5"}>{children}</div>
    </section>
  );
}

/** Controls that belong together, under their name: a stretch of the inspector as wide as it is, divided from the one
 * before it by a line. */
export function Group({ legend, aside, children, className, id }: {
  legend: ReactNode; aside?: ReactNode; children: ReactNode; className?: string; id?: string;
}) {
  return (
    <div id={id} className={cx("min-w-0 scroll-mt-14 scroll-mb-20 border-t border-ink px-4 pt-3.5 pb-5 first:border-t-0", className)}>
      <div className="mb-3 flex min-h-small items-center justify-between gap-2">
        <span className="caps">{legend}</span>
        {aside && <span className="min-w-0 text-xs text-mute">{aside}</span>}
      </div>
      {children}
    </div>
  );
}

export interface Choice<T> {
  value: T;
  label: string;
  note?: string;           // after the label in the list: "the Mac's default input"
  short?: string;          // on the closed box, when it's shorter than the label
  does?: string;           // under the label in the list: what it does, in a line
}

/** One of a list, in an ink box with a chevron; the list opens under it with a tick on the one chosen, as a
 * Mac's pop-up button does. Arrows, Home and End move through it, Enter or Space chooses, Esc closes it.
 * `repick`: choosing the one shown says so too (for a value that's only shown, until it's chosen).
 * `cell`: a cell of a strip, its name over what's chosen, and the list opens over it, as the strip is at the page's foot. */
export function Select<T extends string | number>({ label, value, options, onChange, placeholder = "", disabled, className,
  repick = false, cell = false, bare = false }: {
  label: string; value: T | null; options: Choice<T>[]; onChange: (v: T) => void; placeholder?: string;
  disabled?: boolean; className?: string; repick?: boolean; cell?: boolean; bare?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [atWas, setAt] = useState(0);                    // the option the keyboard (or the pointer) is on...
  const at = Math.max(0, Math.min(atWas, options.length - 1));      // ...of those there are now
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
  const rested = useRef("");                             // where the pointer last was over the list
  const chosen = options.findIndex((o) => o.value === value);
  useEffect(() => {
    if (!open) return;
    list.current?.focus();
    const away = (e: PointerEvent) => { if (!box.current?.contains(e.target as Node)) setOpen(false); };
    window.addEventListener("pointerdown", away);
    return () => window.removeEventListener("pointerdown", away);
  }, [open]);
  useEffect(() => {
    if (disabled) setOpen(false);
  }, [disabled]);
  useEffect(() => {
    if (open) document.getElementById(`${id}-${at}`)?.scrollIntoView({ block: "nearest" });
  }, [open, at, id]);
  // A cell's list starts at the cell's left, or ends at its right where that would run out of the window.
  useLayoutEffect(() => {
    const el = list.current;
    if (el && cell && el.getBoundingClientRect().right > window.innerWidth - 6) { el.style.left = "auto"; el.style.right = "-1px"; }
  }, [open, cell]);
  const show = () => {
    setAt(Math.max(0, chosen));
    setOpen(true);
  };
  const close = () => {
    setOpen(false);
    button.current?.focus();
  };
  const pick = (i: number) => {
    close();
    if (options[i] && (i !== chosen || repick)) onChange(options[i].value);
  };
  const onListKey = (e: KeyboardEvent) => {
    const last = options.length - 1;
    const to = ({ ArrowDown: Math.min(at + 1, last), ArrowUp: Math.max(at - 1, 0), Home: 0, End: last } as Record<string, number>)[e.key];
    if (to !== undefined) {
      e.preventDefault();
      setAt(to);
    } else if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      pick(at);
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      close();
    } else if (e.key === "Tab") {
      setOpen(false);
    }
  };
  const current = options[chosen];
  return (
    <div ref={box} className={cx("relative min-w-0", className)}>
      <button ref={button} type="button" role="combobox" aria-label={label} aria-haspopup="listbox" aria-expanded={open}
        aria-controls={open ? id : undefined} disabled={disabled} onClick={() => (open ? setOpen(false) : show())}
        onKeyDown={(e) => {
          if (["ArrowDown", "ArrowUp", "Enter", " "].includes(e.key)) {
            e.preventDefault();
            show();
          }
        }}
        className={cell ? cx("flex h-full w-full flex-col justify-center gap-0.5 py-2 pr-2.5 pl-3.5 text-left transition-colors",
          open ? "bg-ink text-paper" : "hover:bg-hover")
          : bare ? cx("grid h-small min-w-4 place-items-center px-1 text-sm transition-colors", open ? "bg-hover" : "hover:bg-hover")
          : cx("flex h-control w-full items-center justify-between gap-2 border bg-panel pr-2 pl-2.5 text-left text-sm transition-colors",
          disabled ? "cursor-not-allowed border-dashed border-faint text-mute" : open ? "border-ink bg-hover" : "border-ink hover:bg-hover")}>
        {cell && <span className={cx("caps", open ? "text-mute-on-ink" : "text-mute")}>{label}</span>}
        <span className={cell ? "flex w-full items-center justify-between gap-2 text-sm font-medium" : "contents"}>
          <span className={cx("truncate", !current && "text-mute")}>{current ? current.short ?? current.label : placeholder}</span>
          {!bare && <Icon name="chevron" className={cx("size-3.5 shrink-0", cell && !open && "rotate-180")} />}
        </span>
      </button>
      {open && (
        <ul ref={list} id={id} role="listbox" aria-label={label} tabIndex={-1} onKeyDown={onListKey}
          onPointerEnter={(e) => { rested.current = `${e.clientX} ${e.clientY}`; }}
          onPointerMove={(e) => { rested.current = `${e.clientX} ${e.clientY}`; }}
          aria-activedescendant={options.length ? `${id}-${at}` : undefined}
          className={cx("absolute z-30 w-max max-w-[min(26rem,80vw)] min-w-full overflow-y-auto border border-ink bg-panel outline-none",
            cell ? "bottom-full -left-px max-h-96" : "top-full left-0 max-h-64 py-1 shadow-[2px_2px_0_var(--ink)]")}>
          {options.map((o, i) => (
            <li key={String(o.value)} id={`${id}-${i}`} role="option" aria-selected={i === chosen}
              // (Only when it moves: a list opened or scrolled with the keys, under a pointer resting there, keeps its place.)
              onPointerMove={(e) => { if (`${e.clientX} ${e.clientY}` !== rested.current) setAt(i); }} onClick={() => pick(i)}
              className={cx("flex items-start gap-1.5 pr-3 pl-2 text-sm", cell ? "py-2 [&+&]:border-t [&+&]:border-line" : "py-1.5",
                i === at && "bg-hover")}>
              <span className="w-4 shrink-0">{i === chosen && <Icon name="check" className="size-3.5 translate-y-0.5" />}</span>
              <span className={cx("min-w-0", i === chosen ? "font-bold" : cell && "font-medium")}>
                {o.label}{o.note && <span className="font-normal text-mute"> <span className="text-faint">//</span> {o.note}</span>}
                {o.does && <span className="block text-xs font-normal text-mute">{o.does}</span>}
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A small label, spaced out in capitals. */
export function Label({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("caps text-mute", className)}>{children}</div>;
}

/** A square with one icon in it, beside the words it's about: look at this (white on orange), it's right (a tick on
 * ink), or there's nothing to check it against (a question mark, dashed). Never a cross: a cross means Close. */
export function Sign({ kind, className }: { kind: "look" | "right" | "unknown"; className?: string }) {
  const look = { look: "bg-accent text-on-accent", right: "bg-ink text-paper", unknown: "border border-dashed border-faint text-mute" }[kind];
  return (
    <span aria-hidden data-sign={kind} className={cx("grid size-[36px] shrink-0 place-items-center", look, className)}>
      {kind === "unknown" ? <span className="text-lg">?</span> : <Icon name={kind === "look" ? "alert" : "check"} className="size-4" />}
    </span>
  );
}

/** A warning in a line: the triangle in orange, the words in ink. Orange says where to look, and words are never in it. */
export function Warn({ children, className, small = false, alert = false }: {
  children: ReactNode; className?: string; small?: boolean; alert?: boolean;       // alert: read out as it comes up
}) {
  return (
    <p className={cx("flex items-start gap-2 text-ink", small ? "text-xs" : "text-sm", className)}>
      <Icon name="alert" className={cx("shrink-0 text-accent-ink", small ? "mt-px size-3.5" : "mt-0.5 size-4")} />
      <span role={alert ? "alert" : undefined} className="min-w-0 flex-1">{children}</span>
    </p>
  );
}

/** A notice on the page, by how loud it has to be:
 * - `failed`: hazard tape over a sign, then what failed.
 * - `look`: a sign, what's wrong in bold, what to do about it under that, and the button that does it at the right
 *   (`actions`). `tall`: the sign down the notice's whole side, for one read from the turntable.
 * - `plain`: just so you know, or waiting (with a `spinner`). Nothing is wrong, so nothing is orange. */
export function Callout({ kind = "look", title, children, actions, onDismiss, spinner = false, tall = false }: {
  kind?: "failed" | "look" | "plain"; title: ReactNode; children?: ReactNode; actions?: ReactNode;
  onDismiss?: () => void; spinner?: boolean; tall?: boolean;
}) {
  const close = onDismiss && (
    <button type="button" onClick={onDismiss} aria-label="Dismiss" {...help("Dismiss")}
      className="grid size-small shrink-0 place-items-center text-mute transition-colors hover:text-ink">
      <Icon name="close" className="size-3.5" />
    </button>
  );
  if (kind === "failed") {
    return (
      <div data-notice={kind} className="border border-ink bg-panel text-sm">
        <div aria-hidden className="tape h-2 border-b border-ink" />
        <div className="flex items-stretch">
          <Sign kind="look" className="h-auto min-h-[36px] border-r border-ink" />
          <div className="min-w-0 flex-1 px-3 py-2 font-medium">{title}</div>
          {close && <div className="px-1.5 py-1.5">{close}</div>}
        </div>
        {(children || actions) && (
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-ink px-4 py-3">
            {children && <div className="min-w-0 flex-1 basis-60">{children}</div>}{actions}
          </div>
        )}
      </div>
    );
  }
  return (
    <div data-notice={kind} className={cx("flex border bg-panel text-sm", kind === "look" ? "border-ink" : "border-faint", !tall && "gap-3 p-3")}>
      {kind === "look" ? <Sign kind="look" className={tall ? "h-auto w-[40px] border-r border-ink" : undefined} />
        : spinner && <Spinner className="mt-0.5" />}
      <div className={cx("flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-2", tall && "px-3 py-3")}>
        <div className="min-w-0 flex-1 basis-60">
          <div className="font-bold">{title}</div>
          {children && <div className={kind === "plain" ? "text-mute" : undefined}>{children}</div>}
        </div>
        {actions && <div className="flex shrink-0 flex-wrap items-center gap-3">{actions}</div>}
      </div>
      {close && <div className={tall ? "py-2.5 pr-2" : "-m-1"}>{close}</div>}
    </div>
  );
}

/** A window over the page, which dims behind it, for something to read or decide before going back to the
 * page: the × or Esc closes it, and so does a click on the page around it. It's the browser's own <dialog>,
 * opened as a modal, so it sits above everything (the menu bar, the bar at the foot, the waveforms), keeps
 * focus inside it and leaves the page behind inert. Narrow for an explainer, wide for a report; on a phone it
 * fills the screen.
 *
 * It's only there while it's open, at the end of the body, so it can be opened from anywhere (even inside a
 * paragraph), and its clicks and keys stop at it rather than reaching whatever it was opened from. Window-wide
 * shortcuts should leave alone keys from inside a dialog. */
export function Modal({ open, ...props }: ModalProps & { open: boolean }) {
  return open ? createPortal(<OpenModal {...props} />, document.body) : null;
}

type ModalProps = { onClose: () => void; title: string; width?: "narrow" | "medium" | "wide"; footer?: ReactNode; children: ReactNode };

function OpenModal({ onClose, title, width = "narrow", footer, children }: ModalProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const pressed = useRef<EventTarget | null>(null);
  const [opener] = useState(() => document.activeElement as HTMLElement | null);   // before it takes focus
  // Repeatable, as StrictMode runs it twice: taken away, the dialog closes with it.
  useLayoutEffect(() => {
    const dialog = ref.current!;
    if (!dialog.open) dialog.showModal();
    // It gives its first button the focus. Opened by a click, that has no focus ring: Safari draws one, and only
    // losing the focus and getting it back takes it off.
    const first = document.activeElement as HTMLElement | null;
    if (opener && !opener.matches(":focus-visible") && first?.matches(":focus-visible")) {
      first.blur();
      first.focus({ focusVisible: false } as FocusOptions);
    }
    const root = document.documentElement;
    const overflow = root.style.overflow;
    root.style.overflow = "hidden";       // the page behind doesn't scroll under a trackpad either
    return () => {
      root.style.overflow = overflow;
      // Back to what opened it, once the dialog is gone: until then, the page behind is inert. (Not every
      // browser does this for a dialog taken away while open.)
      queueMicrotask(() => { if (opener?.isConnected) opener.focus(); });
    };
  }, [opener]);
  return (
    <dialog ref={ref} aria-label={title}
      onClose={onClose}       // Esc: the browser closes it, and the page takes it away
      // A click on the dimmed page around it lands on the dialog itself, as its box has no padding. Only if the
      // press started there too: selecting text inside and letting go outside isn't a click outside.
      onMouseDown={(e) => { pressed.current = e.target; }}
      onClick={(e) => {
        e.stopPropagation();
        if (e.target === e.currentTarget && pressed.current === e.currentTarget) onClose();
      }}
      onKeyDown={(e) => e.stopPropagation()}
      className={cx("m-auto max-h-[calc(100dvh-3rem)] max-w-none border border-ink bg-panel p-0 text-ink open:flex open:flex-col",
        width === "wide" ? "w-[min(68rem,calc(100vw-3rem))]" : width === "medium" ? "w-[min(52rem,calc(100vw-3rem))]"
          : "w-[min(38rem,calc(100vw-3rem))]",
        "max-sm:h-dvh max-sm:max-h-none max-sm:w-screen max-sm:border-0")}>
      <TitleBar title={title} className="shrink-0" onClose={onClose} />
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4 sm:p-5">{children}</div>
      {footer && (
        <div className="mx-4 flex shrink-0 flex-wrap items-center justify-end gap-x-4 gap-y-2 border-t border-line py-3 sm:mx-5">
          {footer}
        </div>
      )}
    </dialog>
  );
}

/** What deleting a rip puts in the Trash: its recording too, if Leadertape wrote it; never the person's own file. */
export function whatGoes(job: Job): string {
  if (!job.recording) return "The rip goes to the Trash.";
  return job.ours ? "The rip and its recording go to the Trash."
    : "The rip goes to the Trash. Your recording stays where it is.";
}

/** Asks before a rip is deleted, in a modal: the one place the page asks first. (Start again and the rest
 * don't: what they move to the Trash, Put Back brings back, and asking every time teaches clicking through.)
 * `ask(name, job, run)` opens it for the rip `job`, called `name`; Delete runs `run`, Cancel or Esc does nothing. */
export function useConfirmDelete() {
  const [asked, setAsked] = useState<{ name: string; job: Job; run: () => void } | null>(null);
  const close = () => setAsked(null);
  const element = (
    <Modal open={asked !== null} onClose={close} title="Delete rip" footer={<>
      <Button variant="quiet" onClick={close}>Cancel</Button>
      <Button variant="sure" onClick={() => { const run = asked!.run; close(); run(); }}>Delete</Button>
    </>}>
      <p className="text-sm leading-relaxed">
        Delete <span className="font-medium">{asked?.name}</span>? {asked && whatGoes(asked.job)} Any files made stay where
        they are.
      </p>
    </Modal>
  );
  return { ask: (name: string, job: Job, run: () => void) => setAsked({ name, job, run }), element };
}

/** A part of a modal, under a small spaced-out heading. */
export function Part({ title, children, className }: { title: string; children: ReactNode; className?: string }) {
  return (
    <section className={className}>
      <Label className="mb-2.5"><h3>{title}</h3></Label>
      {children}
    </section>
  );
}

/** A track's length against the release's: in orange when it's far enough off to be worth a look. */
export function VsRelease({ diff }: { diff: number | null }) {
  if (diff === null) return <span className="text-mute">unknown</span>;
  const off = Math.abs(diff) > 6;
  return <span className={cx("tabular", off ? "font-medium text-accent-ink" : "text-mute")}>{signed(diff)} s</span>;
}

/** Scroll to an element and outline it in orange for a moment, to show where a button has taken you. */
export function showAndFlash(el: Element | null | undefined, block: ScrollLogicalPosition = "center") {
  if (!el) return;
  el.scrollIntoView({ behavior: "smooth", block });
  el.classList.remove("flash");
  // After the scroll has mostly happened, so it's seen.
  window.setTimeout(() => {
    el.classList.remove("flash");
    void (el as HTMLElement).offsetWidth;   // restarts the animation if it's still running
    el.classList.add("flash");
    el.addEventListener("animationend", () => el.classList.remove("flash"), { once: true });
  }, 250);
}

/** The page's colours, from its CSS, for drawing on canvases (light or dark as the page is). */
export function colours() {
  const css = getComputedStyle(document.documentElement);
  const v = (name: string) => css.getPropertyValue(name).trim();
  return {
    ink: v("--ink"), ink2: v("--ink-2"), mute: v("--mute"), faint: v("--faint"), line: v("--line"),
    lineStrong: v("--line-strong"), accent: v("--accent"), panel: v("--panel"), paper: v("--paper"),
  };
}

export const CANVAS_FONT = `10px "JetBrains Mono Variable", ui-monospace, Menlo, monospace`;

// --- formatting -----------------------------------------------------------------------------------

/** A folder or file as a person reads it (docs/mac-app.md, “Rules for changing it”): from the home folder down, with
 * " › " between the parts, "Music › Leadertape › Processed Rips", never "/Users/…". `~/Music` reads the same. On
 * another disk, from the disk's name ("Records › Rips", not "/Volumes/Records/Rips"); anywhere else, from the top.
 * Show the whole path in a help balloon with it. `home`: the Mac's home folder, which the server writes into the
 * page; without it (the dev server), a /Users/name or /home/name at the start is taken to be it. */
export function pathText(path: string, home: string | null = host.home): string {
  const trimmed = path.length > 1 ? path.replace(/\/+$/, "") : path;
  const top = home?.replace(/\/+$/, "");
  let rest: string;
  if (trimmed === "~" || trimmed.startsWith("~/")) rest = trimmed.slice(1);
  else if (top && (trimmed === top || trimmed.startsWith(top + "/"))) rest = trimmed.slice(top.length);
  else if (!top && /^\/(Users|home)\/[^/]+(\/|$)/.test(trimmed)) rest = trimmed.replace(/^\/(Users|home)\/[^/]+/, "");
  else rest = trimmed.replace(/^\/Volumes(?=\/)/, "");
  const parts = rest.split("/").filter(Boolean);
  return parts.length ? parts.join(" › ") : rest === "" && trimmed !== "/" ? "Home" : "/";
}

/** A path as a person types it: from the home folder, "~/Music/Leadertape", or whole. */
export function homePath(path: string, home: string | null = host.home): string {
  const top = home?.replace(/\/+$/, "");
  return top && (path === top || path.startsWith(top + "/")) ? "~" + path.slice(top.length) : path;
}

/** The last part of a path: "Side A.wav". */
export function fileName(path: string): string {
  return path.slice(path.lastIndexOf("/") + 1);
}

/** A path as `pathText` writes it, in two: the folders on the way, with a "›" after them, and the last part. */
export function pathParts(path: string, home: string | null = host.home): [string, string] {
  const parts = pathText(path, home).split(" › ");
  return [parts.slice(0, -1).map((p) => `${p} › `).join(""), parts.at(-1)!];
}

/** A path on one line, cut short where there isn't room for it from its front, which is the same for every rip: its last
 * part is whole, unless it's wider than the room by itself. `line`: a line under the last part, as it can be pressed. */
export function PathLine({ path, line = false }: { path: string; line?: boolean }) {
  const [front, last] = pathParts(path);
  return (
    <span className="flex min-w-0 items-baseline">
      {front && <span className="min-w-0 truncate whitespace-pre text-mute">{front}</span>}
      <span className={cx("max-w-full shrink-0 truncate font-medium text-ink", line && "border-b border-mute")}>{last}</span>
    </span>
  );
}

/** A path that shows its file or folder in the Finder when pressed: written as `pathText` does, the folder icon
 * before it. It reads as a path, not a button (no brackets or border; its last part is underlined), and its help
 * balloon says what pressing it does, then the whole path. */
export function PathButton({ path, onShow, className }: {
  path: string; onShow: () => void; className?: string;
}) {
  return (
    <button type="button" onClick={onShow} {...help(`Show in Finder\n${path}`)}
      className={cx("group/path flex min-w-0 items-center gap-2 text-left", className)}>
      <Icon name="folder" className="size-4 shrink-0" />
      <PathLine path={path} line />
    </button>
  );
}


export function duration(seconds: number): string {
  const s = Math.round(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

export function size(bytes: number): string {
  if (bytes >= 1024 ** 3) return `${(bytes / 1024 ** 3).toFixed(1)} GB`;
  if (bytes >= 1024 ** 2) return `${Math.round(bytes / 1024 ** 2)} MB`;
  return `${Math.max(1, Math.round(bytes / 1024))} KB`;
}

/** When: "Today, 21:06", "Yesterday, 21:06", then the day, "7 Dec" ("7 Dec 2025" in another year), with its time
 * too if `withTime` ("7 Dec, 21:06"). */
export function when(iso: string, withTime = false): string {
  const d = new Date(iso);
  const today = new Date();
  const days = daysAgo(d);
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (days === 0) return `Today, ${time}`;
  if (days === 1) return `Yesterday, ${time}`;
  const day = d.toLocaleDateString([], { day: "numeric", month: "short", year: d.getFullYear() === today.getFullYear() ? undefined : "numeric" });
  return withTime ? `${day}, ${time}` : day;
}

/** How many calendar days ago `d` was, by the clock here: 0 today, 1 yesterday. */
export function daysAgo(d: Date): number {
  return Math.round((new Date(new Date().toDateString()).getTime() - new Date(d.toDateString()).getTime()) / 864e5);
}

/** A number with a true minus sign (and a plus, with `plus`). Rounds −0.0 to 0.0. */
export function num(n: number, digits = 1, plus = false): string {
  const t = Math.abs(n).toFixed(digits);
  const zero = Number(t) === 0;
  return `${n < 0 && !zero ? "−" : plus && !zero ? "+" : ""}${t}`;
}

export function signed(n: number, digits = 1): string {
  return num(n, digits, true) === "0." + "0".repeat(digits) ? "±0" : num(n, digits, true);
}
