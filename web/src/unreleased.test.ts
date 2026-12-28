import { describe, expect, test } from "vitest";
import { asTyped, countSaid, lookedUp, notReleased, withCount } from "./unreleased";

const LIST = "TEST Artist – TEST Dubplate\nA1 One 3:00\nB1 Two 3:10";

describe("a record that isn't released", () => {
  test("is told by its line, with a count or none", () => {
    expect(notReleased("Lookup: none")).toEqual({ count: null });
    expect(notReleased("Lookup: none\nCount: 4\n")).toEqual({ count: 4 });
    expect(notReleased("count: 12\n\nlook up: no")).toEqual({ count: 12 });
  });
  test("and by nothing else in the box, or it's shown as it's typed", () => {
    for (const text of ["", "Count: 4", "Lookup: none\nArtist: TEST Artist", `Lookup: none\n${LIST}`, "Lookup: yes", "Lookup: none\nCount: four", "burial untrue"]) {
      expect(notReleased(text)).toBeNull();
    }
  });
  test("another count takes the place of the one there was, and nothing else's", () => {
    expect(withCount("Lookup: none", 4)).toBe("Lookup: none\nCount: 4");
    expect(withCount("Lookup: none\nCount: 4\n", 5)).toBe("Lookup: none\nCount: 5");
    expect(withCount("Lookup: none\nCount: 4\n", null)).toBe("Lookup: none");
    expect(withCount("Artist: TEST Artist\nCount: 4\nLookup: none\n", 2)).toBe("Artist: TEST Artist\nLookup: none\nCount: 2");
  });
  test("what's said of the count", () => {
    expect([countSaid(null), countSaid(1), countSaid(4)]).toEqual(["Left empty, ID tracks works out how many tracks there are from the gaps.",
      "ID tracks looks for 1 track.", "ID tracks looks for 4 tracks."]);
  });
});

test("a typed list used as it is, and looked up after all", () => {
  expect(asTyped(LIST)).toBe("TEST Artist – TEST Dubplate\nLookup: none\nA1 One 3:00\nB1 Two 3:10");
  expect(asTyped(asTyped(LIST))).toBe(asTyped(LIST));
  expect(lookedUp(asTyped(LIST))).toBe(LIST);
});
