// The close-ups: under the waveform's controls, each track's start and end, ten seconds across with the edge in the
// middle. One is pressed to go there and hear it, and J and K go through them.

import { useEffect, useRef, useState } from "react";
import type { Peaks, PlanTrack } from "./api";
import { colours, setup, useWidth } from "./canvas";
import { CLOSE_UP_S, closeUp, edgeAt, edgesOf, type Edge, type EdgeAt, type EdgeRef } from "./edges";
import { clock } from "./format";
import { Key } from "./keys";
import { useTheme } from "./theme";
import { trackNumber } from "./tracks";
import { cx, help, Icon } from "./ui";
import { drawGaps, drawWave } from "./wave";

const KEY = "leadertape.close-ups";
const HEIGHT = 54;

function storedOpen(): boolean {
  try {
    return localStorage.getItem(KEY) !== "folded";
  } catch {
    return true;                                 // private browsing: open, and not remembered
  }
}

/** Whether the close-ups are open, kept for the app: folded on one rip, they're folded on the next. */
export function useCloseUpsOpen(): [boolean, (open: boolean) => void] {
  const [open, setOpen] = useState(storedOpen);
  return [open, (next) => {
    try {
      localStorage.setItem(KEY, next ? "open" : "folded");
    } catch {
      /* not kept */
    }
    setOpen(next);
  }];
}

/** `problems`: the edges that a check is about. `draft`: one being nudged, not saved yet. */
export function CloseUps({ peaks, duration, tracks, selected, draft, problems, onPick }: {
  peaks: Peaks; duration: number; tracks: PlanTrack[]; selected: EdgeRef | null; draft: EdgeAt | null;
  problems: EdgeRef[]; onPick: (e: EdgeRef) => void;
}) {
  const row = useRef<HTMLDivElement>(null);
  // The selected one is kept in sight in the row, which scrolls sideways when there are more than fit. (Not with
  // scrollIntoView, which would scroll the page to it too.)
  useEffect(() => {
    const box = row.current;
    const el = selected && box?.querySelector<HTMLElement>(`[data-edge="${selected.track}-${selected.edge}"]`);
    if (!box || !el) return;
    const [a, b] = [box.getBoundingClientRect(), el.getBoundingClientRect()];
    if (b.left < a.left + 10) box.scrollBy({ left: b.left - a.left - 40 });
    else if (b.right > a.right - 10) box.scrollBy({ left: b.right - a.right + 40 });
  }, [selected?.track, selected?.edge]); // eslint-disable-line react-hooks/exhaustive-deps
  const live = draft ? tracks.map((t) => (t.index !== draft.track ? t
    : draft.edge === "start" ? { ...t, starts_at: draft.t } : { ...t, ends_at: draft.t })) : tracks;
  const edges = edgesOf(tracks);
  return (
    <div className="relative border-t border-ink bg-hover">
      <Key k="J" className="-top-2.5 left-1" />
      <Key k="K" className="-top-2.5 right-1" />
      <div ref={row} role="group" aria-label="Close-ups of each track's start and end" className="flex gap-2 overflow-x-auto px-2.5 py-2.5">
        {tracks.map((t) => (
          <div key={t.index} className="flex min-w-[150px] flex-1 border border-ink bg-panel">
            {edges.filter((e) => e.track === t.index).map((e) => (
              <CloseUp key={e.edge} peaks={peaks} duration={duration} tracks={live} track={live[t.index]} edge={e.edge}
                selected={selected?.track === t.index && selected.edge === e.edge}
                problem={problems.some((p) => p.track === t.index && p.edge === e.edge)} onPick={() => onPick(e)} />
            ))}
          </div>
        ))}
      </div>
    </div>
  );
}

function CloseUp({ peaks, duration, tracks, track, edge, selected, problem, onPick }: {
  peaks: Peaks; duration: number; tracks: PlanTrack[]; track: PlanTrack; edge: Edge; selected: boolean; problem: boolean;
  onPick: () => void;
}) {
  const box = useRef<HTMLSpanElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const width = useWidth(box);
  const { scheme } = useTheme();
  const at = edgeAt(track, edge);
  const set = edge === "start" ? track.start_set : track.end_set;
  useEffect(() => {
    if (!canvas.current || !width) return;
    const c = colours();
    const ctx = setup(canvas.current, width, HEIGHT);
    const { t0, t1 } = closeUp(at);
    drawGaps(ctx, tracks, duration, t0, t1, width, HEIGHT);
    drawWave(ctx, peaks, tracks, t0, t1, width, 2, HEIGHT - 4);
    const x = Math.round(width / 2);
    ctx.fillStyle = selected ? c.accent : c.ink;
    if (selected) ctx.fillRect(x - 1, 0, 2, HEIGHT);
    else if (set) ctx.fillRect(x, 0, 1, HEIGHT);
    else for (let y = 0; y < HEIGHT; y += 6) ctx.fillRect(x, y, 1, 4);
  }, [peaks, duration, tracks, at, set, selected, width, scheme]);
  const name = `${trackNumber(track)} ${edge}`;
  return (
    <button type="button" onClick={onPick} data-edge={`${track.index}-${edge}`} aria-pressed={selected}
      aria-label={problem ? `${name}, something to check` : name}
      {...help(`Hear where “${track.title}” ${edge}s, at ${clock(at, 1)}. ${CLOSE_UP_S} seconds, with the ${edge} in the middle.`)}
      className={cx("group relative min-w-0 flex-1 text-xs hover:bg-hover", edge === "end" && "border-l border-ink",
        !track.make && "text-mute",
        selected && "z-1 outline-2 outline-accent")}>
      <span ref={box} className="relative block overflow-hidden border-b border-line" style={{ height: HEIGHT }}>
        <canvas ref={canvas} className="absolute inset-0" />
      </span>
      <span className="flex h-[19px] items-center justify-center gap-1.5 whitespace-nowrap">
        {problem && <Icon name="alert" className="size-3 shrink-0 text-accent-ink" />}{name}
      </span>
    </button>
  );
}
