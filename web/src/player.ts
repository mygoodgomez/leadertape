// One audio player for the whole page: it plays a stretch of the recording (a WAV slice from the server)
// and knows where in the recording it is. The sound goes through the EQ (a high shelf, the same filter
// ffmpeg applies when the MP3s are made) and an analyser, so the page can change the EQ live and draw
// the spectrum.

import { useSyncExternalStore } from "react";

export interface PlayerState {
  playing: boolean;
  loading: boolean;
  start: number;      // recording time of the slice's first sample
  end: number;
  error: string | null;
}

class Player {
  private audio = new Audio();
  private listeners = new Set<() => void>();
  private ctx: AudioContext | null = null;
  private shelf: BiquadFilterNode | null = null;
  private eq = { hz: 6000, db: 0 };
  /** The spectrum of what's playing, after the EQ; there once something has played. */
  analyser: AnalyserNode | null = null;
  state: PlayerState = { playing: false, loading: false, start: 0, end: 0, error: null };

  constructor() {
    this.audio.preload = "auto";
    this.audio.onplaying = () => this.set({ playing: true, loading: false });
    this.audio.onpause = () => this.set({ playing: false, loading: false });
    this.audio.onended = () => this.set({ playing: false, loading: false });
    this.audio.onerror = () => this.set({ playing: false, loading: false, error: "Couldn't play this stretch." });
  }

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
    const source = this.ctx.createMediaElementSource(this.audio);
    this.shelf = this.ctx.createBiquadFilter();
    this.shelf.type = "highshelf";
    this.analyser = this.ctx.createAnalyser();
    this.analyser.fftSize = 8192;
    this.analyser.smoothingTimeConstant = 0.85;
    source.connect(this.shelf).connect(this.analyser).connect(this.ctx.destination);
    this.setEq(this.eq.hz, this.eq.db);
    return this.ctx;
  }

  /** The high shelf to hear: 0 dB is flat. Takes effect at once, even mid-play. */
  setEq(hz: number, db: number) {
    this.eq = { hz, db };
    if (!this.shelf || !this.ctx) return;
    this.shelf.frequency.setTargetAtTime(hz, this.ctx.currentTime, 0.01);
    this.shelf.gain.setTargetAtTime(db, this.ctx.currentTime, 0.01);
  }

  /** Play `url`, which holds the recording from `start` to `end`, beginning `from` (recording time). */
  play(url: string, start: number, end: number, from = start) {
    const ctx = this.graph();
    if (ctx.state === "suspended") ctx.resume().catch(() => {});
    const same = this.audio.src.endsWith(url);
    if (!same) {
      this.audio.src = url;
      this.set({ start, end, loading: true, playing: false, error: null });
    }
    this.audio.currentTime = Math.max(0, from - start);
    this.audio.play().catch(() => {});
  }

  pause() {
    this.audio.pause();
  }

  stop() {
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
