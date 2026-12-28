import { describe, expect, it } from "vitest";
import type { PlanOneFile, PlanTrack, ProgressEvent } from "./api";
import { doing, doneBefore, failedWords, filesMade, foundTracks, goOnLabel, idingLine, keepsGoing, landed, plainDetail, queueWords, rowsOf, steps, stopLabel, stoppedWords, timeLeft, unexpected } from "./progress";

const event = (kind: string, text = "", more: Partial<ProgressEvent> = {}) =>
  ({ kind, text, step: null, fraction: null, at: 1, track: null, overall: null, lufs: null, clicks: null, tracks: null, ...more }) as ProgressEvent;
const step = (name: string) => event("step", "…", { step: name });
const TRACKS = [{ position: "A1", title: "Tannoy", start: 7.4, end: 355.8 }, { position: "A2", title: "Substation", start: 361, end: 700 }];
const found = (at = 5) => event("found", "", { at, tracks: TRACKS });
const ANALYSE = { stage: "analyse", settings: { clean: "standard" } } as const;

describe("what ID'ing says it's doing", () => {
  const events = [event("stage", "analyse"), step("tracklist"), event("log", "Release info: 2 tracks"), step("checksum"), step("analyse")];
  it("has the steps it's been through, the one it's on, and those to come", () => {
    expect(steps(ANALYSE, events).map((s) => [s.key, s.state])).toEqual([
      ["tracklist", "done"], ["release", "done"], ["checksum", "done"], ["analyse", "current"], ["level", "pending"]]);
    expect(steps(ANALYSE, events)[0].detail).toBe("Release info: 2 tracks");
  });
  it("is of the latest run only", () => {
    expect(steps(ANALYSE, [...events, found(), event("stage", "analyse")]).every((s) => s.state === "pending")).toBe(true);
    expect(foundTracks([...events, found(), event("stage", "analyse")])).toBeNull();
  });
  it("is the step's own words until the tracks are found, then how many are down", () => {
    expect(idingLine(steps(ANALYSE, []), null, 0)).toBe("Reading the release info");
    expect(idingLine(steps(ANALYSE, events), null, 0)).toBe("Finding where each track starts and ends");
    expect(idingLine(steps(ANALYSE, events), 4, 2)).toBe("2 of 4 tracks found");
    expect(idingLine(steps(ANALYSE, events), 1, 1)).toBe("1 of 1 track found");
  });
  it("says how many tracks a step found, unless a warning said more", () => {
    expect(steps(ANALYSE, [...events, found()])[3].detail).toBe("2 tracks");
    expect(steps(ANALYSE, [...events, event("warning", "Tannoy is cut off at its end."), found()])[3].detail).toBe("Tannoy is cut off at its end.");
  });
  it("is still finding them while it works out which were recorded", () => {
    const list = steps(ANALYSE, [...events, step("tracks"), event("log", "  2 of 3 tracks are on the recording: “Tannoy”, “Substation”"), found()]);
    expect(list.map((s) => s.key)).toEqual(["tracklist", "release", "checksum", "analyse", "level"]);
    expect(list[3]).toMatchObject({ state: "current", detail: "2 of 3 tracks are on the recording: “Tannoy”, “Substation”" });
  });
  it("ignores an event it doesn't know, as an older or newer Leadertape may have logged", () => {
    const with_ = [...events, event("something new", "What's this")];
    expect(steps(ANALYSE, with_)).toEqual(steps(ANALYSE, events));
    expect(foundTracks(with_)).toBeNull();
  });
  it("says the recording's length and rate, not its file's name", () => {
    expect(plainDetail("Recording: Night (take 2).aif (25:45.900, 48000 Hz)")).toBe("25:46, 48 kHz");
    expect(plainDetail("Recording: a.wav (1:01:01.000, 44100 Hz)")).toBe("1:01:01, 44.1 kHz");
  });
  it("says where the release was found", () => {
    expect(plainDetail("Found on discogs: https://www.discogs.com/release/1 (the lengths from Bandcamp: x)")).toBe("Found on Discogs, lengths from Bandcamp");
  });
});

describe("the tracks landing", () => {
  it("lands each once the line has passed its end, and all at the end", () => {
    expect(foundTracks([event("stage"), found()])).toEqual({ at: 5, tracks: TRACKS });
    expect([0, 0.4, 0.6, 0.9, 1].map((p) => landed(TRACKS, p, 720))).toEqual([0, 0, 1, 1, 2]);
  });
  it("lands them all at once when how long the recording is isn't known", () => {
    expect(landed(TRACKS, 0.1, 0)).toBe(2);
  });
});

describe("a rip waiting its turn", () => {
  const making = { album: "Substation", stage: "render" } as const;
  it("says what it waits for, and that it starts by itself", () => {
    expect(queueWords(making, 0)).toEqual(["Next in line.", "Substation is being made. This starts by itself when it's done."]);
    expect(queueWords({ album: "Low Tide", stage: "analyse" }, 0)[1]).toBe("Low Tide is having its tracks ID'd. This starts by itself when it's done.");
    expect(queueWords({ album: null, stage: "analyse" }, 0)[1]).toBe("Another rip is having its tracks ID'd. This starts by itself when it's done.");
    expect(queueWords(null, 0)).toEqual(["Next in line.", "This starts by itself."]);
  });
  it("isn't next while others are before it", () => {
    expect(queueWords(making, 1)).toEqual(["In line.", "Substation is being made, and 1 more rip is waiting before this one. This starts by itself after them."]);
    expect(queueWords(making, 2)[1]).toContain("2 more rips are waiting before this one");
    expect(queueWords(null, 1)[1]).toBe("1 more rip is waiting before this one. It starts by itself after that one.");
  });
  it("promises a notification only when one will be sent", () => {
    expect(keepsGoing(true)).toBe("You can close this page. It keeps going, and you'll get a notification.");
    expect(keepsGoing(false)).toBe("You can close this page. It keeps going.");
  });
});

describe("a make", () => {
  const track = (index: number, length: number, make = true) => ({ index, title: `Track ${index + 1}`, make, starts_at: index * 1000, ends_at: index * 1000 + length }) as PlanTrack;
  const tracks = [track(0, 300), track(1, 100, false), track(2, 100), track(3, 200)];
  const made = (n: number, lufs = -14) => event("made", "  TEST", { track: n, lufs });
  const on = (n: number) => event("step", "…", { step: "encode", track: n });
  const states = (r: ReturnType<typeof rowsOf>) => r.rows.map((x) => `${x.track.index} ${x.state}`);

  it("has a row for each track that's made, by what the make has said", () => {
    const r = rowsOf({ status: "rendering", track: 3 }, { tracks, kept: [], one_file: null }, [event("stage"), on(1), made(1), on(3)]);
    expect(states(r)).toEqual(["0 made", "2 current", "3 waiting"]);
    expect([r.count, r.on]).toEqual([1, 2]);
  });
  it("has those kept as made from the start, with their figures, while it waits to go on", () => {
    const before = [event("stage"), on(1), made(1, -9.5), on(3), event("log", "Stopped.")];
    const r = rowsOf({ status: "queued", track: null }, { tracks, kept: [0], one_file: null }, [...before, event("stage")]);
    expect(states(r)).toEqual(["0 made", "2 waiting", "3 waiting"]);
    expect(r.rows[0].made?.lufs).toBe(-9.5);
    // Not kept (the review changed): it's made again.
    expect(states(rowsOf({ status: "queued", track: null }, { tracks, kept: [], one_file: null }, [...before, event("stage")]))[0]).toBe("0 waiting");
  });
  it("counts what was made before it started, each track for its length", () => {
    expect(doneBefore({ tracks, one_file: null }, [event("stage"), on(1), made(1), on(3)])).toBe(0);
    expect(doneBefore({ tracks, one_file: null }, [event("stage"), made(1), event("step", "…", { step: "encode" }), made(3), on(4)])).toBeCloseTo(400 / 600);
    expect(doneBefore({ tracks: [], one_file: null }, [event("stage")])).toBe(0);
  });
  it("has the whole rip as one file after the tracks, one more to make, kept by itself", () => {
    const one_file = { files: 1, title: "TEST EP, as one file", length_text: "24:12" } as PlanOneFile;
    const events = [event("stage"), on(1), made(1), on(3), made(3), on(4), made(4), on(5)];
    const r = rowsOf({ status: "rendering", track: 5 }, { tracks, kept: [], one_file }, events);
    expect(states(r)).toEqual(["0 made", "2 made", "3 made", "4 current"]);
    expect([r.count, r.on, r.rows[3].track.title]).toEqual([3, 4, "TEST EP, as one file"]);
    expect([filesMade(r.rows, 1, 1), filesMade(r.rows, 2, 2)]).toEqual([3, 6]);
    // Stopped, with a track to make again: it's made, and that isn't.
    const after = rowsOf({ status: "cancelled", track: null }, { tracks, kept: [0, 2, 4], one_file }, [event("stage")]);
    expect(states(after)).toEqual(["0 made", "2 made", "3 waiting", "4 made"]);
    expect(filesMade(after.rows, 2, 1)).toBe(5);                      // (in one of the two formats, it's too long)
    // It's half as much work again as the tracks. In no format, it isn't there.
    expect(doneBefore({ tracks, one_file }, [event("stage"), made(1), made(3), on(4)])).toBeCloseTo(400 / 900);
    expect(rowsOf({ status: "queued", track: null }, { tracks, kept: [], one_file: { ...one_file, files: 0 } }, []).rows).toHaveLength(3);
  });
  it("says how long is left, by how fast it has gone since it started", () => {
    expect(timeLeft(null, 0, 60)).toBeNull();
    expect(timeLeft(0.02, 0, 60)).toBeNull();                       // too little done to tell
    expect(timeLeft(0.5, 0, 2)).toBeNull();
    expect(timeLeft(0.5, 0, 24)).toBe("About 25 seconds left");
    expect(timeLeft(0.75, 0.5, 24)).toBe("About 25 seconds left");  // half was made before
    expect(timeLeft(0.5, 0, 70)).toBe("About a minute left");
    expect(timeLeft(0.1, 0, 60)).toBe("About 9 minutes left");
    expect(timeLeft(0.98, 0, 60)).toBe("Nearly done");
    expect(timeLeft(1, 0, 60)).toBe("Nearly done");
  });
  it("says on Stop what stopping keeps", () => {
    expect([0, 1, 2].map(stopLabel)).toEqual(["Stop", "Stop, keep 1 file", "Stop, keep 2 files"]);
  });
  it("says what's made once it's stopped, by name", () => {
    const rest = "The recording and your review are as you left them.";
    expect(stoppedWords(["Tannoy", "Long Way Round"], 4)).toEqual(["Stopped. 2 of 4 are made and kept.", `Tannoy and Long Way Round. ${rest}`]);
    expect(stoppedWords(["Tannoy"], 4)).toEqual(["Stopped. 1 of 4 is made and kept.", `Tannoy. ${rest}`]);
    expect(stoppedWords(["A", "B", "C", "D", "E"], 9)[1]).toBe(`A, B, C and 2 more. ${rest}`);
    expect(stoppedWords([], 4)).toEqual(["Stopped. No files were made.", rest]);
  });
  it("offers to make the others, or says it makes them all again", () => {
    expect(goOnLabel(2, 2, 4, "4 MP3s")).toBe("Make the other 2");
    expect(goOnLabel(3, 3, 4, "4 MP3s")).toBe("Make the other one");
    expect(goOnLabel(2, 0, 4, "4 MP3s")).toBe("Make all 4 again");
    expect(goOnLabel(4, 4, 4, "4 MP3s")).toBe("Finish");
    expect(goOnLabel(2, 1, 4, "4 MP3s")).toBe("Make the other 3");
    expect(goOnLabel(1, 0, 1, "1 MP3")).toBe("Make it again");
    expect(goOnLabel(0, 0, 4, "4 MP3s")).toBe("Make 4 MP3s");
  });
});

describe("a rip that failed", () => {
  const making = (error: string | null) => ({ stage: "render" as const, error });
  const quicker = "“Try again” uses whatever was already worked out, so it's quicker.";
  it("says what failed and why, and what trying again makes", () => {
    expect(failedWords(making("the disk filled up"), 5, 5, 8)).toEqual(
      ["Making the files failed: the disk filled up", "5 of 8 were finished. “Try again” makes the other 3."]);
    expect(failedWords(making("the disk filled up"), 7, 7, 8)[1]).toBe("7 of 8 were finished. “Try again” makes the other one.");
    expect(failedWords(making("the disk filled up"), 5, 0, 8)[1]).toBe(`5 of 8 were finished. ${quicker}`);    // (the review's changed since)
    expect(failedWords(making("the disk filled up"), 8, 8, 8)[1]).toBe(`8 of 8 were finished. ${quicker}`);
    expect(failedWords(making(null), 0, 0, 8)).toEqual(["Making the files failed: something went wrong", `No files were made. ${quicker}`]);
    expect(failedWords({ stage: "analyse", error: "Discogs didn't answer." }, 0, 0, 0)).toEqual(
      ["ID'ing tracks failed: Discogs didn't answer.", `The recording and its release info are kept. ${quicker}`]);
  });
  it("says one nobody foresaw so, and keeps a long reason to its first line", () => {
    expect(failedWords(making("Unexpected error: division by zero"), 0, 0, 2)[0]).toBe("Making the files failed unexpectedly: division by zero");
    expect(failedWords(making("ffmpeg failed: no such filter\nError opening output"), 0, 0, 2)[0]).toBe("Making the files failed: ffmpeg failed: no such filter");
    expect(failedWords(making("x".repeat(500)), 0, 0, 2)[0]).toHaveLength("Making the files failed: ".length + 221);
    expect(unexpected({ status: "failed", error: "Unexpected error: division by zero" })).toBe(true);
    expect(unexpected({ status: "failed", error: "the disk filled up" })).toBe(false);
    expect(unexpected({ status: "failed", error: null })).toBe(false);
  });
});

it("what a running rip is doing says which track it's on, or that it's the whole rip", () => {
  const making = { status: "rendering", step: "encode", tracks: 12 } as const;
  expect(doing({ ...making, status: "analysing", track: null })).toBe("ID'ing tracks");
  expect(doing({ ...making, status: "review", track: null })).toBe("");
  expect(doing({ ...making, track: null })).toBe("Making files");
  expect(doing({ ...making, track: 3 })).toBe("Making files // 3 of 12");
  expect(doing({ ...making, step: "clean", track: 3 })).toBe("Cleaning // 3 of 12");
  expect(doing({ ...making, track: 13 })).toBe("Making files // the whole rip");
});
