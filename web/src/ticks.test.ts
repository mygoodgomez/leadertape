// The progress bar's sums (ticks.ts). The Dock icon's bar does the same ones, so what's checked here is what
// mac/Tests/LeadertapeTests/DockTests.swift checks there, with the same numbers (there in seconds, here in ms): a
// change to one is a change to both. tests/test_e2e_files.py checks what a browser draws by them (its `ticks_lit`).

import { expect, test } from "vitest";
import { TickPacer, ticksLit } from "./ticks";

test("one tick once started and all only at the end", () => {
  const lit = (fraction: number) => ticksLit(fraction, 15);
  expect([0, -0.5].map(lit)).toEqual([0, 0]);
  expect([0.0001, 0.01, 1 / 15].map(lit)).toEqual([1, 1, 1]);
  expect([2 / 15 - 0.001, 2 / 15 + 0.001].map(lit)).toEqual([1, 2]);              // rounded down
  expect(lit(0.5)).toBe(7);
  expect([14.5 / 15, 0.9999, 1 - Number.EPSILON].map(lit)).toEqual([14, 14, 14]);
  expect([1, 1.5].map(lit)).toEqual([15, 15]);
});

test("a bar with no room for a tick lights none and one with room for one lights it once started", () => {
  expect([0, 0.5, 1].map((f) => ticksLit(f, 0))).toEqual([0, 0, 0]);
  expect([0, 0.5, 1].map((f) => ticksLit(f, 1))).toEqual([0, 1, 1]);
});

/** A pacer for a bar `fit` ticks fit. */
function pacerOf(fit: number): TickPacer {
  const pacer = new TickPacer();
  pacer.fit(fit);
  return pacer;
}

/** Steps `pacer` at each time it's due until it has caught up, or `until`: the times each tick was lit. Each step
 * lights exactly one tick. */
function catchUp(pacer: TickPacer, until = Infinity): number[] {
  const times: number[] = [];
  for (let due = pacer.due; due !== null && due <= until; due = pacer.due) {
    const before = pacer.lit;
    pacer.step(due);
    expect(pacer.lit).toBe(before + 1);
    times.push(due);
  }
  return times;
}

/** How long there was between each of `times` and the next. */
const gaps = (times: number[]) => times.slice(1).map((t, i) => t - times[i]);

test("the first report shows how far it has got and a tick more is at once", () => {
  const pacer = pacerOf(15);
  pacer.report(0.5, 100_000);                         // a bar that comes mid-way shows how far it has got
  expect([pacer.lit, pacer.due]).toEqual([7, null]);
  pacer.report(0.52, 100_500);                        // the same tick: nothing to do
  expect([pacer.lit, pacer.due]).toEqual([7, null]);
  pacer.report(8.5 / 15, 101_000);                    // one tick more, after a while caught up: at once
  expect([pacer.lit, pacer.target, pacer.due]).toEqual([7, 8, 101_000]);
  expect(catchUp(pacer)).toEqual([101_000]);
  expect(pacer.lit).toBe(8);
});

test("a jump is stepped in one tick at a time over a third of the wait", () => {
  const pacer = pacerOf(100);
  pacer.report(0.1, 0);
  pacer.report(0.11, 3000);                           // reports 3 s apart
  catchUp(pacer);
  pacer.report(0.12, 6000);
  catchUp(pacer);
  expect(pacer.lit).toBe(12);
  pacer.report(0.22, 9000);                           // 10 ticks more, over a third of 3 s: one each 100 ms
  expect([pacer.lit, pacer.target]).toEqual([12, 22]);
  const times = catchUp(pacer);
  expect(times).toHaveLength(10);
  expect([pacer.lit, pacer.due]).toEqual([22, null]);
  expect(times[0]).toBe(9000);
  for (const gap of gaps(times)) expect(gap).toBeCloseTo(100, 6);
  expect(times.at(-1)).toBeLessThan(10_000);          // caught up a third of the way to the next report
});

test("the wait is judged from how far apart the reports have come", () => {
  const pacer = pacerOf(100);
  pacer.report(0.1, 0);
  pacer.report(0.15, 3000);                           // 3 s apart: 5 ticks over 1 s
  for (const gap of gaps(catchUp(pacer))) expect(gap).toBeCloseTo(200, 6);
  pacer.report(0.25, 7000);                           // 4 s apart, 3 parts to 3 s's 1: 10 over ⅓ of 3.75 s
  for (const gap of gaps(catchUp(pacer))) expect(gap).toBeCloseTo(125, 6);
  expect(pacer.lit).toBe(25);
});

test("the same report again changes nothing", () => {
  const pacer = pacerOf(100);
  pacer.report(0.1, 0);
  pacer.report(0.1, 2900);                            // not a report: the wait is still from the first
  pacer.report(0.15, 3000);
  for (const gap of gaps(catchUp(pacer))) expect(gap).toBeCloseTo(200, 6);
});

test("the ticks neither race nor stall", () => {
  const fast = pacerOf(150);
  fast.report(0.01, 0);
  fast.report(0.02, 10);                              // reports 10 ms apart
  fast.report(0.9, 20);
  const quick = catchUp(fast);
  expect(quick).toHaveLength(134);
  expect(fast.lit).toBe(135);
  for (const gap of gaps(quick)) expect(gap).toBeCloseTo(30, 6);              // the shortest: more than a frame
  const slow = pacerOf(15);
  slow.report(0.1, 0);
  slow.report(0.11, 300_000);                         // five minutes apart
  slow.report(0.5, 300_100);
  const times = catchUp(slow);
  expect(times).toHaveLength(6);
  for (const gap of gaps(times)) expect(gap).toBeCloseTo(250, 6);            // the longest
});

test("a report before it has caught up goes on from the tick it's at", () => {
  const pacer = pacerOf(100);
  pacer.report(0.1, 0);
  pacer.report(0.11, 500);
  catchUp(pacer);
  pacer.report(0.3, 1000);                            // 19 ticks more
  const part = catchUp(pacer, 1200), at = pacer.lit;
  expect(part.length).toBeGreaterThan(1);
  expect(at).toBeGreaterThan(11);
  expect(at).toBeLessThan(30);
  pacer.report(0.6, 1200);                            // a new target on the way: no jump
  expect([pacer.lit, pacer.target]).toEqual([at, 60]);
  expect(pacer.due).toBeGreaterThan(part.at(-1)!);
  expect(catchUp(pacer)).toHaveLength(60 - at);
  expect(pacer.lit).toBe(60);
});

test("done steps the rest in quickly but still one at a time", () => {
  const pacer = pacerOf(15);
  pacer.report(0.2, 0);
  pacer.report(0.3, 20_000);                          // reports far apart: slow
  catchUp(pacer);
  pacer.report(1, 25_000);
  expect([pacer.lit, pacer.target]).toEqual([4, 15]);
  const times = catchUp(pacer);
  expect(times).toHaveLength(11);
  expect(pacer.lit).toBe(15);
  for (const gap of gaps(times)) expect(gap).toBeCloseTo(30, 6);
  expect(times.at(-1)! - 25_000).toBeLessThan(500);
});

test("a new run goes straight back", () => {
  const pacer = pacerOf(15);
  pacer.report(1, 0);
  expect(pacer.lit).toBe(15);
  pacer.report(0.02, 1000);
  expect([pacer.lit, pacer.due]).toEqual([1, null]);
  pacer.report(0, 2000);
  expect(pacer.lit).toBe(0);
});

test("a new count of ticks keeps it caught up or scales what's shown", () => {
  const pacer = pacerOf(100);
  pacer.report(0.5, 0);
  pacer.fit(150);                                     // caught up: caught up at the new count
  expect([pacer.lit, pacer.due]).toEqual([75, null]);
  pacer.report(0.51, 500);
  catchUp(pacer);
  pacer.report(0.9, 1000);                            // behind: 76 of 135
  expect(pacer.lit).toBe(76);
  pacer.fit(100);                                     // scaled, rounded down: 50 of 90
  expect([pacer.lit, pacer.target]).toEqual([50, 90]);
  pacer.fit(1);
  expect([pacer.lit, pacer.target]).toEqual([1, 1]);
});

test("a bar shows nothing until it's both measured and reported", () => {
  const measured = pacerOf(100);
  expect([measured.lit, measured.due]).toEqual([0, null]);
  const reported = new TickPacer();
  reported.report(0.5, 0);                            // the page has the fraction before the bar's width
  expect([reported.lit, reported.due]).toEqual([0, null]);
  reported.fit(100);
  expect([reported.lit, reported.due]).toEqual([50, null]);
});
