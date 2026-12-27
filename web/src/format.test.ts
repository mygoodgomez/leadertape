// How format.ts writes lengths, sizes, days, numbers and paths. The words around a time or a day are the page's; the time
// and the day themselves are written the way the Mac is set, so only what doesn't hang on that is looked for.

import { afterEach, beforeEach, expect, test, vi } from "vitest";
import { clock, daysAgo, duration, fileName, folderOf, homePath, num, pathParts, pathText, signed, size, when } from "./format";

test.each([
  [0, "0:00"],
  [0.4, "0:00"],
  [5, "0:05"],
  [59.4, "0:59"],
  [59.5, "1:00"],                     // never 0:60
  [60, "1:00"],
  [754.2, "12:34"],
  [3599.4, "59:59"],
  [3599.5, "1:00:00"],                // never 60:00
  [3661, "1:01:01"],
  [36_000, "10:00:00"],
])("a length of %d s is %s", (seconds, text) => {
  expect(duration(seconds)).toBe(text);
});

const KB = 1024, MB = 1024 * KB, GB = 1024 * MB;
test.each([
  [1, "1 KB"],                        // a file with anything in it is never 0 KB
  [KB, "1 KB"],
  [1.5 * KB, "2 KB"],
  [300 * KB, "300 KB"],
  [MB, "1 MB"],
  [52.4 * MB, "52 MB"],
  [GB, "1.0 GB"],
  [1.26 * GB, "1.3 GB"],
])("a file of %d bytes is %s", (bytes, text) => {
  expect(size(bytes)).toBe(text);
});

test("a number has a true minus sign and a plus only when asked for", () => {
  expect(num(-9.26)).toBe("−9.3");    // U+2212, not a hyphen
  expect(num(9.26)).toBe("9.3");
  expect(num(9.26, 1, true)).toBe("+9.3");
  expect(num(-12, 0)).toBe("−12");
  expect(num(1.005, 2, true)).toBe("+1.00");
});

test("a number that rounds to nothing has no sign", () => {
  expect([0, -0, 0.04, -0.04].map((n) => num(n))).toEqual(["0.0", "0.0", "0.0", "0.0"]);
  expect(num(-0.04, 1, true)).toBe("0.0");
  expect(num(-0.4, 0)).toBe("0");
  expect(num(-0.04, 2)).toBe("−0.04");
});

test("a difference has its sign and ±0 when there's none to speak of", () => {
  expect(signed(1.24)).toBe("+1.2");
  expect(signed(-1.24)).toBe("−1.2");
  expect([0, 0.04, -0.04].map((n) => signed(n))).toEqual(["±0", "±0", "±0"]);
  expect(signed(-0.004, 2)).toBe("±0");
  expect(signed(-0.04, 2)).toBe("−0.04");
});

test.each([
  ["/Users/kim/Music/Leadertape/Processed Rips", "Music › Leadertape › Processed Rips"],
  ["/Users/kim/Music/", "Music"],
  ["~/Music/Leadertape", "Music › Leadertape"],
  ["/Users/kim", "Home"],
  ["/Users/kim/", "Home"],
  ["~", "Home"],
  ["/Users/kimberly/Music", "Users › kimberly › Music"],       // begins the same, but isn't in the home folder
  ["/Volumes/Records/Rips", "Records › Rips"],
  ["/private/tmp", "private › tmp"],
  ["/", "/"],
])("the path %s reads %s", (path, text) => {
  expect(pathText(path, "/Users/kim")).toBe(text);
  expect(pathText(path, "/Users/kim/")).toBe(text);
});

test("with no home folder known a path's own is taken to be it", () => {
  expect(pathText("/Users/kim/Music/Rips", null)).toBe("Music › Rips");
  expect(pathText("/home/kim/Music", null)).toBe("Music");
  expect(pathText("/Users/kim", null)).toBe("Home");
  expect(pathText("/Users", null)).toBe("Users");
  expect(pathText("/Volumes/Records/Rips", null)).toBe("Records › Rips");
});

test("a path is typed from the home folder or whole", () => {
  expect(homePath("/Users/kim/Music/Leadertape", "/Users/kim")).toBe("~/Music/Leadertape");
  expect(homePath("/Users/kim/Music/Leadertape", "/Users/kim/")).toBe("~/Music/Leadertape");
  expect(homePath("/Users/kim", "/Users/kim")).toBe("~");
  expect(homePath("/Users/kimberly/Music", "/Users/kim")).toBe("/Users/kimberly/Music");
  expect(homePath("/Volumes/Records", "/Users/kim")).toBe("/Volumes/Records");
  expect(homePath("/Users/kim/Music", null)).toBe("/Users/kim/Music");
});

test("a place in the recording is its minutes and seconds, cut and not rounded, or with their tenths and hundredths", () => {
  expect([clock(0), clock(59.9), clock(754.2), clock(3661)]).toEqual(["0:00", "0:59", "12:34", "61:01"]);
  expect([clock(65.25, 1), clock(5, 2)]).toEqual(["1:05.3", "0:05.00"]);
});

test("a file's folder is what's before its name", () => {
  expect(folderOf("/Users/kim/Music/Side A.wav")).toBe("/Users/kim/Music");
  expect([folderOf("/Side A.wav"), folderOf("")]).toEqual(["/", "/"]);
});

test("a file's name is the last part of its path", () => {
  expect(fileName("/Users/kim/Music/Side A.wav")).toBe("Side A.wav");
  expect(fileName("Side A.wav")).toBe("Side A.wav");
});

// By a clock in New York, whose clocks went forward on 8 March 2026 and back on 1 November.
beforeEach(() => {
  vi.stubEnv("TZ", "America/New_York");
  vi.useFakeTimers({ toFake: ["Date"] });
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllEnvs();
});

test("days are the calendar's and not 24 hours", () => {
  vi.setSystemTime(new Date("2026-12-16T00:05:00-05:00"));
  expect(daysAgo(new Date("2026-12-16T00:01:00-05:00"))).toBe(0);
  expect(daysAgo(new Date("2026-12-15T23:59:00-05:00"))).toBe(1);        // six minutes ago
  expect(daysAgo(new Date("2026-12-15T00:00:00-05:00"))).toBe(1);        // a day and five minutes
  expect(daysAgo(new Date("2026-12-14T23:59:00-05:00"))).toBe(2);
  expect(daysAgo(new Date("2025-12-16T12:00:00-05:00"))).toBe(365);
});

test("a day of 23 or 25 hours is still one day", () => {
  vi.setSystemTime(new Date("2026-03-09T09:00:00-04:00"));
  expect(new Date("2026-03-08T00:00:00-05:00").getHours()).toBe(0);      // it is New York's clock
  expect(daysAgo(new Date("2026-03-08T00:30:00-05:00"))).toBe(1);
  expect(daysAgo(new Date("2026-03-07T23:30:00-05:00"))).toBe(2);
  vi.setSystemTime(new Date("2026-11-02T09:00:00-05:00"));
  expect(daysAgo(new Date("2026-11-01T00:30:00-04:00"))).toBe(1);
  expect(daysAgo(new Date("2026-10-31T23:30:00-04:00"))).toBe(2);
});

test("today and yesterday are said with the time and a day before them by its date", () => {
  vi.setSystemTime(new Date("2026-12-16T22:00:00-05:00"));
  expect(when("2026-12-16T21:06:00-05:00")).toMatch(/^Today, .*06/);
  expect(when("2026-12-16T02:06:00Z")).toMatch(/^Yesterday, .*06/);      // the 15th here
  const day = when("2026-12-07T21:06:00-05:00");
  expect(day).toMatch(/7/);
  expect(day).not.toMatch(/Today|Yesterday|2026|06/);
  expect(when("2026-12-07T21:06:00-05:00", true)).toMatch(/^.*7.*, .*06/);
});

test("a day in another year has its year", () => {
  vi.setSystemTime(new Date("2027-01-02T12:00:00-05:00"));
  expect(when("2026-12-31T21:06:00-05:00")).toMatch(/2026/);
  expect(when("2027-01-01T21:06:00-05:00")).toMatch(/^Yesterday, /);     // the new year's first day
  vi.setSystemTime(new Date("2027-01-01T12:00:00-05:00"));
  expect(when("2026-12-31T21:06:00-05:00")).toMatch(/^Yesterday, /);     // the old year's last
});

test("a path in two: the folders on the way, and its last part", () => {
  expect(pathParts("/Users/TEST/Music/Leadertape/Night Shift EP", "/Users/TEST")).toEqual(["Music › Leadertape › ", "Night Shift EP"]);
  expect(pathParts("/Users/TEST/Music/", "/Users/TEST")).toEqual(["", "Music"]);
  expect(pathParts("/Users/TEST", "/Users/TEST")).toEqual(["", "Home"]);
  expect(pathParts("/", "/Users/TEST")).toEqual(["", "/"]);
});
