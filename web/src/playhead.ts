// Where the playhead is, for what's written about it on the page (the waveforms draw their own).

import { useEffect, useState } from "react";
import { player } from "./player";

/** Where the playhead is (s, recording), to `digits` places, followed as it plays; null until something has played. */
export function usePlayhead(digits = 1): number | null {
  const [at, setAt] = useState<number | null>(null);
  useEffect(() => {
    let raf = 0, last = "";
    const tick = () => {
      const t = player.state.end ? player.lastPosition : null;
      const key = t === null ? "" : t.toFixed(digits);
      if (key !== last) {
        last = key;
        setAt(t);
      }
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  }, [digits]);
  return at;
}
