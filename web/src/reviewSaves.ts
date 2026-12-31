// A rip's Review can have changes still waiting for the keys or the scroll wheel to rest, as well as saves
// on their way. Make files needs both, including any save started by another (a cover or a file name).

import { createContext } from "react";

export class ReviewSaves {
  private waiting = new Set<() => void>();
  private pending: Promise<boolean> | null = null;

  /** Send after a pause, or when Make is pressed, whichever comes first. Without a delay, only on Make.
   * Returns how to cancel it. */
  later(send: () => void, ms?: number) {
    const cancel = () => {
      clearTimeout(timer);
      this.waiting.delete(now);
    };
    const now = () => { cancel(); send(); };
    const timer = ms === undefined ? undefined : setTimeout(now, ms);
    this.waiting.add(now);
    return cancel;
  }

  /** Keep every answer until the last one arrives, so a quick refusal isn't lost behind a slower save. */
  track(save: Promise<boolean>) {
    const pending = this.pending ? Promise.all([this.pending, save]).then(([a, b]) => a && b) : save;
    this.pending = pending;
    void pending.then(() => { if (this.pending === pending) this.pending = null; });
    return save;
  }

  /** Send what's waiting and wait for every answer. A refused edit stays here for another try. */
  async flush(): Promise<boolean> {
    do {
      for (const send of [...this.waiting]) send();
      if (this.pending && !await this.pending) return false;
    } while (this.pending || this.waiting.size);
    return true;
  }
}

/** Also reaches the inspector and its foot. Outside Review (the names in Settings) there's no make to wait. */
export const Saves = createContext<ReviewSaves | null>(null);
