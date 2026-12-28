// The page's own parts: the buttons, controls, notices and windows every screen is made of (docs/design-system.md says what
// each is for). The bigger ones have a file each: Select.tsx, Menu.tsx, Modal.tsx, Balloons.tsx, Cover.tsx, StatusChip.tsx.

import { useLayoutEffect, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import { flushSync } from "react-dom";
import { pathParts } from "./format";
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
  split: "M8 3v10M5.5 8H1.5M3.5 6l-2 2 2 2M10.5 8h4M12.5 6l2 2-2 2",      // two arrows apart...
  join: "M8 3v10M1.5 8h4M3.5 6l2 2-2 2M14.5 8h-4M12.5 6l-2 2 2 2",       // ...and together
  click: "M1.5 8h4L7 3l2 10 1.5-5h4",                                    // a spike in a quiet waveform
  headphones: "M2.5 10.5V8a5.5 5.5 0 0 1 11 0v2.5M2.5 9.5h2.5v4h-2.5zM11 9.5h2.5v4H11z",
} as const;

export type IconName = keyof typeof paths;

export function Icon({ name, className = "size-4" }: { name: IconName; className?: string }) {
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
 *  On a 16-unit grid, so its size is a multiple of 16px: between pixels, Safari fills every one a square touches. index.html's favicon is the same drawing. */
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

/** How a label looks, which says what it means before its words or its colour do: solid ink, your turn; a dot on
 * orange at its left, recording; an orange edge and a spinner, working by itself; an ink edge, done; a dashed one,
 * waiting, or stopped; hazard tape at its left, failed. (`Chip` draws them.) */
export type Look = "turn" | "live" | "working" | "done" | "waiting" | "failed";
const LOOKS: Record<Look, string> = {
  turn: "border-ink bg-ink text-paper",
  live: "border-ink bg-panel text-ink",
  working: "border-accent bg-panel text-ink",
  done: "border-ink bg-panel text-ink",
  waiting: "border-dashed border-faint bg-panel text-mute",
  failed: "border-ink bg-panel text-ink",
};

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

/** A small whole number, one up or down at a time, or typed. Empty (null) is a choice of its own, a step under the least,
 * for one that needn't be said. */
export function Stepper({ label, value, min = 1, max, onChange, disabled = false }: {
  label: string; value: number | null; min?: number; max: number; onChange: (v: number | null) => void; disabled?: boolean;
}) {
  const step = "w-7 enabled:hover:bg-ink enabled:hover:text-paper disabled:cursor-not-allowed disabled:text-faint";
  return (
    <div className={cx("flex h-control shrink-0 items-stretch border bg-panel text-sm", disabled ? "border-dashed border-faint" : "border-ink")}>
      <button type="button" aria-label={`${label}: one fewer`} className={step} disabled={disabled || value === null}
        onClick={() => onChange(value! > min ? value! - 1 : null)}>−</button>
      <input type="number" aria-label={label} value={value ?? ""} min={min} max={max} disabled={disabled} placeholder="–"
        onChange={(e) => {
          const v = Number(e.target.value);
          if (!e.target.value) onChange(null);
          else if (Number.isInteger(v) && v >= min && v <= max) onChange(v);
        }}
        className="tabular w-10 border-x border-ink bg-panel text-center placeholder:text-mute focus:bg-paper focus:outline-none disabled:border-faint disabled:text-mute" />
      <button type="button" aria-label={`${label}: one more`} className={step} disabled={disabled || value === max}
        onClick={() => onChange(value === null ? min : value + 1)}>+</button>
    </div>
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
      className={cx("grid size-4 shrink-0 place-items-center border transition-colors",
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
    <div className={cx("flex h-control items-center gap-2 border-b border-ink pr-2 pl-3", className)}>
      {onClose ? (
        <button type="button" onClick={onClose} aria-label="Close" {...help("Close (Esc)")}
          className="-ml-2 grid size-small shrink-0 place-items-center border border-ink transition-colors hover:bg-ink hover:text-paper">
          <Icon name="close" className="size-3.5" />
        </button>
      ) : <span aria-hidden className={cx("mr-1 size-2 shrink-0", live ? "bg-accent" : "bg-ink")} />}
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
    <section id={id} className={cx("mt-5 scroll-mt-14 scroll-mb-20 border border-ink bg-panel", className)}>
      {title && <TitleBar title={title} aside={aside} live={live} />}
      <div className={bodyClassName ?? "px-5 py-4"}>{children}</div>
    </section>
  );
}

/** Controls that belong together, under their name: a stretch of the inspector as wide as it is, divided from the one
 * before it by a line. */
export function Group({ legend, aside, children, className, id }: {
  legend: ReactNode; aside?: ReactNode; children: ReactNode; className?: string; id?: string;
}) {
  return (
    <div id={id} className={cx("min-w-0 scroll-mt-14 scroll-mb-20 border-t border-ink px-4 pt-2 pb-5 first:border-t-0", className)}>
      <div className="mb-1 flex min-h-small items-center justify-between gap-2">
        <span className="caps">{legend}</span>
        {aside && <span className="min-w-0 text-xs text-mute">{aside}</span>}
      </div>
      {children}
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
    <div data-notice={kind} className={cx("flex border bg-panel text-sm", kind === "look" ? "border-ink" : "border-faint", !tall && (kind === "plain" ? "gap-3 px-5 py-3" : "gap-3 p-3"))}>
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
