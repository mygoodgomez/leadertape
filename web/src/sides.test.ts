import { describe, expect, test } from "vitest";
import shared from "../../tests/fixtures/sides.json";
import { into, played, playing, said, sideNow, sideOf, sidesOf, type Heard, type Side } from "./sides";

const track = (position: string, title: string, time = "") => ({ position, title, time });
const EP = sidesOf([track("A1", "Tannoy", "5:48"), track("A2", "Long Way Round", "6:21"),
  track("B1", "Quiet Hours", "6:02"), track("B2", "Night Shift", "5:14")])!;         // A: 12:09, B: 11:16
const drop = (at: number, starts: number[], until: number | null, ended = false) => ({ at, starts, until, ended });
const heard = (state: Heard["state"], seconds: number, drops: Heard["drops"], locked = false): Heard => ({ state, seconds, drops, locked });
const words = (h: Heard, sides: Parameters<typeof said>[1] = EP) => { const s = said(h, sides); return [s.words, s.track + s.line]; };

test("a side is in the position", () => {
  expect(["A1", "B2", "b", "AA1", "C 1", "A1a"].map(sideOf)).toEqual(["A", "B", "B", "AA", "C", "A"]);
  expect(["1", "", "CD1-3", "Side", "7"].map(sideOf)).toEqual(["", "", "", "", ""]);
});

test("a release's sides, and how long each is", () => {
  expect(EP.map((s) => [s.name, s.seconds, s.tracks.map((t) => t.at)])).toEqual([["A", 729, [0, 348]], ["B", 676, [0, 362]]]);
  expect(sidesOf([track("A1", "One", "5:00"), track("A2", "Two"), track("B1", "Three", "1:00:00")])!.map((s) => s.seconds)).toEqual([null, 3600]);
  expect(sidesOf([track("A1", "One"), track("2", "Two")])).toBeNull();
  expect(sidesOf([])).toBeNull();
  // (When a mix's track starts isn't how long it is.)
  const mix = [{ ...track("A1", "One"), starts: "0:00" }, { ...track("A2", "Two"), starts: "5:48" }];
  expect(sidesOf(mix)!.map((s) => s.seconds)).toEqual([null]);
});

describe("which side", () => {
  const side = (drops: Heard["drops"], sides: Side[] | null = EP) => { const s = sideNow(drops, sides); return [s.side, s.heard]; };
  test("the next, once the needle's dropped after most of one", () => {
    expect(side([])).toEqual([0, false]);
    expect(side([drop(3, [8], 737)])).toEqual([0, true]);
    expect(side([drop(3, [8], 737), drop(760, [], null)])).toEqual([1, false]);
    expect(side([drop(3, [8], 737), drop(760, [765], 800)])).toEqual([1, false]);
  });
  test("the same, for a needle lifted and put back a minute in", () => {
    expect(side([drop(3, [8], 68), drop(75, [80], 100)])).toEqual([0, false]);
    expect(side([drop(3, [8], 68), drop(75, [80], 100)], null)).toEqual([0, false]);
    expect(side([drop(3, [8], 68), drop(75, [80], 740)])).toEqual([0, true]);
  });
  test("a side that got to its run-out is heard, however short it was", () => {
    expect(side([drop(3, [8], 210, true), drop(240, [], null)], null)).toEqual([1, false]);
    expect(side([drop(3, [8], 210), drop(240, [], null)], null)).toEqual([0, false]);
    expect(side([drop(3, [8], 320), drop(340, [], null)], null)).toEqual([1, false]);          // over five minutes of music
  });
  test("a needle dropped with no music is no side", () => {
    expect(side([drop(3, [], null), drop(20, [], null), drop(40, [45], 800), drop(810, [], null), drop(820, [], null)])).toEqual([1, false]);
  });
});

describe("how far into the side", () => {
  const A = EP[0];
  test("from its first music, put right by the gaps near a track's start", () => {
    expect(into(A, [drop(3, [], null)], 5)).toBeNull();
    expect(into(A, [drop(3, [8], 108)], 108)).toBe(100);
    expect(into(A, [drop(3, [8, 366], 400)], 400)).toBe(348 + 34);            // 10 s late: a longer gap, or a slow turntable
    expect(into(A, [drop(3, [8, 340], 400)], 400)).toBe(348 + 60);            // and early
  });
  test("a quiet passage that sounds like a gap doesn't move it", () => {
    expect(into(A, [drop(3, [8, 188], 200)], 200)).toBe(192);
    expect(into(A, [drop(3, [8, 366, 376], 400)], 400)).toBe(382);            // nor a second gap just after a track's start
  });
  test("a needle put back is at the start of the track it was lifted from", () => {
    expect(into(A, [drop(3, [8], 68), drop(75, [80], 100)], 100)).toBe(20);
    expect(into(A, [drop(3, [8, 356], 456), drop(475, [480], 500)], 500)).toBe(368);
    expect(into(A, [drop(3, [8, 356], 456), drop(475, [], null)], 478)).toBe(348);
  });
  test("not without every track's length", () => {
    expect(into(sidesOf([track("A1", "One")])![0], [drop(3, [8], 108)], 108)).toBeNull();
  });
});

describe("what it says", () => {
  const A = drop(3, [8, 358], 740), overB = [{ ...A, ended: true }, drop(790, [795, 1160], 1475, true)];
  test("a record with release info, from the first needle drop to the last side's end", () => {
    expect(words(heard("waiting", 2, []))).toEqual(["Drop the needle", "On the smooth edge, before the music starts."]);
    expect(words(heard("lead_in", 5, [drop(3, [], null)]))).toEqual(["Lead-in", "The music's about to start."]);
    expect(words(heard("playing", 9, [drop(3, [], null)]))).toEqual(["Playing", "A1 Tannoy, about 12 min left on side A"]);
    expect(words(heard("playing", 517, [drop(3, [8, 358], 517)]))).toEqual(["Playing", "A2 Long Way Round, about 4 min left on side A"]);
    expect(words(heard("between", 355, [drop(3, [8], 352)]))).toEqual(["Between tracks", "A2 Long Way Round, about 6 min left on side A"]);
    expect(words(heard("playing", 720, [drop(3, [8, 358], 720)]))).toEqual(["Playing", "A2 Long Way Round, less than a minute left on side A"]);
    expect(words(heard("between", 745, [A]))).toEqual(["Run-out", "That was the last track on side A."]);
    expect(words(heard("run_out", 760, [{ ...A, ended: true }]))).toEqual(["Side A has ended", "Flip the record. It keeps recording, so there's nothing to press."]);
    expect(words(heard("needle_up", 770, [{ ...A, ended: true }]))).toEqual(["Needle's up", "Drop it on side B."]);
    expect(words(heard("lead_in", 792, [A, drop(790, [], null)]))).toEqual(["Lead-in", "The music's about to start."]);
    expect(words(heard("playing", 850, [A, drop(790, [795], 850)]))).toEqual(["Playing", "B1 Quiet Hours, about 10 min left on side B"]);
    for (const state of ["run_out", "needle_up"] as const) {
      expect(words(heard(state, 1500, overB))).toEqual(["Side B has ended", "That's the whole record. Press “Stop”."]);
    }
  });

  test("the panel turns over once a side's over, and its strip is the next side's", () => {
    const look = (h: Heard) => { const s = said(h, EP); return [s.turned, s.sign, s.over, s.strip!.next, s.strip!.side.name, s.strip!.state]; };
    expect(look(heard("playing", 517, [drop(3, [8, 358], 517)]))).toEqual([false, "live", false, false, "A", "playing"]);
    expect(look(heard("run_out", 760, [{ ...A, ended: true }]))).toEqual([true, "flip", false, true, "B", "ahead"]);
    expect(look(heard("needle_up", 770, [{ ...A, ended: true }]))).toEqual([true, "flip", false, true, "B", "ahead"]);
    expect(look(heard("lead_in", 792, [A, drop(790, [], null)]))).toEqual([false, "live", false, false, "B", "ahead"]);
    expect(look(heard("run_out", 1500, overB))).toEqual([true, "done", true, false, "B", "over"]);
  });

  test("a second record is put on, not flipped", () => {
    const LP = sidesOf(["A", "B", "C", "D"].map((s) => track(s, `Side ${s}`, "10:00")))!;
    const two = [drop(0, [5], 605, true), drop(620, [625], 1225, true)];
    expect(words(heard("run_out", 1250, two), LP)).toEqual(["Side B has ended", "Put side C on. It keeps recording, so there's nothing to press."]);
  });

  test("a needle lifted to hear something again", () => {
    expect(words(heard("needle_up", 70, [drop(3, [8], 68)]))).toEqual(["Needle's up", "Drop it again to carry on."]);
    expect(words(heard("needle_up", 10, [drop(3, [], null)]))).toEqual(["Drop the needle", "On the smooth edge, before the music starts."]);
    expect(words(heard("needle_up", 800, [A, drop(790, [], null)]))).toEqual(["Needle's up", "Drop it on side B."]);
  });

  test("a quiet passage isn't the end of the side, until it goes round or lasts a minute", () => {
    const quiet = [drop(3, [8], 208, true)];
    expect(words(heard("run_out", 230, quiet))).toEqual(["Between tracks", "A1 Tannoy, about 9 min left on side A"]);
    expect(words(heard("run_out", 230, quiet, true))[0]).toBe("Side A has ended");
    expect(words(heard("run_out", 270, quiet))[0]).toBe("Side A has ended");
  });

  test("music well past the release's lengths: which track, and no more", () => {
    expect(words(heard("playing", 740, [drop(3, [8, 358], 740)]))).toEqual(["Playing", "A2 Long Way Round, less than a minute left on side A"]);
    expect(words(heard("playing", 800, [drop(3, [8, 358], 800)]))).toEqual(["Playing", "A2 Long Way Round"]);
  });

  test("without release info, or with less of it", () => {
    const on = [drop(3, [8], 100)];
    expect(words(heard("playing", 100, on), "none")).toEqual(["Playing", "Release info would say which track, and how long is left."]);
    expect(words(heard("playing", 100, on), "reading")).toEqual(["Playing", "Reading the release info."]);
    expect(words(heard("playing", 100, on), "unsaid")).toEqual(["Playing", "The release info doesn't say which side each track is on."]);
    expect(words(heard("playing", 100, on), sidesOf([track("A1", "One"), track("B1", "Two")])!)).toEqual(
      ["Playing", "The release info doesn't say how long this side's tracks are."]);
    expect(words(heard("run_out", 130, [drop(3, [8], 100, true)]), "none")).toEqual(
      ["The side has ended", "Flip the record, or press “Stop” if that's all of it."]);
    expect(words(heard("needle_up", 130, [drop(3, [8], 100, true)]), "none")).toEqual(
      ["Needle's up", "Drop it on the next side, or press “Stop” if that's all of it."]);
    expect(said(heard("run_out", 130, [drop(3, [8], 100, true)]), "none")).toMatchObject({ turned: true, over: true, strip: null });
    expect(words(heard("playing", 100, on), "unreleased")).toEqual(["Playing", "ID tracks finds the tracks from the gaps, once it's recorded."]);
    // A third side, of a release with two.
    expect(words(heard("playing", 1600, [...overB, drop(1580, [1590], 1600)]))).toEqual(["Playing", "The release info has no side C."]);
  });
});

describe("with no release info", () => {
  test("a side has no letter until there's a second, as one alone could be either", () => {
    const one = heard("playing", 100, [drop(3, [8], 100)]), two = heard("run_out", 1500, [drop(3, [8], 740, true), drop(790, [795], 1475, true)]);
    for (const none of ["none", "unsaid", "unreleased"] as const) {
      expect([said(one, none).name, said(two, none).name, said(two, none).words]).toEqual(["", "B", "Side B has ended"]);
    }
  });
  // The engine reads the same cases for the files' names (tests/test_unreleased.py), so the two never differ.
  const cases = shared.cases as unknown as { name: string; drops: [number, number[], number | null, boolean][]; side: number }[];
  test.each(cases)("$name", ({ drops, side }) => {
    expect(sideNow(drops.map((d) => drop(...d)), null).side).toBe(side);
  });
});

test("how much of each track has played", () => {
  const strip = (h: Heard) => played(said(h, EP).strip!);
  expect(strip(heard("waiting", 2, []))).toEqual({ parts: [0, 0], playing: -1 });
  expect(strip(heard("playing", 8 + 174, [drop(3, [8], 182)]))).toEqual({ parts: [0.5, 0], playing: 0 });
  expect(strip(heard("playing", 358, [drop(3, [8, 358], 358)]))).toEqual({ parts: [1, 0], playing: 1 });
  expect(strip(heard("run_out", 1500, [drop(3, [8], 740, true), drop(790, [795], 1475, true)]))).toEqual({ parts: [1, 1], playing: -1 });
});

describe("with sides recorded already", () => {
  const b = (h: Heard, sides: Parameters<typeof said>[1] = EP) => said(h, sides, 1);
  test("the first in this recording is the next of the record's", () => {
    expect(playing([drop(3, [8], 100)], EP, 1)).toMatchObject({ n: 1, here: 0, side: EP[1], next: undefined, heard: false });
    const s = b(heard("playing", 108, [drop(3, [8], 108)]));
    expect([s.words, s.track + s.line, s.name, s.last]).toEqual(["Playing", "B1 Quiet Hours, about 10 min left on side B", "B", true]);
    expect(b(heard("run_out", 720, [drop(3, [8], 684, true)])).words).toBe("Side B has ended");
  });
  test("its letter's known without a release", () => {
    expect(b(heard("run_out", 400, [drop(3, [8], 340, true)]), "none").words).toBe("Side B has ended");
    expect(said(heard("run_out", 400, [drop(3, [8], 340, true)]), "none").words).toBe("The side has ended");
  });
  test("one the release doesn't have is said", () => {
    expect(said(heard("playing", 20, [drop(3, [8], 20)]), EP, 2).line).toBe("The release info has no side C.");
  });
});
