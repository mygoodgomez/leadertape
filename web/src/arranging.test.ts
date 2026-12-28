import { expect, test } from "vitest";
import type { JoinedTrack, PlanTrack } from "./api";
import { commandsAt, follow, joining, splitsAt } from "./arranging";

const track = (index: number, called: string, starts_at: number, ends_at: number, more: Partial<PlanTrack> = {}) =>
  ({ index, id: called, called, position: called, number: index + 1, starts_at, ends_at, make: true, joined: [], can_join: false,
     split_off: false, extra: false, ...more }) as unknown as PlanTrack;
const part = (called: string) => ({ id: called, called, position: called, number: 2, title: called, length: 60 }) as JoinedTrack;

const SIDE = [track(0, "A1", 0, 100, { can_join: true }), track(1, "A2", 104, 200), track(2, "B1", 230, 300)];
const words = (tracks: PlanTrack[], t: number) => commandsAt(tracks, t).map((c) => c.words);

test("the menu is about the track that was clicked, and says the place by its time", () => {
  expect(words(SIDE, 65.4)).toEqual(["Split A1 at 1:05", "Join A1 with A2", "Don't make A1"]);
  expect(commandsAt(SIDE, 65.4).map((c) => c.icon)).toEqual(["split", "join", "cross"]);
  expect(words(SIDE, 150)).toEqual(["Split A2 at 2:30", "Don't make A2"]);        // (B1's on the other side)
  expect(words([track(0, "A1", 0, 100, { make: false })], 50)).toEqual(["Split A1 at 0:50", "Make A1"]);
});

test("between two tracks there's nothing to do, and too near a track's end it can't be split", () => {
  expect(words(SIDE, 102)).toEqual([]);
  expect(words(SIDE, 99.5)).toEqual(["Join A1 with A2", "Don't make A1"]);
  expect([0.9, 1, 99, 99.1].map((t) => splitsAt(SIDE[0], t))).toEqual([false, true, true, false]);
});

test("a joined track is separated in place of being joined again", () => {
  const joined = [track(0, "A1", 0, 200, { can_join: true, joined: [part("A2")] }), track(1, "A3", 204, 290)];
  expect(joining(joined, 0).map((c) => c.words)).toEqual(["Separate A2 again"]);
  expect(joining(joined, 0)[0]).toMatchObject({ command: { does: "separate", id: "A2" }, icon: "split" });
  expect(words(joined, 150)).toEqual(["Split A1 at 2:30", "Separate A2 again", "Don't make A1"]);
});

test("what was split off a joined track can be joined to it again", () => {
  const split = [track(0, "A1", 0, 150, { can_join: true, joined: [part("A2")] }), track(1, "A3", 150, 200, { split_off: true, extra: true })];
  expect(joining(split, 0).map((c) => c.words)).toEqual(["Join with A3", "Separate A2 again"]);
});

test("a track is followed to its place in the new list, or to the one it's joined to", () => {
  const split = [SIDE[0], track(1, "A1b", 50, 100), track(2, "A2", 104, 200), track(3, "B1", 230, 300)];
  expect([0, 1, 2].map((i) => follow(SIDE, split, i))).toEqual([0, 2, 3]);
  expect(follow(split, SIDE, 1)).toBe(null);                                       // (it was put back)
  const joined = [track(0, "A1", 0, 200, { joined: [part("A2")] }), track(1, "B1", 230, 300)];
  expect([0, 1, 2].map((i) => follow(SIDE, joined, i))).toEqual([0, 0, 1]);
});
