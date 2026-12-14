// What's happening anywhere (a recording, a rip ID'ing tracks or making files), the rips the sidebar lists and
// counts, and the rip on screen, asked of the server every few seconds while anything on the page shows it and the
// page can be seen: one request for the whole page.

import { useEffect, useState, useSyncExternalStore } from "react";
import { api, type Activity, type Job } from "./api";
import { daysAgo } from "./ui";

const EVERY_MS = 2000;

/** What's happening, and which rip `open` is the answer for (the rip on screen may have changed since). */
export type Now = Activity & { asked: string | null };

let latest: Now | null = null;
let watching: string | null = null;  // the rip on screen, whose changes made elsewhere its page follows
let at = 0;                      // when `latest` came (performance.now())
let timer: number | undefined;
let asking = 0;                  // the latest request: an earlier one's answer, coming later, is dropped
const listeners = new Set<() => void>();

async function poll() {
  window.clearTimeout(timer);
  const me = ++asking;
  try {
    const asked = watching;
    const got = await api.activity(asked);
    if (me !== asking) return;
    latest = { ...got, asked };
    at = performance.now();
    listeners.forEach((l) => l());
  } catch {
    if (me !== asking) return;                    // (offline: the banner says so)
  }
  if (listeners.size && shown()) timer = window.setTimeout(poll, EVERY_MS);
}

/** Whether the page can be seen. Hidden (a closed window of the Mac app, a tab in the background), nothing would
 * show what's asked for, so the asking every few seconds waits until it's shown again. */
const shown = () => document.visibilityState === "visible";
document.addEventListener("visibilitychange", () => {
  if (shown() && listeners.size) poll();
});

/** `f` every `ms` while the page can be seen (`shown`), and at once when it's shown again. Returns the stop. */
export function everyWhileShown(f: () => void, ms: number): () => void {
  const tick = () => { if (shown()) f(); };
  const t = window.setInterval(tick, ms);
  document.addEventListener("visibilitychange", tick);
  return () => {
    window.clearInterval(t);
    document.removeEventListener("visibilitychange", tick);
  };
}

function subscribe(l: () => void) {
  listeners.add(l);
  if (listeners.size === 1) poll();
  return () => {
    listeners.delete(l);
    if (!listeners.size) window.clearTimeout(timer);
  };
}

/** What's happening, refreshed every few seconds; null until it's first known. */
export function useActivity(): Now | null {
  return useSyncExternalStore(subscribe, () => latest);
}

/** The rip on screen (null: none), asked after with the rest from now on: at once, if anything's listening. */
export function watchRip(id: string | null) {
  if (id === watching) return;
  watching = id;
  if (listeners.size) poll();
}

/** Ask again now, after changing something the title bar or sidebar shows (a rip started, stopped or deleted). */
export const refreshActivity = poll;

/** The recording as the recorder's own stream tells it (/api/record/events, fresher than asking every few
 * seconds): its time counts on from here, so the title bar, a rip's header and its clock say the same. */
export function takeTold(take: NonNullable<Activity["take"]> & { mode: string | null }) {
  if (!latest || take.mode !== "record" || take.phase === "idle") return;
  latest = { ...latest, take: { job: take.job, phase: take.phase, seconds: take.seconds } };
  at = performance.now();
  listeners.forEach((l) => l());
}

/** Whether rip `id` is being recorded now, so its drawn record turns: not once "Stop" is pressed, while the
 * recording stops and saves. */
export function useTurning(id: string): boolean {
  const take = useActivity()?.take;
  return take?.phase === "recording" && take.job === id;
}

/** The recording's time, counted on between the server's answers. */
export function useTakeSeconds(activity: Activity | null): number | null {
  const recording = activity?.take?.phase === "recording";
  const [, tick] = useState(0);
  useEffect(() => {
    if (!recording) return;
    const t = window.setInterval(() => tick((n) => n + 1), 250);
    return () => window.clearInterval(t);
  }, [recording]);
  if (!activity?.take) return null;
  return activity.take.seconds + (recording ? (performance.now() - at) / 1000 : 0);
}

/** What a running rip is doing, in a few words: "ID'ing tracks", "Cleaning // 3 of 12", "Making files // 3 of 12"
 * (the track it's on, and how many there are). */
export function doing(job: Job): string {
  if (job.status === "analysing") return "ID'ing tracks";
  if (job.status !== "rendering") return "";
  const of = job.track && job.tracks ? ` // ${job.track} of ${job.tracks}` : "";
  return job.step === "clean" ? `Cleaning${of}` : `Making files${of}`;
}

/** A rip's name: "Artist – Album" once known, else when it was recorded: "Recording, Today at 21:06",
 * "Recording, Yesterday at 21:06", "Recording, 7 Dec at 21:06". (A recording brought in says when it was made;
 * a take made here, when its rip was started.) As `rip_name` in the server's notices.py. */
export function ripName(job: Pick<Job, "title" | "created" | "recorded">): string {
  if (job.title) return job.title;
  const d = new Date(job.recorded ?? job.created);
  const days = daysAgo(d);
  const day = days === 0 ? "Today" : days === 1 ? "Yesterday" : d.toLocaleDateString([], { day: "numeric", month: "short" });
  return `Recording, ${day} at ${d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
}
