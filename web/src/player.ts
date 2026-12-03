// One audio player for the whole page: it plays a stretch of the recording (a WAV slice from the server)
// and knows where in the recording it is.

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

  /** Play `url`, which holds the recording from `start` to `end`, beginning `from` (recording time). */
  play(url: string, start: number, end: number, from = start) {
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
