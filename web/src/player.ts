// One audio player for the whole page: it plays a stretch of the recording (a WAV slice from the server)
// and knows where in the recording it is. The sound goes through the EQ (a low shelf, a bell and a high
// shelf, the same filters ffmpeg applies when the files are made) and an analyser, so the page can change
// the EQ live and draw the spectrum.
//
// A stretch is fetched whole and decoded, and played from memory (an AudioBufferSourceNode), not by an <audio>
// element sent into the audio graph: in WebKit (Safari, and the Mac app's window) an element sent into it stops for a
// quarter of a second about a third of a second after each new stretch starts, and then carries on, so a click on
// the waveform stuttered. A stretch is at most 30 s of 16-bit WAV from this Mac: fetched and decoded at once.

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
  private listeners = new Set<() => void>();
  private ctx: AudioContext | null = null;
  private bands: { low: BiquadFilterNode; bell: BiquadFilterNode; high: BiquadFilterNode } | null = null;
  private eq: EqSettings = FLAT;
  /** The stretch: its address, and its sound once it's fetched and decoded. */
  private url: string | null = null;
  private buffer: AudioBuffer | null = null;
  /** What's sounding now, and the context's time when its `offset` (s into the stretch) was at the start. */
  private source: AudioBufferSourceNode | null = null;
  private startedAt = 0;
  private offset = 0;
  /** Each stretch asked for: one fetched after another was asked for is let go. */
  private asked = 0;
  private fetching: AbortController | null = null;
  /** The spectrum of what's playing, after the EQ; there once something has played. */
  analyser: AnalyserNode | null = null;
  /** The same, quick to follow, for a play button's meter (Meter.tsx): the spectrum's is smoothed for drawing. */
  levels: AnalyserNode | null = null;
  state: PlayerState = { playing: false, loading: false, start: 0, end: 0, error: null };

  private set(change: Partial<PlayerState>) {
    this.state = { ...this.state, ...change };
    this.listeners.forEach((l) => l());
  }

  subscribe = (l: () => void) => {
    this.listeners.add(l);
    return () => this.listeners.delete(l);
  };

  /** The audio graph, made on the first play (browsers only allow sound after a click or key press). */
  private graph() {
    if (this.ctx) return this.ctx;
    this.ctx = new AudioContext();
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
    low.connect(bell).connect(high).connect(this.analyser).connect(this.levels).connect(this.ctx.destination);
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

  /** Play `url`, which holds the recording from `start` to `end`, beginning `from` (recording time). It sounds
   * once the stretch is fetched and decoded and the audio context runs: a browser that won't start it without a
   * click first (Safari) leaves the play button a play button again, not loading for ever. */
  play(url: string, start: number, end: number, from = start) {
    const ctx = this.graph();
    const woke = ctx.state === "running" ? Promise.resolve() : ctx.resume();
    this.halt();
    this.offset = Math.max(0, from - start);
    const n = ++this.asked;
    let refused = false;
    woke.catch(() => {
      refused = true;
      if (n === this.asked) this.set({ playing: false, loading: false });
    });
    const cached = url === this.url ? this.buffer : null;
    if (!cached) {
      this.fetching?.abort();
      this.fetching = new AbortController();
      this.url = url;
      this.buffer = null;
    }
    const stop = this.fetching;
    this.set({ start, end, loading: true, playing: false, error: null });
    const sound = cached ? Promise.resolve(cached) : fetch(url, { signal: stop!.signal })
      .then((r) => {
        if (!r.ok) throw new Error(String(r.status));
        return r.arrayBuffer();
      })
      .then((bytes) => ctx.decodeAudioData(bytes))
      .then((buffer) => {
        if (this.url === url) this.buffer = buffer;
        return buffer;
      });
    Promise.all([sound, woke])
      .then(([buffer]) => {
        if (n !== this.asked) return;          // another stretch was asked for meanwhile, or it was paused
        this.fetching = null;
        this.sound(buffer);
      })
      .catch(() => {
        if (n !== this.asked || refused || stop?.signal.aborted) return;
        this.fetching = null;
        this.url = null;
        this.set({ playing: false, loading: false, error: "Couldn't play this stretch." });
      });
  }

  /** The stretch, from `offset`, through the EQ. */
  private sound(buffer: AudioBuffer) {
    const ctx = this.ctx!;
    const source = ctx.createBufferSource();
    source.buffer = buffer;
    source.connect(this.bands!.low);
    source.onended = () => {
      if (this.source !== source) return;      // stopped for another, or paused
      this.source = null;
      this.offset = buffer.duration;
      this.set({ playing: false, loading: false });
    };
    this.offset = Math.min(this.offset, buffer.duration);
    this.source = source;
    this.startedAt = ctx.currentTime;
    source.start(0, this.offset);
    this.set({ playing: true, loading: false, error: null });
  }

  /** Stops what's sounding, keeping where it got to. */
  private halt() {
    const source = this.source;
    if (!source) return;
    this.offset = this.at();
    this.source = null;
    source.onended = null;
    try {
      source.stop();
    } catch {
      // (not started yet: nothing to stop)
    }
    source.disconnect();
  }

  /** Where in the stretch it is, in s. */
  private at(): number {
    if (!this.source || !this.ctx || !this.buffer) return this.offset;
    return Math.min(this.buffer.duration, this.offset + Math.max(0, this.ctx.currentTime - this.startedAt));
  }

  pause() {
    this.asked++;                     // a stretch still loading won't start
    this.fetching?.abort();
    this.fetching = null;
    if (!this.buffer) this.url = null;
    this.halt();
    this.set({ playing: false, loading: false });
  }

  stop() {
    this.asked++;
    this.fetching?.abort();
    this.fetching = null;
    this.halt();
    this.url = null;
    this.buffer = null;
    this.offset = 0;
    this.set({ playing: false, loading: false, start: 0, end: 0 });
  }

  /** Where playback is, in recording time, or null when stopped. */
  position(): number | null {
    if (!this.state.playing && !this.state.loading) return null;
    return this.state.start + this.at();
  }

  get lastPosition(): number {
    return this.state.start + this.at();
  }
}

export const player = new Player();

export function usePlayer(): PlayerState {
  return useSyncExternalStore(player.subscribe, () => player.state);
}
