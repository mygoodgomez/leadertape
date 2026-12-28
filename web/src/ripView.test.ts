import { expect, test } from "vitest";
import type { Job } from "./api";
import { ripView, streaming } from "./ripView";

type At = Pick<Job, "status" | "stage" | "made_seen">;
const at = (status: Job["status"], stage: Job["stage"] = "analyse", made_seen = false): At => ({ status, stage, made_seen });

test.each<[string, At, string]>([
  ["waiting for its recording", at("new"), "before"],
  ["recording", at("recording"), "before"],
  ["recorded", at("recorded"), "before"],
  ["waiting its turn to be ID'd", at("queued"), "iding"],
  ["being ID'd", at("analysing"), "iding"],
  ["ID'ing it was stopped", at("cancelled"), "before"],
  ["ID'ing it failed", at("failed"), "before"],
  ["ready to review", at("review"), "review"],
  ["waiting its turn to be made", at("queued", "render"), "files"],
  ["its files being made", at("rendering", "render"), "files"],
  ["making them was stopped", at("cancelled", "render"), "files"],
  ["making them was cut short", at("interrupted", "render"), "files"],
  ["its files made", at("done", "render"), "files"],
  ["its files made, and seen", at("done", "render", true), "review"],
])("a rip %s: %o opens to %s", (_, job, view) => {
  expect(ripView(job, null)).toBe(view);
});

test("after a make, the files or the review, as was last chosen", () => {
  for (const job of [at("done", "render"), at("done", "render", true), at("failed", "render"), at("cancelled", "render")]) {
    expect(ripView(job, "review")).toBe("review");
    expect(ripView(job, "files")).toBe("files");
  }
});

test("what was chosen before says nothing of a rip that's running, or has no tracks yet", () => {
  expect(ripView(at("rendering", "render"), "review")).toBe("files");
  expect(ripView(at("analysing"), "review")).toBe("iding");
  expect(ripView(at("recorded"), "review")).toBe("before");
  expect(ripView(at("review"), "files")).toBe("review");
});

test("a rip says what it's doing while it runs or records", () => {
  expect((["recording", "queued", "analysing", "rendering"] as const).map((s) => streaming(at(s)))).toEqual([true, true, true, true]);
  expect((["new", "recorded", "review", "done", "failed"] as const).some((s) => streaming(at(s)))).toBe(false);
});
