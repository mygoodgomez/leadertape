import { expect, test } from "vitest";
import { when } from "./format";
import { ripLines, ripName } from "./names";

const created = "2026-12-03T18:40:00";
const rip = { title: null, album: null, artist: null, length: null, created, recorded: null };

test("a rip with a release is called by it, and one without by when it was recorded", () => {
  expect(ripName({ ...rip, title: "Artist – Album" })).toBe("Artist – Album");
  expect(ripName(rip)).toBe(when(created, true));
  expect(ripName({ ...rip, recorded: "2026-11-01T09:05:00" })).toBe(when("2026-11-01T09:05:00", true));
});

test("the album is over its artist, and neither is in the other's line", () => {
  expect(ripLines({ ...rip, title: "Artist – Album + 1 more", album: "Album + 1 more", artist: "Artist", length: 1546 }))
    .toEqual(["Album + 1 more", "Artist"]);
});

test.each([
  [1546, "26 min recorded"],
  [22.2, "22 s recorded"],
  [59.4, "59 s recorded"],
  [59.6, "1 min recorded"],              // never 60 s
])("with no album, how much was recorded: %d s is %s", (length, said) => {
  expect(ripLines({ ...rip, length })).toEqual([when(created, true), said]);
  expect(ripLines({ ...rip, title: "Artist", length })).toEqual(["Artist", said]);
});

test("while it's recording there's only when", () => {
  expect(ripLines(rip)).toEqual([when(created, true), null]);
});
