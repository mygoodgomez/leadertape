// One audio player for the whole page: it plays a stretch of the recording (a WAV slice from the server)
// and knows where in the recording it is. The sound goes through the EQ (a low shelf, a bell and a high
// shelf, the same filters ffmpeg applies when the files are made) and an analyser, so the page can change
// the EQ live and draw the spectrum.

import { useSyncExternalStore } from "react";
import type { EqSettings } from "./api";

export const FLAT: EqSettings = {
  low_shelf_hz: 100, low_shelf_db: 0, bell_hz: 3000, bell_db: 0, bell_q: 1, high_shelf_hz: 6000, high_shelf_db: 0,
};

export interface PlayerState {
  playing: boolean;
  loading: boolean;
  start: number;      // recording time of the slice's first sample
  end: number;
  error: string | null;
}

/** Starts the audio context if it isn't running: not started yet, or stopped by the system. (Safari calls that
 * "interrupted": the Mac slept, say, or another app took the sound.) */
function wake(ctx: AudioContext) {
  if (ctx.state !== "running") ctx.resume().catch(() => {});
}

class Player {
  private audio = new Audio();
  private listeners = new Set<() => void>();
  private ctx: AudioContext | null = null;
  private bands: { low: BiquadFilterNode; bell: BiquadFilterNode; high: BiquadFilterNode } | null = null;
  private eq: EqSettings = FLAT;
  private pending = false;      // a new stretch is loading, to play once it can
  /** The spectrum of what's playing, after the EQ; there once something has played. */
  analyser: AnalyserNode | null = null;
  /** The same, quick to follow, for a play button's meter (Meter.tsx): the spectrum's is smoothed for drawing. */
  levels: AnalyserNode | null = null;
  state: PlayerState = { playing: false, loading: false, start: 0, end: 0, error: null };

  constructor() {
    this.audio.preload = "auto";
    this.audio.onplaying = () => this.settle({ playing: true });
    // Swapping the stretch can pause the old one (Safari says so; Chrome doesn't): still loading, then.
    this.audio.onpause = () => this.set({ playing: false, loading: this.pending });
    this.audio.onended = () => this.settle({ playing: false });
    this.audio.onerror = () => this.settle({ playing: false, error: "Couldn't play this stretch." });
  }

  private set(change: Partial<PlayerState>) {
    this.state = { ...this.state, ...change };
    this.listeners.forEach((l) => l());
  }

  private settle(change: Partial<PlayerState>) {
    this.pending = false;
    this.set({ ...change, loading: false });
  }

  subscribe = (l: () => void) => {
    this.listeners.add(l);
    return () => this.listeners.delete(l);
  };

  /** The audio graph, made on the first play (browsers only allow sound after a click or key press). */
  private graph() {
    if (this.ctx) return this.ctx;
    this.ctx = new AudioContext();
    const source = this.ctx.createMediaElementSource(this.audio);
    const band = (type: BiquadFilterType) => {
      const f = this.ctx!.createBiquadFilter();
      f.type = type;
      return f;
    };
    const { low, bell, high } = this.bands = { low: band("lowshelf"), bell: band("peaking"), high: band("highshelf") };
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 8192;
    this.analyser.smoothingTimeConstant = 0.85;
    this.levels = this.ctx.createAnalyser();
    this.levels.fftSize = 2048;
    this.levels.smoothingTimeConstant = 0.3;
    source.connect(low).connect(bell).connect(high).connect(this.analyser).connect(this.levels).connect(this.ctx.destination);
    this.setEq(this.eq);
    return this.ctx;
  }

  private metered = new WeakMap<HTMLMediaElement, AnalyserNode>();

  /** An analyser on another element's sound (a made file's, which plays on its own element, not through the
   * EQ: it has its EQ already), so its play button can show its levels. The element is sent through this page's
   * audio context to do it, and then sounds only while the context runs: so it's called as the file is played,
   * after the click or key press that lets the context start. Null if the browser won't. */
  meter(el: HTMLMediaElement): AnalyserNode | null {
    try {
      const ctx = this.graph();
      wake(ctx);
      let an = this.metered.get(el);
      if (!an) {
        an = ctx.createAnalyser();
        an.fftSize = 2048;
        an.smoothingTimeConstant = 0.3;
        ctx.createMediaElementSource(el).connect(an).connect(ctx.destination);
        this.metered.set(el, an);
      }
      return an;
    } catch {
      return null;
    }
  }

  /** The analyser `meter` gave `el`, if it has one. */
  meterOf(el: HTMLMediaElement | null): AnalyserNode | null {
    return (el && this.metered.get(el)) ?? null;
  }

  /** The EQ to hear (null: flat). Takes effect at once, even mid-play. */
  setEq(eq: EqSettings | null) {
    this.eq = eq ?? FLAT;
    if (!this.bands || !this.ctx) return;
    const t = this.ctx.currentTime, { low, bell, high } = this.bands, e = this.eq;
    low.frequency.setTargetAtTime(e.low_shelf_hz, t, 0.01);
    low.gain.setTargetAtTime(e.low_shelf_db, t, 0.01);
    bell.frequency.setTargetAtTime(e.bell_hz, t, 0.01);
    bell.gain.setTargetAtTime(e.bell_db, t, 0.01);
    bell.Q.setTargetAtTime(e.bell_q, t, 0.01);
    high.frequency.setTargetAtTime(e.high_shelf_hz, t, 0.01);
    high.gain.setTargetAtTime(e.high_shelf_db, t, 0.01);
  }

  /** Play `url`, which holds the recording from `start` to `end`, beginning `from` (recording time). */
  play(url: string, start: number, end: number, from = start) {
    const ctx = this.graph();
    wake(ctx);
    const same = this.audio.src.endsWith(url);
    if (!same) {
      this.pending = true;
      this.audio.src = url;
      this.set({ start, end, loading: true, playing: false, error: null });
    }
    this.audio.currentTime = Math.max(0, from - start);
    this.audio.play().catch((e) => {
      // The browser won't play without a click first: not loading, then. (Stopped by another stretch: that one is.)
      if (e instanceof DOMException && e.name === "NotAllowedError") this.settle({ playing: false });
    });
  }

  pause() {
    this.pending = false;
    this.audio.pause();
    this.set({ loading: false });     // a stretch still loading won't start
  }

  stop() {
    this.pending = false;
    this.audio.pause();
    this.audio.removeAttribute("src");
    this.audio.load();
    this.set({ playing: false, loading: false, start: 0, end: 0 });
  }

  /** Where playback is, in recording time, or null when stopped. */
  position(): number | null {
    if (!this.state.playing && !this.state.loading) return null;
    return this.state.start + this.audio.currentTime;
  }

  get lastPosition(): number {
    return this.state.start + this.audio.currentTime;
  }
}

export const player = new Player();

export function usePlayer(): PlayerState {
  return useSyncExternalStore(player.subscribe, () => player.state);
}
