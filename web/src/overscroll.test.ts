// overscroll.ts marks a page that fits its window as it loads, and again whenever the page or the window changes
// size: the rule, on a stand-in for the page. That the mark stops the pull is index.css's and the browser's.

import { afterEach, beforeEach, expect, test, vi } from "vitest";

/** The page: how tall its content and its window are, whether it's marked, and what's watched for a change of size. */
const root = {
  scrollHeight: 0,
  clientHeight: 700,
  fits: false,
  toggleAttribute(name: string, on: boolean) {
    expect(name).toBe("data-fits");
    this.fits = on;
  },
};
let page: { documentElement: typeof root; body: object | null };
let watched: unknown[];
let resized: () => void;
let loaded: () => void;

beforeEach(() => {
  root.fits = false;
  page = { documentElement: root, body: {} };
  watched = [];
  vi.stubGlobal("document", page);
  vi.stubGlobal("ResizeObserver", class {
    constructor(changed: () => void) { resized = changed; }
    observe(el: unknown) { watched.push(el); }
  });
  vi.stubGlobal("addEventListener", (name: string, fn: () => void) => { if (name === "DOMContentLoaded") loaded = fn; });
  vi.resetModules();                  // it does its work as it loads: loaded again for each test
});
afterEach(() => { vi.unstubAllGlobals(); });

/** Loads overscroll.ts with the page's content this tall, in a window 700 high. */
async function load(height: number) {
  root.scrollHeight = height;
  await import("./overscroll");
}

test.each([
  [300, true],
  [700, true],                        // exactly as tall as the window: nothing to scroll
  [701, false],
])("a page %i high in a window 700 high fits: %s", async (height, fits) => {
  await load(height);
  expect(root.fits).toBe(fits);
});

test("a page that grows or shrinks past the window is marked again", async () => {
  await load(300);
  root.scrollHeight = 900;
  resized();
  expect(root.fits).toBe(false);
  root.clientHeight = 1000;           // the window made taller
  resized();
  root.clientHeight = 700;
  expect(root.fits).toBe(true);
});

test("the page's body is watched too once there is one", async () => {
  page.body = null;                   // the script runs in the head
  await load(300);
  expect(watched).toEqual([root]);
  page.body = {};
  loaded();
  expect(watched).toEqual([root, page.body]);
});
