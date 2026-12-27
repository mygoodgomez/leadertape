import { expect, test } from "vitest";
import type { Job } from "./api";
import { ripSteps } from "./steps";

const rip = { status: "recorded", stage: "analyse", tracklist: "1. First", recorded_here: true, files_word: "MP3s" } as const;
/** The steps in a line: a tick after each that's done, a square before the one it's on. */
const line = (job: Partial<Job>, reviewing = false) => ripSteps({ ...rip, ...job }, reviewing)
  .map((s) => (s.state === "done" ? `${s.label} ✓` : s.state === "now" ? `■ ${s.label}` : s.label)).join(" → ");

test.each<[string, Partial<Job>, string]>([
  ["recording, nothing known yet", { status: "recording", tracklist: null },
    "■ Recording → Release info → ID tracks → Review → Make MP3s"],
  ["recording, its release info given already", { status: "recording" },
    "■ Recording → Release info ✓ → ID tracks → Review → Make MP3s"],
  ["recorded, asking what it was", { tracklist: null },
    "Recording ✓ → ■ Release info → ID tracks → Review → Make MP3s"],
  ["recorded, ready to ID", {}, "Recording ✓ → Release info ✓ → ■ ID tracks → Review → Make MP3s"],
  ["ID'ing", { status: "analysing" }, "Recording ✓ → Release info ✓ → ■ ID tracks → Review → Make MP3s"],
  ["ID'ing failed", { status: "failed" }, "Recording ✓ → Release info ✓ → ■ ID tracks → Review → Make MP3s"],
  ["in review", { status: "review" }, "Recording ✓ → Release info ✓ → ID tracks ✓ → ■ Review → Make MP3s"],
  ["waiting to be made", { status: "queued", stage: "render" },
    "Recording ✓ → Release info ✓ → ID tracks ✓ → Review ✓ → ■ Make MP3s"],
  ["a make stopped", { status: "cancelled", stage: "render" },
    "Recording ✓ → Release info ✓ → ID tracks ✓ → Review ✓ → ■ Make MP3s"],
  ["done", { status: "done", stage: "render" }, "Recording ✓ → Release info ✓ → ID tracks ✓ → Review ✓ → Make MP3s ✓"],
])("%s", (_, job, steps) => {
  expect(line(job)).toBe(steps);
});

test("a rip made from a file has no Recording, and the last step is in the rip's own word", () => {
  expect(line({ recorded_here: false, status: "review", files_word: "AIFFs" }))
    .toBe("Release info ✓ → ID tracks ✓ → ■ Review → Make AIFFs");
});

test("a rip whose files are made, open in its review again, is on Review", () => {
  for (const status of ["done", "failed"] as const)
    expect(line({ status, stage: "render" }, true)).toBe("Recording ✓ → Release info ✓ → ID tracks ✓ → ■ Review → Make MP3s");
});
