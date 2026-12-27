import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import type { Job } from "./api";
import { facts, finding, onTab, step } from "./ripList";

const job = (j: Partial<Job>): Job => ({
  id: "x", created: "2026-12-19T18:40:00", recorded: null, status: "done", stage: "render", title: null, artist: null, album: null,
  labels: "", tracks: 4, to_check: 0, track: null, tracklist: "tracklist.txt", take_problem: null, files_word: "MP3s", ...j,
}) as Job;
const rip = (artist: string, album: string, more: Partial<Job> = {}) => job({ id: album, artist, album, title: `${artist} – ${album}`, ...more });
const ids = (jobs: Job[]) => jobs.map((j) => j.id);

describe("the tabs", () => {
  const jobs = (["new", "recording", "recorded", "queued", "analysing", "review", "rendering", "done", "failed", "cancelled", "interrupted"] as const)
    .map((status) => job({ id: status, status }));
  it("has every rip, those waiting on you, and those made", () => {
    expect(onTab(jobs, "all")).toEqual(jobs);
    expect(ids(onTab(jobs, "review"))).toEqual(["recorded", "review"]);         // not one that failed or was stopped
    expect(ids(onTab(jobs, "made"))).toEqual(["done"]);
  });
});

describe("finding a rip", () => {
  const jobs = [rip("Björk", "Début"), rip("Halden Ross", "Night Shift EP", { labels: "Tarn Records" }), job({ id: "none", status: "recorded" })];
  it("looks in the artist, the album and the label, whatever the accents and capitals", () => {
    expect(ids(finding(jobs, "bjork"))).toEqual(["Début"]);
    expect(ids(finding(jobs, "DEBUT"))).toEqual(["Début"]);
    expect(ids(finding(jobs, "tarn"))).toEqual(["Night Shift EP"]);
    expect(ids(finding(jobs, "shift halden"))).toEqual(["Night Shift EP"]);     // every word, in any order
    expect(finding(jobs, "shift bjork")).toEqual([]);
    expect(finding(jobs, "zzz")).toEqual([]);
  });
  it("has them all with nothing to look for", () => {
    expect(finding(jobs, "  ")).toEqual(jobs);
  });
});

describe("what to do next", () => {
  const next = (j: Partial<Job>) => step(job(j));
  it("is said by what the rip needs", () => {
    expect(next({ status: "review" })).toEqual({ label: "Review", does: null });
    expect(next({ status: "recorded", tracklist: null })).toEqual({ label: "Add release info", does: null });
    expect(next({ status: "recorded" })).toEqual({ label: "ID tracks", does: "id" });
    expect(next({ status: "recorded", take_problem: "It stopped." })).toEqual({ label: "Check the recording", does: null });
    expect(next({ status: "failed" })).toEqual({ label: "Try again", does: "again" });
    expect(next({ status: "interrupted" })).toEqual({ label: "Carry on", does: "again" });
  });
  it("of a make that was stopped is the rest, if there's any made", () => {
    expect(next({ status: "cancelled", track: 3 })?.label).toBe("Make the rest");
    expect(next({ status: "cancelled", track: 1 })?.label).toBe("Make MP3s");
    expect(next({ status: "cancelled", stage: "analyse" })?.label).toBe("Try again");
  });
  it("is nothing for one that's done, or working by itself", () => {
    for (const status of ["done", "recording", "queued", "analysing", "rendering", "new"] as const) expect(next({ status })).toBeNull();
  });
});

describe("what's said under its name", () => {
  beforeEach(() => { vi.useFakeTimers({ now: new Date("2026-12-20T09:00:00") }); });
  afterEach(() => { vi.useRealTimers(); });
  const said = (j: Partial<Job>) => facts(job(j)).map((f) => (f.strong ? `*${f.text}*` : f.text));
  it("is its tracks, and what's to check or when it's from", () => {
    expect(said({ status: "review", to_check: 2 })).toEqual(["4 tracks", "*2 to check*"]);
    expect(said({ status: "review", tracks: 1 })).toEqual(["1 track"]);
    expect(said({ status: "done" })).toEqual(["4 tracks", "Yesterday"]);
    expect(said({ status: "done", created: "2026-12-20T08:00:00" })).toEqual(["4 tracks", "Today"]);
    expect(said({ status: "done", created: "2025-12-14T08:00:00" })[1]).toMatch(/14.*2025|2025.*14/);
  });
  it("is nothing for one that's failed or needs something, but how its take went wrong", () => {
    expect(said({ status: "failed" })).toEqual([]);
    expect(said({ status: "recorded" })).toEqual([]);
    expect(said({ status: "recorded", take_problem: "It stopped." })).toEqual(["*It stopped.*"]);
  });
});
