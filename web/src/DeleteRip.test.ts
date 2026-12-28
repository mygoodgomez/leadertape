import { expect, test } from "vitest";
import { whatGoes } from "./DeleteRip";
import type { Job } from "./api";

test("a rip's recordings go to the Trash if Leadertape wrote them", () => {
  const goes = (...ours: boolean[]) => whatGoes({ recordings: ours.map((o) => ({ ours: o })) as Job["recordings"] });
  expect(goes()).toBe("The rip goes to the Trash.");
  expect([goes(true), goes(true, true)]).toEqual(["The rip and its recording go to the Trash.", "The rip and its recordings go to the Trash."]);
  expect([goes(false), goes(false, false)]).toEqual(["The rip goes to the Trash. Your recording stays where it is.", "The rip goes to the Trash. Your recordings stay where they are."]);
  expect(goes(true, false)).toBe("The rip and the recording Leadertape made go to the Trash. Your own recording stays where it is.");
});
