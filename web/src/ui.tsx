// Small building blocks shared by the screens.

import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState, type ButtonHTMLAttributes, type KeyboardEvent, type ReactNode, type RefObject } from "react";
import { createPortal } from "react-dom";
import { YOUR_TURN, type Job, type Status } from "./api";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

type Variant = "primary" | "accent" | "secondary" | "ghost" | "danger";

/** Text in brackets, [ like this ]: under the pointer the text and brackets turn orange, with no background.
 * For buttons and links that aren't Buttons, with `Brackets` inside. */
const BRACKET_SHAPE = "group/b inline-flex items-center gap-2 whitespace-nowrap transition-colors hover:text-accent-ink";
export const BRACKETED = cx(BRACKET_SHAPE, "text-ink-2");

/** The brackets around a bracketed button's text, faint until the pointer is over it. */
export function Brackets({ children }: { children: ReactNode }) {
  const bracket = "text-faint transition-colors group-hover/b:text-accent-ink";
  return <><span aria-hidden className={bracket}>[</span>{children}<span aria-hidden className={bracket}>]</span></>;
}

/** Primary: ink, orange under the pointer. Accent: orange, ink under the pointer, for the one button that starts
 * something live (Record). Secondary: an ink outline that inverts. Ghost and danger: text in
 * brackets, [ like this ], that turns orange under the pointer. */
export function Button({
  variant = "secondary",
  busy = false,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean }) {
  const styles: Record<Variant, string> = {
    primary: "border border-ink bg-ink text-paper hover:border-accent hover:bg-accent hover:text-white disabled:border-faint disabled:bg-faint disabled:text-paper",
    accent: "border border-accent bg-accent text-white hover:border-ink hover:bg-ink hover:text-paper disabled:border-faint disabled:bg-faint disabled:text-paper",
    secondary: "border border-ink bg-panel text-ink hover:bg-ink hover:text-paper",
    ghost: cx(BRACKETED, "px-1.5"),
    danger: cx(BRACKET_SHAPE, "px-1.5 text-accent-ink"),
  };
  const bracketed = variant === "ghost" || variant === "danger";
  return (
    <button
      className={cx(
        "inline-flex h-8 shrink-0 items-center justify-center gap-2 px-3 text-sm whitespace-nowrap transition-colors select-none",
        "disabled:cursor-not-allowed disabled:opacity-50",
        styles[variant],
        className,
      )}
      disabled={busy || rest.disabled}
      {...rest}
    >
      {bracketed ? <Brackets>{busy && <Spinner />}{children}</Brackets> : <>{busy && <Spinner />}{children}</>}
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
  pause: "M5 3.5v9M11 3.5v9",
  folder: "M2 3h4.5l1.5 1.5h6V13H2z",
  upload: "M8 11V3M4.5 6.5L8 3l3.5 3.5M3 13h10",
  alert: "M8 6v3.5M8 11.5v.01M8 2L1.5 13.5h13z",
  external: "M9 3h4v4M13 3L7.5 8.5M11 9.5V13H3V5h3.5",
  dot: "M8 8h.01",
  close: "M4.5 4.5l7 7M11.5 4.5l-7 7",
  reset: "M2 8a6 6 0 1 0 6-6 6.5 6.5 0 0 0-4.5 1.8L2 5.3M2 2v3.3h3.3",
  note: "M6 11.5V3.5l7-1.5v8M6 11.5a2 2 0 1 1-4 0 2 2 0 0 1 4 0zM13 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0z",
  text: "M3 4h10M3 8h10M3 12h6",
  image: "M2.5 3.5h11v9h-11zM2.5 10.5l3-3 3 3 2-2 3 3M10.5 6.5v.01",
  sidebar: "M2.5 3.5h11v9h-11zM6.5 3.5v9",
  plus: "M8 3v10M3 8h10",
  chevron: "M4 6.5l4 4 4-4",
} as const;

export function Icon({ name, className = "size-4" }: { name: keyof typeof paths; className?: string }) {
  const filled = name === "play";
  return (
    <svg className={className} viewBox="0 0 16 16" aria-hidden
      fill={filled ? "currentColor" : "none"} stroke="currentColor"
      strokeWidth={name === "dot" ? 4 : 1.25} strokeLinecap="square" strokeLinejoin="miter">
      <path d={paths[name]} />
    </svg>
  );
}

/** vinylrip's mark: half a record, in pixels, turning into level bars; the one orange for its label.
 *  On a 16-unit grid, so at its title-bar size each square is one pixel. index.html's favicon is the same drawing. */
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
  plus: "M7 3h2v10H7zM3 7h10v2H3z",
  // The mark made whole: the record without its level bars, its label the one orange (`accent` below).
  record: "M6 1h4v1H6zM4 2h2v1H4zM10 2h2v1h-2zM3 3h1v1H3zM12 3h1v1h-1zM2 4h1v2H2zM13 4h1v2h-1zM1 6h1v4H1zM14 6h1v4h-1zM2 10h1v2H2zM13 10h1v2h-1zM3 12h1v1H3zM12 12h1v1h-1zM4 13h2v1H4zM10 13h2v1h-2zM6 14h4v1H6z",
  eye: "M5 4h6v1H5zM3 5h2v1H3zM11 5h2v1h-2zM2 6h1v1H2zM13 6h1v1h-1zM1 7h1v2H1zM14 7h1v2h-1zM2 9h1v1H2zM13 9h1v1h-1zM3 10h2v1H3zM11 10h2v1h-2zM5 11h6v1H5zM6 6h4v4H6z",
  gear: "M6 4h4v1H6zM5 5h6v1H5zM4 6h2v4H4zM10 6h2v4h-2zM5 10h6v1H5zM6 11h4v1H6zM7 2h2v2H7zM7 12h2v2H7zM2 7h2v2H2zM12 7h2v2h-2zM3 3h2v2H3zM11 3h2v2h-2zM3 11h2v2H3zM11 11h2v2h-2z",
} as const;

/** An icon in pixels, in the ink around it (so it turns over with a selected row): the sidebar's, collapsed. */
export function PixelIcon({ name, className = "size-4" }: { name: keyof typeof pixels; className?: string }) {
  return (
    <svg viewBox="0 0 16 16" className={className} aria-hidden shapeRendering="crispEdges">
      <path className="fill-current" d={pixels[name]} />
      {name === "record" && <rect x="6" y="6" width="4" height="4" className="fill-accent" />}
    </svg>
  );
}

/** A record, in line, for a release without cover art. */
export function Disc({ className = "size-12", bare = false }: { className?: string; bare?: boolean }) {
  return (
    <div className={cx("grid shrink-0 place-items-center bg-panel", !bare && "border border-ink", className)}>
      <svg viewBox="0 0 32 32" className="size-4/5 text-ink" aria-hidden fill="none" stroke="currentColor" strokeWidth="0.6">
        <circle cx="16" cy="16" r="14" />
        <circle cx="16" cy="16" r="11" strokeDasharray="1 1.5" />
        <circle cx="16" cy="16" r="8" strokeDasharray="1 1.5" />
        <circle cx="16" cy="16" r="5" />
        <circle cx="16" cy="16" r="1" fill="currentColor" />
      </svg>
    </div>
  );
}

/** A release's cover, or a drawn record where there's none. `bare`: without its border, as in a grid of them. */
export function Cover({ url, className = "size-12", bare = false }: { url: string | null; className?: string; bare?: boolean }) {
  const [failed, setFailed] = useState<string | null>(null);
  if (!url || failed === url) return <Disc className={className} bare={bare} />;
  return <img src={url} alt="" onError={() => setFailed(url)}
    className={cx("shrink-0 bg-panel object-cover", !bare && "border border-ink", className)} />;
}

const WAITING = "border-dashed border-line-strong text-mute";
const WORKING = "border-accent text-accent-ink";
const YOUR_TURN_LOOK = "border-ink bg-ink text-paper";
// A new rip (no recording yet) has no chip: it's New rip with its release info filled in.
const statusLook: Record<Exclude<Status, "new">, [string, string]> = {
  recording: ["Recording", "border-accent bg-accent text-white"],
  recorded: ["Recorded", YOUR_TURN_LOOK],
  queued: ["Waiting", WAITING],
  analysing: ["ID'ing tracks", WORKING],
  review: ["Ready to review", YOUR_TURN_LOOK],
  rendering: ["Making files", WORKING],
  done: ["Done", "border-ink text-ink"],
  failed: ["Failed", "border-accent bg-accent text-white"],
  cancelled: ["Stopped", WAITING],
  interrupted: ["Interrupted", "border-dashed border-accent text-accent-ink"],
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
  const [shown, look] = saving && job.status === "recording" ? ["Saving", WORKING] : statusLook[job.status];
  const label = job.status !== "recorded" ? shown
    : job.take_problem ? "Check the recording" : !job.tracklist ? "Needs release info" : shown;
  return (
    <span className={cx("inline-flex h-6 shrink-0 items-center gap-1.5 border px-2 text-[0.68rem] font-medium tracking-[0.14em] uppercase", look)}>
      {(job.status === "analysing" || job.status === "rendering" || saving) && <Spinner />}
      <span>{label}</span>
    </span>
  );
}

/** A word in a chip shaped as a status chip is, for a part of something: a track "Made", "Cleaning", "Waiting";
 * the recording's REC ("live": filled orange, as the Recording chip). */
export function Chip({ look, children }: { look: "working" | "waiting" | "done" | "live"; children: ReactNode }) {
  const looks = { working: WORKING, waiting: WAITING, done: "border-ink text-ink", live: statusLook.recording[1] };
  return (
    <span className={cx("inline-flex h-6 shrink-0 items-center gap-1.5 border px-2 text-[0.62rem] font-medium tracking-[0.14em] uppercase", looks[look])}>
      {children}
    </span>
  );
}

/** How far something has got, 0–1: upright stripes filling a hairline box, orange while it goes, grey once it
 * has stopped. */
export function ProgressBar({ fraction, label, stopped = false, className }: {
  fraction: number; label: string; stopped?: boolean; className?: string;
}) {
  const percent = Math.round(Math.min(1, Math.max(0, fraction)) * 100);
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={percent}
      className={cx("h-4 border border-ink bg-panel p-px", className)}>
      <div className="h-full transition-[width] duration-500 ease-linear" style={{ width: `${percent}%`,
        backgroundImage: `repeating-linear-gradient(to right, var(${stopped ? "--mute" : "--accent"}) 0 4px, transparent 4px 6px)` }} />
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

/** Something said about the page in a dashed box: what happened to a make, what the report has to check. */
export function Note({ children, className }: { children: ReactNode; className?: string }) {
  return <div className={cx("border border-dashed border-line-strong bg-panel px-4 py-3 text-sm", className)}>{children}</div>;
}

/** A small × that removes something (a file, a rip). */
export function RemoveButton({ label, title, onClick }: { label: string; title: string; onClick: () => void }) {
  return (
    <button type="button" onClick={onClick} aria-label={label} title={title}
      className="grid size-7 shrink-0 place-items-center text-faint transition-colors hover:text-accent-ink">
      <Icon name="close" className="size-3.5" />
    </button>
  );
}

/** A setting's name and its control, as a row of a two-column grid (the page around it sizes the columns);
 * stacked on a phone. */
export function Row({ label, tip, children, className }: { label: string; tip?: string; children: ReactNode; className?: string }) {
  return (
    <div className="grid gap-1.5 sm:contents">
      <div className="text-xs tracking-[0.15em] text-mute uppercase"><Tip tip={tip}>{label}</Tip></div>
      <div className={cx("min-w-0", className)}>{children}</div>
    </div>
  );
}

/** A small label in its own cell at the start of a boxed control, such as POS before the playhead's time. */
export function Tag({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span aria-hidden className={cx("grid shrink-0 place-items-center border-r border-ink px-1.5 text-[0.62rem] tracking-[0.15em] text-mute uppercase", className)}>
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
}: {
  value: T;
  options: { value: T; label: string; hint?: string; disabled?: string }[];   // hint: what it is; disabled: why not. On hover
  onChange: (v: T) => void;
  label: string;
  small?: boolean;
  tag?: string;
}) {
  return (
    <div role="radiogroup" aria-label={label} className="inline-flex items-stretch border border-ink bg-panel">
      {tag && <Tag>{tag}</Tag>}
      {options.map((o, i) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value}
          disabled={!!o.disabled} title={o.disabled ?? o.hint}
          onClick={() => onChange(o.value)}
          className={cx(
            "whitespace-nowrap transition-colors", small ? "h-6 px-2 text-xs" : "h-[calc(2rem-2px)] px-3 text-sm",   // as tall as a Button, border and all
            i > 0 && "border-l border-ink",
            value === o.value ? "bg-ink text-paper"
              : o.disabled ? "cursor-not-allowed text-faint"
              : "text-ink-2 hover:bg-ink/[0.07] hover:text-ink",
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
          className={cx("grid h-[calc(2rem-2px)] place-items-center px-3.5 text-sm whitespace-nowrap transition-colors",
            i > 0 && "border-l border-ink",
            t.id === current ? "bg-ink text-paper" : "text-ink-2 hover:bg-ink/[0.07] hover:text-ink")}>
          {t.label}
        </a>
      ))}
    </nav>
  );
}

/** On or off: a square that slides along a hairline box, the box filled in ink when on. */
export function Switch({ checked, onChange, label, disabled }: {
  checked: boolean; onChange: (v: boolean) => void; label: string; disabled?: boolean;
}) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}
      disabled={disabled}
      className={cx("relative h-[1.125rem] w-9 shrink-0 border border-ink transition-colors disabled:cursor-not-allowed disabled:opacity-40",
        checked ? "bg-ink" : "bg-panel enabled:hover:bg-ink/[0.07]")}>
      <span className={cx("absolute top-[2px] left-[2px] size-3 transition-transform",
        checked ? "translate-x-[1.125rem] bg-paper" : "border border-ink bg-panel")} />
    </button>
  );
}

/** A label with a dotted underline whose explanation comes up in a help balloon, as System 7's did: a box with a
 * hard shadow and a stepped tail pointing at the label. It comes up a moment after the pointer stops on the
 * label (so sweeping down a column of settings doesn't flash one after another), or at once when the label is
 * tabbed to, and goes on leaving, Escape, or a scroll.
 *
 * The label takes focus, so the explanation is there from the keyboard too, at the cost of a tab stop each;
 * the balloon is its `aria-describedby`, which screen readers read whether or not it's showing. It's a popover,
 * in the top layer, so no panel's overflow clips it and it shows over a modal; it lives at the end of the
 * modal it's in (else the body), out of the label's text, so a heading or a row reads only its own words. */
export function Tip({ tip, children, className }: { tip?: string; children: ReactNode; className?: string }) {
  const id = useId();
  const ref = useRef<HTMLSpanElement>(null);
  const [host, setHost] = useState<Element | null>(null);
  const [open, setOpen] = useState<"hover" | "focus" | null>(null);
  const timer = useRef(0);
  const pressed = useRef(false);
  useLayoutEffect(() => { if (tip) setHost(ref.current!.closest("dialog") ?? document.body); }, [tip]);
  useEffect(() => () => clearTimeout(timer.current), []);
  const close = useCallback(() => { clearTimeout(timer.current); setOpen(null); }, []);
  if (!tip) return <span className={className}>{children}</span>;
  return (
    <span ref={ref} tabIndex={0} aria-describedby={id}
      className={cx("cursor-help underline decoration-line-strong decoration-dotted underline-offset-4", className)}
      onPointerEnter={(e) => {
        if (e.pointerType === "touch" || open) return;
        clearTimeout(timer.current);
        timer.current = window.setTimeout(() => setOpen("hover"), 300);
      }}
      onPointerLeave={() => { if (open !== "focus") close(); }}
      // Only focus from the keyboard: a click focuses it too, and the pointer's balloon is on its way then.
      onPointerDown={() => { pressed.current = true; }}
      onFocus={() => { if (!pressed.current) { clearTimeout(timer.current); setOpen("focus"); } }}
      onBlur={() => { pressed.current = false; close(); }}>
      {children}
      {host && createPortal(<Balloon id={id} anchor={ref} open={!!open} byKeyboard={open === "focus"} onClose={close}>{tip}</Balloon>, host)}
    </span>
  );
}

/** One balloon at a time: the one showing, closed when another opens. */
let shownBalloon: (() => void) | null = null;

/** Tip's balloon: there all along for screen readers, shown below the label (above it, where there's no room
 * below), with its tail's point just under the label's start. Placed once it's showing, as its size is only
 * known then. */
function Balloon({ id, anchor, open, byKeyboard, onClose, children }: {
  id: string; anchor: RefObject<HTMLElement | null>; open: boolean; byKeyboard: boolean; onClose: () => void; children: ReactNode;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const tail = useRef<SVGSVGElement>(null);
  useLayoutEffect(() => {
    const el = ref.current!;
    if (!open || !el.showPopover) return;
    if (shownBalloon) shownBalloon();
    shownBalloon = onClose;
    el.showPopover();
    const at = anchor.current!.getBoundingClientRect();
    const { width, height } = el.getBoundingClientRect();
    const margin = 6, gap = 2, inset = 14;                    // the tail's point is `inset` in from the balloon's left
    const point = at.left + Math.min(at.width / 2, 10);
    const left = Math.max(margin, Math.min(point - inset, window.innerWidth - margin - width));
    const below = at.bottom + gap + height <= window.innerHeight - margin || at.top - gap - height < margin;
    el.dataset.side = below ? "below" : "above";
    el.style.left = `${Math.round(left)}px`;
    el.style.top = `${Math.round(below ? at.bottom + gap : at.top - gap - height)}px`;
    // Shifted along to stay in the window, the tail still points at the label, as far as the box reaches.
    tail.current!.style.marginLeft = `${Math.round(Math.max(2, Math.min(point - left, width - 18)))}px`;
    // Anything scrolling moves the label from under it; Escape puts it away (and, if it came up from the
    // keyboard, only it: the modal it's in stays).
    const onScroll = () => onClose();
    const onKey = (e: globalThis.KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (byKeyboard) { e.preventDefault(); e.stopPropagation(); }
      onClose();
    };
    window.addEventListener("scroll", onScroll, { capture: true, passive: true });
    window.addEventListener("resize", onScroll);
    document.addEventListener("keydown", onKey, { capture: true });
    return () => {
      if (shownBalloon === onClose) shownBalloon = null;
      if (el.matches(":popover-open")) el.hidePopover();
      window.removeEventListener("scroll", onScroll, { capture: true });
      window.removeEventListener("resize", onScroll);
      document.removeEventListener("keydown", onKey, { capture: true });
    };
  }, [open, byKeyboard, anchor, onClose]);
  return (
    <div ref={ref} id={id} role="tooltip" popover="manual"
      className="group pointer-events-none fixed inset-auto m-0 hidden flex-col overflow-visible border-0 bg-transparent p-0 text-xs text-ink data-[side=above]:flex-col-reverse [&:popover-open]:flex">
      {/* The tail, in whole steps: a staircase from the box up to a point, upside down above the label. */}
      <svg ref={tail} aria-hidden width="22" height="14" viewBox="0 0 11 7" shapeRendering="crispEdges"
        className="relative -mb-px block shrink-0 fill-ink group-data-[side=above]:mt-[-1px] group-data-[side=above]:mb-0 group-data-[side=above]:-scale-y-100">
        <path d="M0 0h1v1h1v1h1v1h1v1h1v1h1v1h1v1H4V6H3V4H2V3H1V1H0z" />
      </svg>
      <div className="w-max max-w-[30ch] border border-ink bg-panel px-2.5 py-2 leading-snug shadow-[2px_2px_0_var(--ink)]">{children}</div>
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

/** A window's title bar: a box, hairlines either side of the spaced-out title, and anything else at the end.
 * `squeeze`: short of room, the aside narrows too (a part of it marked `truncate` gives way), rather than
 * running out of the bar. */
export function TitleBar({ title, aside, className, squeeze = false }: {
  title: ReactNode; aside?: ReactNode; className?: string; squeeze?: boolean;
}) {
  return (
    <div className={cx("flex h-8 items-center gap-2 border-b border-ink px-2", className)}>
      <span aria-hidden className="grid size-3 shrink-0 place-items-center border border-ink"><span className="size-1 bg-ink" /></span>
      <Stripes className="max-w-24 sm:max-w-none" />
      <h2 className="shrink-0 px-1 text-xs font-medium tracking-[0.3em] uppercase">{title}</h2>
      <Stripes />
      {aside && <div className={cx("flex min-w-0 items-center gap-2 pl-1 text-xs text-mute", !squeeze && "shrink-0")}>{aside}</div>}
    </div>
  );
}

/** A window on the page: a hairline box with a title bar. */
export function Section({ title, aside, children, className, bodyClassName, id }: {
  title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string; bodyClassName?: string; id?: string;
}) {
  return (
    <section id={id} className={cx("mt-8 scroll-mt-14 scroll-mb-20 border border-ink bg-panel", className)}>
      {title && <TitleBar title={title} aside={aside} />}
      <div className={bodyClassName ?? "p-4 sm:p-5"}>{children}</div>
    </section>
  );
}

/** Controls that belong together, in a dashed box with its name set into the top edge. */
export function Group({ legend, aside, children, className, id }: {
  legend: ReactNode; aside?: ReactNode; children: ReactNode; className?: string; id?: string;
}) {
  return (
    <div id={id} className={cx("relative min-w-0 scroll-mt-14 scroll-mb-20 border border-dashed border-line-strong px-3 pt-5 pb-3 sm:px-4", className)}>
      <div className="absolute inset-x-2 top-0 flex -translate-y-1/2 items-center justify-between gap-2 leading-5">
        <span className="bg-panel px-1.5 text-xs tracking-[0.2em] uppercase">{legend}</span>
        {aside && <span className="min-w-0 bg-panel px-1.5 text-xs text-mute">{aside}</span>}
      </div>
      {children}
    </div>
  );
}

/** A numbered step of a page, and what it's for: "1 Recording // make one now, or use one you already have". */
export function Step({ n, title, aside, className }: { n: number; title: string; aside?: string; className?: string }) {
  return (
    <h2 className={cx("flex items-center gap-2.5 text-[0.68rem] tracking-[0.18em] uppercase", className)}>
      <span aria-hidden className="tabular grid h-4 min-w-4 place-items-center bg-ink px-1 tracking-normal text-paper">{n}</span>
      <span className="font-medium">{title}</span>{" "}
      {aside && <span className="text-mute"><span className="text-faint">//</span> {aside}</span>}
    </h2>
  );
}

export interface Choice<T> {
  value: T;
  label: string;
  note?: string;           // after the label in the list: "the Mac's default input"
  short?: string;          // on the closed box, when it's shorter than the label
}

/** One of a list, in an ink box with a chevron; the list opens under it with a tick on the one chosen, as a
 * Mac's pop-up button does. Arrows, Home and End move through it, Enter or Space chooses, Esc closes it.
 * `repick`: choosing the one shown says so too (for a value that's only shown, until it's chosen). */
export function Select<T extends string | number>({ label, value, options, onChange, placeholder = "", disabled, className,
  repick = false }: {
  label: string; value: T | null; options: Choice<T>[]; onChange: (v: T) => void; placeholder?: string;
  disabled?: boolean; className?: string; repick?: boolean;
}) {
  const [open, setOpen] = useState(false);
  const [atWas, setAt] = useState(0);                    // the option the keyboard (or the pointer) is on...
  const at = Math.max(0, Math.min(atWas, options.length - 1));      // ...of those there are now
  const id = useId();
  const box = useRef<HTMLDivElement>(null);
  const button = useRef<HTMLButtonElement>(null);
  const list = useRef<HTMLUListElement>(null);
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
        className={cx("flex h-8 w-full items-center justify-between gap-2 border border-ink pr-2 pl-2.5 text-left text-sm transition-colors",
          "disabled:cursor-not-allowed disabled:opacity-50", open ? "bg-accent-soft" : "bg-panel enabled:hover:bg-ink/[0.04]")}>
        <span className={cx("truncate", !current && "text-mute")}>{current ? current.short ?? current.label : placeholder}</span>
        <Icon name="chevron" className="size-3.5 shrink-0" />
      </button>
      {open && (
        <ul ref={list} id={id} role="listbox" aria-label={label} tabIndex={-1} onKeyDown={onListKey}
          aria-activedescendant={options.length ? `${id}-${at}` : undefined}
          className="absolute top-full left-0 z-30 max-h-64 w-max max-w-[min(26rem,80vw)] min-w-full overflow-y-auto border border-ink bg-panel py-1 shadow-[3px_3px_0_var(--ink)] outline-none">
          {options.map((o, i) => (
            <li key={String(o.value)} id={`${id}-${i}`} role="option" aria-selected={i === chosen}
              onPointerEnter={() => setAt(i)} onClick={() => pick(i)}
              className={cx("flex cursor-default items-start gap-1.5 py-1.5 pr-3 pl-2 text-sm", i === at && "bg-ink/[0.07]")}>
              <span className="w-4 shrink-0">{i === chosen && <Icon name="check" className="size-3.5 translate-y-0.5" />}</span>
              <span className={cx("min-w-0", i === chosen && "font-bold")}>
                {o.label}{o.note && <span className="font-normal text-mute"> <span className="text-faint">//</span> {o.note}</span>}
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
  return <div className={cx("text-[0.68rem] tracking-[0.18em] text-mute uppercase", className)}>{children}</div>;
}

/** Something to know: amber (orange) to look at, red (orange, filled) gone wrong, zinc (grey) just so. */
export function Callout({ tone = "amber", title, children, onDismiss }: {
  tone?: "amber" | "red" | "zinc"; title: ReactNode; children?: ReactNode; onDismiss?: () => void;
}) {
  const look = {
    amber: ["border-accent", "text-accent-ink", "border-accent"],
    red: ["border-accent", "bg-accent text-white", "border-accent"],
    zinc: ["border-dashed border-line-strong", "text-ink", "border-line-strong"],
  }[tone];
  return (
    <div className={cx("border bg-panel", look[0])}>
      <div className={cx("flex items-start gap-2.5 px-3 py-2 text-sm", look[1], !!children && cx("border-b border-dashed", look[2]))}>
        {tone !== "zinc" && <Icon name="alert" className="mt-0.5 size-4 shrink-0" />}
        <div className="min-w-0 flex-1 font-medium">{title}</div>
        {onDismiss && (
          <button type="button" onClick={onDismiss} aria-label="Dismiss" title="Dismiss"
            className="-my-0.5 grid size-5 shrink-0 place-items-center opacity-70 hover:opacity-100">
            <Icon name="close" className="size-3" />
          </button>
        )}
      </div>
      {children && <div className="px-3 py-3 text-sm">{children}</div>}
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
      <TitleBar title={title} className="shrink-0" aside={
        <button type="button" onClick={onClose} aria-label="Close" title="Close (Esc)"
          className="-mr-1 grid size-7 place-items-center text-mute transition-colors hover:text-accent-ink">
          <Icon name="close" className="size-3.5" />
        </button>
      } />
      <div className="min-h-0 flex-1 overflow-y-auto overscroll-contain p-4 sm:p-5">{children}</div>
      {footer && (
        <div className="flex shrink-0 flex-wrap items-center justify-end gap-x-4 gap-y-2 border-t border-ink px-4 py-3 sm:px-5">
          {footer}
        </div>
      )}
    </dialog>
  );
}

/** Asks before a rip is deleted, in a modal: the one place the page asks first. (Start again and the rest
 * don't: what they move to the Trash, Put Back brings back, and asking every time teaches clicking through.)
 * `ask(name, run)` opens it for the rip called `name`; Delete runs `run`, Cancel or Esc does nothing. */
export function useConfirmDelete() {
  const [asked, setAsked] = useState<{ name: string; run: () => void } | null>(null);
  const close = () => setAsked(null);
  const element = (
    <Modal open={asked !== null} onClose={close} title="Delete rip" footer={<>
      <Button variant="ghost" onClick={close}>Cancel</Button>
      <Button variant="danger" onClick={() => { const run = asked!.run; close(); run(); }}>Delete</Button>
    </>}>
      <p className="text-sm leading-relaxed">
        Delete <span className="font-medium">{asked?.name}</span>? The rip and its recording go to the Trash. Any files made
        stay where they are.
      </p>
    </Modal>
  );
  return { ask: (name: string, run: () => void) => setAsked({ name, run }), element };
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
  if (diff === null) return <span className="text-faint">unknown</span>;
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
