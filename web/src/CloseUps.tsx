// The close-ups: under the waveform's controls, each track's start and end, ten seconds across with the edge in the
// middle, and one of the two together where a track runs straight into the next. One is pressed to go there and hear it,
// and J and K go through them.

import { useEffect, useRef, useState } from "react";
import type { Peaks, PlanTrack } from "./api";
import { colours, setup, useWidth } from "./canvas";
import { CLOSE_UP_S, closeUp, edgeAt, edgesOf, runs, runsInto, withEdgeAt, type Edge, type EdgeAt, type EdgeRef } from "./edges";
import { clock } from "./format";
import { Key } from "./keys";
import { useTheme } from "./theme";
import { trackNumber } from "./tracks";
import { cx, help, Icon } from "./ui";
import { drawGaps, drawWave } from "./wave";

const KEY = "leadertape.close-ups";
const HEIGHT = 54, LABEL_H = 19;
const START_W = 75, INTO_W = 35;                 // the least room each has: "A1 start", and as much more for "A10 into A11"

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

/** `problems`: the edges that a check is about. `draft`: one being nudged, not saved yet. `joins`: where one recording ends and
 * the next begins (s). */
export function CloseUps({ peaks, duration, tracks, joins, selected, draft, problems, onPick }: {
  peaks: Peaks | null; duration: number; tracks: PlanTrack[]; joins: number[]; selected: EdgeRef | null; draft: EdgeAt | null;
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
  }, [selected?.track, selected?.edge, peaks]); // eslint-disable-line react-hooks/exhaustive-deps
  const live = draft ? withEdgeAt(tracks, draft, draft.t) : tracks;
  const edges = edgesOf(tracks);
  return (
    // Lay out the row while the drawing loads too, including its scrollbar, without offering any of its buttons.
    <div className={cx("relative border-t border-ink bg-hover", !peaks && "invisible")} inert={!peaks}>
      <Key k="J" className="-top-2.5 left-1" />
      <Key k="K" className="-top-2.5 right-1" />
      <div ref={row} role="group" aria-label="In / Outs for each track's start and end" className="flex gap-2 overflow-x-auto px-3 py-2">
        {runs(tracks).map((run) => (
          <div key={run[0].index} className="flex border border-ink bg-panel"
            style={{ flex: `${run.length + 1} 0 ${run.length * (START_W + INTO_W) + START_W - INTO_W}px` }}>
            {peaks ? edges.filter((e) => run.some((t) => t.index === e.track)).map((e) => (
              <CloseUp key={`${e.track}-${e.edge}`} peaks={peaks} duration={duration} joins={joins} tracks={live} track={live[e.track]} edge={e.edge}
                selected={selected?.track === e.track && selected.edge === e.edge}
                problem={problems.some((p) => p.track === e.track && p.edge === e.edge)} onPick={() => onPick(e)} />
            )) : <div style={{ height: HEIGHT + LABEL_H }} />}
          </div>
        ))}
      </div>
    </div>
  );
}

function CloseUp({ peaks, duration, joins, tracks, track, edge, selected, problem, onPick }: {
  peaks: Peaks; duration: number; joins: number[]; tracks: PlanTrack[]; track: PlanTrack; edge: Edge; selected: boolean; problem: boolean;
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
    ctx.fillStyle = c.ink;
    for (const t of joins) if (t > t0 && t < t1) ctx.fillRect(Math.round(((t - t0) / (t1 - t0)) * width), 0, 1, HEIGHT);
    const x = Math.round(width / 2);
    ctx.fillStyle = selected ? c.accent : c.ink;
    if (selected) ctx.fillRect(x - 1, 0, 2, HEIGHT);
    else if (set) ctx.fillRect(x, 0, 1, HEIGHT);
    else for (let y = 0; y < HEIGHT; y += 6) ctx.fillRect(x, y, 1, 4);
  }, [peaks, duration, joins, tracks, at, set, selected, width, scheme]);
  // (Where one runs straight into the next, it's the next's start, and stands for both.)
  const from = edge === "start" && track.index > 0 && runsInto(tracks, track.index - 1) ? tracks[track.index - 1] : null;
  const name = from ? `${trackNumber(from)} into ${trackNumber(track)}` : `${trackNumber(track)} ${edge}`;
  return (
    <button type="button" onClick={onPick} data-edge={`${track.index}-${edge}`} aria-pressed={selected}
      aria-label={problem ? `${name}, something to check` : name}
      {...help(from ? `Hear “${from.title}” run into “${track.title}”, at ${clock(at, 1)}. ${CLOSE_UP_S} seconds, with that in the middle.`
        : `Hear where “${track.title}” ${edge}s, at ${clock(at, 1)}. ${CLOSE_UP_S} seconds, with the ${edge} in the middle.`)}
      className={cx("group relative min-w-0 flex-1 text-xs hover:bg-hover", (edge === "end" || from) && "border-l border-ink",
        !track.make && !from?.make && "text-mute",
        selected && "z-1 outline-2 outline-accent")}>
      <span ref={box} className="relative block overflow-hidden border-b border-line" style={{ height: HEIGHT }}>
        <canvas ref={canvas} className="absolute inset-0" />
      </span>
      <span className="flex items-center justify-center gap-1.5 whitespace-nowrap" style={{ height: LABEL_H }}>
        {problem && <Icon name="alert" className="size-3 shrink-0 text-accent-ink" />}{name}
      </span>
    </button>
  );
}
