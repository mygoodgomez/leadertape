// What's happening anywhere (a take recording, a rip finding tracks or making files) and the open rip, asked of
// the server every few seconds while anything on the page shows it: one request for the whole page.

import { useEffect, useState, useSyncExternalStore } from "react";
import { api, type Activity, type Job } from "./api";
import { openRip } from "./nav";

const EVERY_MS = 2000;

/** What's happening, and which rip `open` is the answer for (the open rip may have changed since). */
export type Now = Activity & { asked: string | null };

let latest: Now | null = null;
let at = 0;                      // when `latest` came (performance.now())
let timer: number | undefined;
let asking = 0;                  // the latest request: an earlier one's answer, coming later, is dropped
const listeners = new Set<() => void>();

async function poll() {
  window.clearTimeout(timer);
  const me = ++asking;
  try {
    const asked = openRip.get();
    const got = await api.activity(asked);
    if (me !== asking) return;
    latest = { ...got, asked };
    at = performance.now();
    listeners.forEach((l) => l());
  } catch {
    if (me !== asking) return;                    // (offline: the banner says so)
  }
  if (listeners.size) timer = window.setTimeout(poll, EVERY_MS);
}

function subscribe(l: () => void) {
  listeners.add(l);
  if (listeners.size === 1) poll();
  return () => {
    listeners.delete(l);
    if (!listeners.size) window.clearTimeout(timer);
  };
}

// A rip opened (or its tab closed): its name, now.
openRip.subscribe(() => listeners.size && poll());

/** What's happening, refreshed every few seconds; null until it's first known. */
export function useActivity(): Now | null {
  return useSyncExternalStore(subscribe, () => latest);
}

/** Ask again now, after changing something the menu bar shows (a rip started, stopped or deleted). */
export const refreshActivity = poll;

/** The take's time, counted on between the server's answers. */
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

/** What a running rip is doing, in a few words: "Finding tracks", "Cleaning 3 of 12", "Making AIFFs 3 of 12"
 * (the track it's on, and how many there are). */
export function doing(job: Job): string {
  if (job.status === "analysing") return "Finding tracks";
  if (job.status !== "rendering") return "";
  if (job.step === "archive") return "Keeping the FLAC";
  const of = job.track && job.tracks ? ` ${job.track} of ${job.tracks}` : "";
  return job.step === "clean" ? `Cleaning${of}` : `Making ${job.files_word}${of}`;
}

/** A rip's name: "Artist – Album" once known, else when it was started. */
export function ripName(job: Pick<Job, "title" | "created">): string {
  if (job.title) return job.title;
  const d = new Date(job.created);
  return `Rip of ${d.toLocaleDateString([], { day: "numeric", month: "short" })}, ${d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
}
