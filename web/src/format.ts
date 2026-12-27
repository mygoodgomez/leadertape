// How the page writes times, lengths, sizes, days, numbers and paths.

import { host } from "./host";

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

/** The folder a path is in: "/Users/…/Raw Recordings". */
export function folderOf(path: string): string {
  return path.slice(0, path.lastIndexOf("/")) || "/";
}

/** A path as `pathText` writes it, in two: the folders on the way, with a "›" after them, and the last part. */
export function pathParts(path: string, home: string | null = host.home): [string, string] {
  const parts = pathText(path, home).split(" › ");
  return [parts.slice(0, -1).map((p) => `${p} › `).join(""), parts.at(-1)!];
}

export function duration(seconds: number): string {
  const s = Math.round(seconds);
  const h = Math.floor(s / 3600);
  const m = Math.floor((s % 3600) / 60);
  const ss = String(s % 60).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}

export function clock(t: number, digits = 0) {
  const m = Math.floor(t / 60);
  const s = t - m * 60;
  const ss = digits ? s.toFixed(digits).padStart(3 + digits, "0") : String(Math.floor(s)).padStart(2, "0");
  return `${m}:${ss}`;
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
