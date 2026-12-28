import { describe, expect, test } from "vitest";
import { foundFrom, splitsSaid } from "./splits";

describe("the splits set while recording", () => {
  test("how many there are, and when the last was set", () => {
    expect(splitsSaid([])).toBe("To help ID tracks, set a split as each track starts.");
    expect(splitsSaid([14.2])).toBe("1 split set, at 0:14");
    expect(splitsSaid([14.2, 211.9, 3725])).toBe("3 splits set, the last at 1:02:05");
  });
  test("how the tracks were found: only those that led to one count", () => {
    const tracks = (...splits: (number | null)[]) => splits.map((split) => ({ split }));
    expect(foundFrom(tracks(null, null))).toBe("Found from the gaps");
    expect(foundFrom(tracks(null, 211.9))).toBe("Found from the gaps and your split");
    expect(foundFrom(tracks(14.2, 211.9, null, 400))).toBe("Found from the gaps and your 3 splits");
  });
});
