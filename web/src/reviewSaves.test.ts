import { afterEach, expect, it, vi } from "vitest";
import { ReviewSaves } from "./reviewSaves";

afterEach(() => { vi.useRealTimers(); });

it("sends just the last nudge on Make and never sends it again on the timer", async () => {
  vi.useFakeTimers();
  const saves = new ReviewSaves(), send = vi.fn();
  const cancel = saves.later(() => send(0.68), 500);
  cancel();
  saves.later(() => send(0.58), 500);
  const done = saves.flush();
  expect(send.mock.calls).toEqual([[0.58]]);
  expect(await done).toBe(true);
  vi.runAllTimers();
  expect(send).toHaveBeenCalledTimes(1);
});

it("waits for every answer, including a refusal while another save is still on its way", async () => {
  const saves = new ReviewSaves();
  let finish!: (ok: boolean) => void;
  saves.track(new Promise<boolean>((resolve) => { finish = resolve; }));
  const done = saves.flush();
  await saves.track(Promise.resolve(false));
  finish(true);
  expect(await done).toBe(false);
  saves.later(() => saves.track(Promise.resolve(true)));
  expect(await saves.flush()).toBe(true);
});

it("also waits for the edit that follows a check of the file name", async () => {
  const saves = new ReviewSaves();
  saves.track(Promise.resolve(true).then(() => {
    saves.track(Promise.resolve(false));
    return true;
  }));
  expect(await saves.flush()).toBe(false);
});
