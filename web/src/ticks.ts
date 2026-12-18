// The striped progress bar's ticks (`ProgressBar` in ui.tsx): how many a fraction lights, and the pace at which the
// bar lights them, one at a time. The Dock icon's bar does the same sums (`DockTicks` and `TickPacer` in
// mac/Sources/Leadertape/Dock.swift).

/** How many of a bar's `fit` ticks `fraction` lights: the fraction of them rounded down, but one as soon as it has
 * started (above 0) and all only once it's done (1), so it never looks finished early. */
export function ticksLit(fraction: number, fit: number): number {
  const f = Math.min(1, Math.max(0, fraction));
  if (f <= 0 || fit <= 0) return 0;
  if (f >= 1) return fit;
  return Math.max(1, Math.min(fit - 1, Math.floor(f * fit)));
}

/** (ms) The shortest and longest time between two ticks while the bar catches up. The shortest is more than a
 * frame, so no two ticks are ever drawn at once. */
export const FASTEST = 30, SLOWEST = 250;

/** The part of the wait for the next report a jump is stepped in over: the bar catches up early and waits there,
 * close to how far it has really got, rather than a whole report behind. */
export const SPREAD = 1 / 3;

/** The ticks a bar shows (`lit`), catching up a whole tick at a time on how far it has got, never more than one at
 * once. The engine reports in jumps (a track made, a step done), so when the ticks a report lights are several more
 * than are shown, they're stepped in evenly over the first `SPREAD` of the wait for the next report, judged from how
 * far apart the reports have come (mostly the latest gap: three parts to the wait judged before's one, so a long
 * first step soon stops slowing the rest), at least `FASTEST` and at most `SLOWEST` apart. A report that comes
 * before the bar has caught up sets a new target, and the stepping goes on from the tick it's at. Done (1), with
 * no next report to wait for, steps the rest in at `FASTEST`. Fewer ticks than are shown (a new run) are shown at
 * once, as is the first report: a bar that comes shows how far it has got.
 *
 * Times (`now`) are in ms, from any steady clock. The bar's owner calls `fit` as the count of ticks that fit
 * changes, `report` as the fraction changes, and `step` at `due`. */
export class TickPacer {
  lit = 0;
  private fits = 0;
  private fraction: number | null = null;
  private reported = 0;                     // when the last report came
  private wait: number | null = null;       // how far apart the reports have come
  private stepped = -Infinity;              // when the last tick was lit
  private every = FASTEST;                  // how far apart the ticks go, catching up on the last report

  /** The ticks how far it has got lights. */
  get target(): number { return ticksLit(this.fraction ?? 0, this.fits); }

  /** When the next tick is lit, or null while the bar has caught up: `every` after the last, and at once (when the
   * report came) after a while caught up. */
  get due(): number | null { return this.lit < this.target ? Math.max(this.stepped + this.every, this.reported) : null; }

  report(fraction: number, now: number) {
    const f = Math.min(1, Math.max(0, fraction));
    if (f === this.fraction) return;
    const first = this.fraction === null, gap = now - this.reported;
    this.fraction = f;
    this.reported = now;
    if (first) {
      this.lit = this.target;
      return;
    }
    const wait = this.wait = this.wait === null ? gap : (this.wait + 3 * gap) / 4;
    const behind = this.target - this.lit;
    if (behind < 0) this.lit = this.target;
    else if (behind > 0) this.every = f >= 1 ? FASTEST : Math.min(SLOWEST, Math.max(FASTEST, wait * SPREAD / behind));
  }

  /** `n` ticks fit the bar now. Caught up, it's caught up at the new count; otherwise what's shown is scaled to it
   * (rounded down, still one once there was one, never past the target), and goes on stepping from there. */
  fit(n: number) {
    if (n === this.fits) return;
    const old = this.fits, caughtUp = this.lit >= this.target;
    this.fits = n;
    if (old <= 0 || this.fraction === null || caughtUp) this.lit = this.target;
    else this.lit = Math.min(this.target, Math.max(this.lit > 0 ? 1 : 0, Math.floor(this.lit * n / old)));
  }

  /** One tick more, if it's behind. */
  step(now: number) {
    if (this.lit < this.target) {
      this.lit += 1;
      this.stepped = now;
    }
  }
}
