// Small building blocks shared by the screens.

import { useState, type ButtonHTMLAttributes, type ReactNode } from "react";
import type { Status } from "./api";

export function cx(...parts: (string | false | null | undefined)[]) {
  return parts.filter(Boolean).join(" ");
}

type Variant = "primary" | "secondary" | "ghost" | "danger";

export function Button({
  variant = "secondary",
  busy = false,
  className,
  children,
  ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; busy?: boolean }) {
  const styles: Record<Variant, string> = {
    primary: "bg-accent text-white hover:bg-accent-hover disabled:bg-zinc-300 dark:disabled:bg-zinc-700",
    secondary:
      "bg-white text-zinc-800 ring-1 ring-zinc-200 hover:bg-zinc-50 dark:bg-zinc-900 dark:text-zinc-100 dark:ring-zinc-800 dark:hover:bg-zinc-800",
    ghost: "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-900 dark:hover:text-zinc-100",
    danger: "text-red-600 hover:bg-red-50 dark:text-red-400 dark:hover:bg-red-950/50",
  };
  return (
    <button
      className={cx(
        "inline-flex h-9 items-center justify-center gap-2 rounded-lg px-3.5 text-sm font-medium transition-colors",
        "disabled:cursor-not-allowed disabled:opacity-60",
        styles[variant],
        className,
      )}
      disabled={busy || rest.disabled}
      {...rest}
    >
      {busy && <Spinner className="size-3.5" />}
      {children}
    </button>
  );
}

export function Spinner({ className = "size-4" }: { className?: string }) {
  return (
    <svg className={cx("animate-spin", className)} viewBox="0 0 16 16" fill="none" aria-hidden>
      <circle cx="8" cy="8" r="6.5" stroke="currentColor" strokeOpacity="0.2" strokeWidth="2" />
      <path d="M14.5 8A6.5 6.5 0 0 0 8 1.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
    </svg>
  );
}

const paths = {
  check: "M3.5 8.5l3 3 6-7",
  cross: "M4 4l8 8M12 4l-8 8",
  back: "M10 3L5 8l5 5",
  play: "M5 3.5v9l7.5-4.5z",
  pause: "M5 3.5v9M11 3.5v9",
  folder: "M2 4.5A1.5 1.5 0 0 1 3.5 3h3l1.5 1.5h4.5A1.5 1.5 0 0 1 14 6v5.5a1.5 1.5 0 0 1-1.5 1.5h-9A1.5 1.5 0 0 1 2 11.5z",
  upload: "M8 11V3M4.5 6.5L8 3l3.5 3.5M3 13h10",
  alert: "M8 5.5v3.5M8 11.5v.01M7.1 2.5L1.6 12a1 1 0 0 0 .9 1.5h11a1 1 0 0 0 .9-1.5L8.9 2.5a1 1 0 0 0-1.8 0z",
  external: "M9 3h4v4M13 3L7.5 8.5M11 9.5V13H3V5h3.5",
  dot: "M8 8h.01",
  close: "M4.5 4.5l7 7M11.5 4.5l-7 7",
  reset: "M2 8a6 6 0 1 0 6-6 6.5 6.5 0 0 0-4.5 1.8L2 5.3M2 2v3.3h3.3",
  note: "M6 11.5V3.5l7-1.5v8M6 11.5a2 2 0 1 1-4 0 2 2 0 0 1 4 0zM13 10a2 2 0 1 1-4 0 2 2 0 0 1 4 0z",
  text: "M3 4h10M3 8h10M3 12h6",
  image: "M2.5 3.5h11v9h-11zM2.5 10.5l3-3 3 3 2-2 3 3M10.5 6.5v.01",
} as const;

export function Icon({ name, className = "size-4" }: { name: keyof typeof paths; className?: string }) {
  const filled = name === "play";
  return (
    <svg className={className} viewBox="0 0 16 16" aria-hidden
      fill={filled ? "currentColor" : "none"} stroke="currentColor"
      strokeWidth={name === "dot" ? 4 : 1.6} strokeLinecap="round" strokeLinejoin="round">
      <path d={paths[name]} />
    </svg>
  );
}

/** A record, for a release without cover art. */
export function Disc({ className = "size-12" }: { className?: string }) {
  return (
    <div className={cx("grid place-items-center rounded-md bg-zinc-100 dark:bg-zinc-900", className)}>
      <svg viewBox="0 0 32 32" className="size-3/5 text-zinc-300 dark:text-zinc-700" aria-hidden>
        <circle cx="16" cy="16" r="15" fill="currentColor" />
        <circle cx="16" cy="16" r="10" fill="none" stroke="white" strokeOpacity="0.25" />
        <circle cx="16" cy="16" r="3.5" className="fill-zinc-100 dark:fill-zinc-900" />
      </svg>
    </div>
  );
}

export function Cover({ url, className = "size-12" }: { url: string | null; className?: string }) {
  const [failed, setFailed] = useState<string | null>(null);
  if (!url || failed === url) return <Disc className={className} />;
  return <img src={url} alt="" onError={() => setFailed(url)}
    className={cx("rounded-md bg-zinc-100 object-cover ring-1 ring-black/5 dark:bg-zinc-900 dark:ring-white/10", className)} />;
}

const statusLook: Record<Status, [string, string]> = {
  queued: ["Waiting", "bg-zinc-100 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400"],
  analysing: ["Finding tracks", "bg-accent-soft text-accent dark:bg-accent/15 dark:text-blue-300"],
  review: ["Ready to review", "bg-zinc-900 text-white dark:bg-zinc-100 dark:text-zinc-900"],
  rendering: ["Making MP3s", "bg-accent-soft text-accent dark:bg-accent/15 dark:text-blue-300"],
  done: ["Done", "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"],
  failed: ["Failed", "bg-red-50 text-red-700 dark:bg-red-950/60 dark:text-red-300"],
  cancelled: ["Stopped", "bg-zinc-100 text-zinc-600 dark:bg-zinc-900 dark:text-zinc-400"],
  interrupted: ["Interrupted", "bg-amber-50 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"],
};

export function StatusChip({ status }: { status: Status }) {
  const [label, look] = statusLook[status];
  return (
    <span className={cx("inline-flex h-6 shrink-0 items-center gap-1.5 rounded-full px-2.5 text-xs font-medium", look)}>
      {(status === "analysing" || status === "rendering") && <Spinner className="size-3" />}
      {label}
    </span>
  );
}

export function Segmented<T extends string>({
  value,
  options,
  onChange,
  label,
  small = false,
}: {
  value: T;
  options: { value: T; label: string; hint?: string; disabled?: string }[];   // hint: what it is; disabled: why not. On hover
  onChange: (v: T) => void;
  label: string;
  small?: boolean;
}) {
  return (
    <div role="radiogroup" aria-label={label}
      className="inline-flex rounded-lg bg-zinc-100 p-0.5 dark:bg-zinc-900">
      {options.map((o) => (
        <button key={o.value} type="button" role="radio" aria-checked={value === o.value}
          disabled={!!o.disabled} title={o.disabled ?? o.hint}
          onClick={() => onChange(o.value)}
          className={cx(
            "rounded-md transition-colors", small ? "h-7 px-2.5 text-xs" : "h-8 px-3 text-sm",
            value === o.value
              ? "bg-white font-medium text-zinc-900 shadow-sm dark:bg-zinc-700 dark:text-white"
              : o.disabled ? "cursor-not-allowed text-zinc-400 dark:text-zinc-600"
              : "text-zinc-600 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100",
          )}>
          {o.label}
        </button>
      ))}
    </div>
  );
}

export function Switch({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label: string }) {
  return (
    <button type="button" role="switch" aria-checked={checked} aria-label={label} onClick={() => onChange(!checked)}
      className={cx("relative h-6 w-10 shrink-0 rounded-full transition-colors",
        checked ? "bg-accent" : "bg-zinc-200 dark:bg-zinc-700")}>
      <span className={cx("absolute top-0.5 left-0.5 size-5 rounded-full bg-white shadow transition-transform",
        checked && "translate-x-4")} />
    </button>
  );
}

/** A label with a dotted underline whose explanation shows on hover. */
export function Tip({ tip, children, className }: { tip?: string; children: ReactNode; className?: string }) {
  if (!tip) return <span className={className}>{children}</span>;
  return (
    <span title={tip} className={cx("cursor-help underline decoration-zinc-300 decoration-dotted underline-offset-4 dark:decoration-zinc-600", className)}>
      {children}
    </span>
  );
}

export function Section({ title, aside, children, className }: {
  title?: ReactNode; aside?: ReactNode; children: ReactNode; className?: string;
}) {
  return (
    <section className={cx("mt-10", className)}>
      {(title || aside) && (
        <div className="mb-3 flex items-baseline justify-between gap-4">
          {title && <h2 className="text-sm font-medium text-zinc-500 dark:text-zinc-400">{title}</h2>}
          {aside}
        </div>
      )}
      {children}
    </section>
  );
}

export function Callout({ tone = "amber", title, children }: { tone?: "amber" | "red" | "zinc"; title: ReactNode; children?: ReactNode }) {
  const look = {
    amber: "bg-amber-50 text-amber-900 ring-amber-200/70 dark:bg-amber-950/40 dark:text-amber-100 dark:ring-amber-900/60",
    red: "bg-red-50 text-red-900 ring-red-200/70 dark:bg-red-950/40 dark:text-red-100 dark:ring-red-900/60",
    zinc: "bg-zinc-50 text-zinc-800 ring-zinc-200 dark:bg-zinc-900 dark:text-zinc-200 dark:ring-zinc-800",
  }[tone];
  return (
    <div className={cx("rounded-xl p-4 ring-1", look)}>
      <div className="flex items-start gap-2.5">
        {tone !== "zinc" && <Icon name="alert" className="mt-0.5 size-4 shrink-0 opacity-80" />}
        <div className="min-w-0 flex-1">
          <div className="text-sm font-medium">{title}</div>
          {children && <div className="mt-2 text-sm opacity-90">{children}</div>}
        </div>
      </div>
    </div>
  );
}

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

export function when(iso: string): string {
  const d = new Date(iso);
  const today = new Date();
  const days = Math.round((new Date(today.toDateString()).getTime() - new Date(d.toDateString()).getTime()) / 864e5);
  const time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  if (days === 0) return `Today, ${time}`;
  if (days === 1) return `Yesterday, ${time}`;
  return d.toLocaleDateString([], { day: "numeric", month: "short", year: d.getFullYear() === today.getFullYear() ? undefined : "numeric" });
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
