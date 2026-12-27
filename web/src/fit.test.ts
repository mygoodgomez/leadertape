import { describe, expect, it } from "vitest";
import type { FitCheck } from "./api";
import { fitSaid } from "./fit";

const FIT: FitCheck = { link: "https://example.com/7", state: "misfit", says: "It lists 2 tracks. FER004, which fits, lists 4.", name: "FER007",
  tracks: 2, other: "https://example.com/4", other_name: "FER004", hold: true, speed: false };

describe("does the release fit the recording?", () => {
  it("says so with a sign for each answer", () => {
    expect(fitSaid({ ...FIT, state: "fits", says: "All 4 of its tracks end at a gap in the music." }))
      .toEqual({ sign: "right", title: "This fits your recording", why: "All 4 of its tracks end at a gap in the music.", keep: null, use: null });
    expect(fitSaid(FIT)).toEqual({ sign: "look", title: "This doesn't fit your recording", why: FIT.says, keep: "Keep FER007", use: "Use FER004 instead" });
    expect(fitSaid({ ...FIT, state: "unknown", says: "It has no track lengths." }))
      .toMatchObject({ sign: "unknown", title: "This can't be checked", keep: null, use: null });
  });
  it("offers another only when there's one, by its number or without", () => {
    expect(fitSaid({ ...FIT, other: "", other_name: "" }).use).toBeNull();
    expect(fitSaid({ ...FIT, other_name: "" }).use).toBe("Use another pressing instead");
    expect(fitSaid({ ...FIT, name: "" }).keep).toBe("Keep this one");
  });
  it("has its own words for a side at the wrong speed", () => {
    expect(fitSaid({ ...FIT, speed: true, other: "" })).toMatchObject({ sign: "look", title: "Part of the recording may be at the wrong speed" });
  });
  it("says quietly that one was kept", () => {
    expect(fitSaid({ ...FIT, state: "kept" })).toMatchObject({ sign: null, why: "You kept FER007. It lists 2 tracks.", keep: null, use: null });
    expect(fitSaid({ ...FIT, state: "kept", name: "", tracks: 1 }).why).toBe("You kept this one. It lists 1 track.");
    expect(fitSaid({ ...FIT, state: "kept", name: "", tracks: 0 }).why).toBe("You kept this one.");       // (kept in 1.3.0)
  });
});
