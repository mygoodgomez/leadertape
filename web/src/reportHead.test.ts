import { describe, expect, it } from "vitest";
import type { Report } from "./api";
import { reportMade, reportTitle } from "./reportHead";

describe("the report's head", () => {
  const release = (artist: string, album: string) => ({ artist, album }) as Report["releases"][number];

  it("is titled with the record, not its recording's file", () => {
    expect(reportTitle({ recording: "Side A.aif", releases: [release("Halden Ross", "Night Shift EP")] })).toBe("Halden Ross – Night Shift EP");
    expect(reportTitle({ recording: "Side A.aif", releases: [release("Halden Ross", "Night Shift EP"), release("Pale Circuit", "Chalk Lines")] }))
      .toBe("Halden Ross – Night Shift EP and 1 more");
    expect(reportTitle({ recording: "Side A.aif", releases: [] })).toBe("Side A.aif");
  });
  it("says what it was made from, and as what", () => {
    const made = (making: string, subfolders = false, as_recorded = false) => reportMade({ recording: "Side A.aif", making, subfolders, as_recorded });
    expect(made("MP3 (320 kbps)")).toBe("From “Side A.aif” // MP3 · 320 kbps");
    expect(made("AIFF (24-bit, the recording's rate) and MP3 (V0)", true, true))
      .toBe("From “Side A.aif” // AIFF · 24-bit · the recording's rate and MP3 · V0 // each format in its own folder // volume as recorded, with no gain");
  });
});
