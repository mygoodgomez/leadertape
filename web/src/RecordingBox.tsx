// A rip's recording before its tracks are ID'd, and while they are, in a box of its own: its waveform, to play.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, type FoundTrack, type Job, type Peaks, type RecordingInfo } from "./api";
import { setup, useWidth } from "./canvas";
import { duration } from "./format";
import { MeterBars, useMeter } from "./Meter";
import { player, usePlayer } from "./player";
import { useTheme } from "./theme";
import { cx, help, Icon, Section, Spinner } from "./ui";
import { drawWave } from "./wave";

const STRETCH = 30;          // (s) the recording is played a stretch at a time, one after another
const AHEAD = 10;            // (s) before a stretch ends, the next is asked for, so it's ready
const WAVE_H = 64;
const TALL_H = 190;          // while its tracks are ID'd: the waveform is what the page is about

/** What ID'ing puts in the box: the line that crosses the waveform (`looking`: over and over, as a spinner turns; or
 * how far along it is, 0–1), a flag for each track that has landed, and what's under the waveform beside the play
 * button, and below that. */
export interface Working {
  title: string; line: "looking" | number | null; tracks: FoundTrack[]; foot: ReactNode; under?: ReactNode;
}

/** "96 kHz, 24-bit", "44.1 kHz" */
function format(info: RecordingInfo) {
  const khz = info.sample_rate / 1000;
  return `${Number.isInteger(khz) ? khz : khz.toFixed(1)} kHz${info.bits ? `, ${info.bits}-bit` : ""}`;
}

/** The "Recording" box of a rip whose tracks aren't ID'd yet: the whole recording's waveform with a
 * play button, how long it is and its format in the title bar. Click in the waveform to play from there; it
 * plays on to the end, a stretch at a time (the next asked for before this one ends), as it is (no EQ), with an
 * orange line where it's got to. `working`: its tracks are being ID'd. It's the same box then, so what's playing
 * plays on. */
export function RecordingBox({ job, working }: { job: Job; working?: Working }) {
  const { scheme } = useTheme();     // light or dark: the canvas draws in the page's colours
  const [info, setInfo] = useState<RecordingInfo | null>(null);
  const [peaks, setPeaks] = useState<Peaks | null>(null);
  const [failed, setFailed] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box);
  const canvas = useRef<HTMLCanvasElement>(null);
  const line = useRef<HTMLDivElement>(null);
  const crossing = useRef<HTMLDivElement>(null);
  const height = working ? TALL_H : WAVE_H;
  const state = usePlayer();
  const mine = useRef(false);
  const length = info?.duration ?? job.length ?? 0;
  const on = mine.current && (state.playing || state.loading);
  // While it sounds (not while a stretch loads), the button is a meter of it; under the pointer, the pause.
  const bars = useMeter(player.levels, mine.current && state.playing && !state.loading);

  useEffect(() => {
    let live = true;
    setFailed(false);
    api.recording(job.id).then((i) => live && setInfo(i)).catch(() => {});
    api.peaks(job.id).then((p) => live && setPeaks(p)).catch(() => live && setFailed(true));
    return () => { live = false; };
  }, [job.id, job.recording]);

  // Leaving the page stops what it played.
  useEffect(() => () => {
    if (mine.current) player.stop();
  }, []);

  useEffect(() => {
    if (!canvas.current || !width) return;
    const ctx = setup(canvas.current, width, height);
    const edge = working ? 10 : 4;
    if (peaks && length) drawWave(ctx, peaks, null, 0, length, width, edge, height - 2 * edge);
  }, [peaks, width, length, scheme, height]); // eslint-disable-line react-hooks/exhaustive-deps

  const stretch = (t: number): [number, number] => {
    const a = Math.max(0, Math.min(t, length));
    return [a, Math.min(length, a + STRETCH)];
  };
  const playFrom = (t: number) => {
    const [a, b] = stretch(t);
    if (b - a < 0.05) return;
    mine.current = true;
    player.setEq(null);              // as it is: not through the review's EQ
    player.play(api.audioUrl(job.id, a, b), a, b, a);
  };
  const toggle = () => {
    if (on) return player.pause();
    const last = mine.current && state.end ? player.lastPosition : 0;
    playFrom(last < length - 0.25 ? last : 0);
  };

  // A stretch played to its end: the next one, until the recording's end.
  const was = useRef(false);
  useEffect(() => {
    const going = state.playing || state.loading;
    if (mine.current && was.current && !going && !state.error && state.end < length - 0.05
        && player.lastPosition >= state.end - 0.25) playFrom(state.end);
    was.current = going;
  }, [state]); // eslint-disable-line react-hooks/exhaustive-deps

  // Where it's got to, every frame; and, near a stretch's end, the next asked for, so the server has it made
  // by then (only the answer's start is waited for: the slice is made before it).
  const asked = useRef<string | null>(null);
  useEffect(() => {
    let raf = 0;
    const draw = () => {
      const at = mine.current ? player.position() : null;
      if (line.current) {
        line.current.style.display = at === null || !length ? "none" : "block";
        if (at !== null && length) line.current.style.left = `calc(${(Math.min(at, length) / length) * 100}% - 1px)`;
      }
      if (crossing.current) crossing.current.style.visibility = at === null ? "visible" : "hidden";    // (one line at a time)
      const { playing, end } = player.state;
      if (at !== null && playing && end < length - 0.05 && at > end - AHEAD) {
        const [a, b] = stretch(end);
        const next = api.audioUrl(job.id, a, b);
        if (asked.current !== next) {
          asked.current = next;
          const stop = new AbortController();
          fetch(next, { signal: stop.signal }).then(() => stop.abort()).catch(() => {});
        }
      }
      raf = requestAnimationFrame(draw);
    };
    raf = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(raf);
  }, [length]); // eslint-disable-line react-hooks/exhaustive-deps

  const seek = (e: React.MouseEvent<HTMLDivElement>) => {
    const r = e.currentTarget.getBoundingClientRect();
    if (length && r.width) playFrom(((e.clientX - r.left) / r.width) * length);
  };
  const aside = [length ? duration(length) : null, info && format(info)].filter(Boolean).join(" // ");

  const play = (
    <button type="button" onClick={toggle} disabled={!length} aria-label={on ? "Pause" : "Play"}
      {...help(state.error && mine.current ? state.error : on ? "Pause" : "Play the recording")}
      className={cx("group grid shrink-0 place-items-center border-ink transition-colors disabled:text-mute",
        working ? "size-small border" : "w-11 border-r",
        on ? "bg-ink text-paper" : "enabled:hover:bg-ink enabled:hover:text-paper")}>
      {bars ? <MeterBars bars={bars} /> : <Icon name={on ? "pause" : "play"} className={working ? "size-3" : "size-4"} />}
    </button>
  );
  const percent = (t: number) => `${(Math.min(Math.max(t, 0), length) / length) * 100}%`;

  return (
    <Section title={working?.title ?? "Recording"} aside={working ? undefined : aside || undefined} bodyClassName="">
      {working && (
        <ol aria-label="Tracks found" className="relative h-[28px] overflow-hidden border-b border-ink text-sm">
          {length > 0 && working.tracks.map((t, i) => (
            <li key={i} className="flag-lands absolute inset-y-0 border-r border-panel bg-ink text-paper"
              style={{ left: percent(t.start), width: `calc(${percent(t.end)} - ${percent(t.start)})` }}>
              <span className="block truncate px-2 leading-[28px]" {...help(t.title, true)}>
                <b>{t.position || String(i + 1).padStart(2, "0")}</b> {t.title}
              </span>
            </li>
          ))}
        </ol>
      )}
      <div className="flex">
        {!working && play}
        <div ref={box} onClick={seek} data-testid="recording-wave" className="relative min-w-0 flex-1 cursor-pointer overflow-hidden"
          style={{ height }}>
          <canvas ref={canvas} className="block" />
          <div ref={line} aria-hidden className="pointer-events-none absolute inset-y-0 hidden w-0.5 bg-accent" />
          {peaks && working && working.line !== null && (
            <div ref={crossing} aria-hidden data-testid="crossing"
              className={cx("pointer-events-none absolute inset-y-0 w-0.5 bg-accent", working.line === "looking" && "crossing")}
              style={working.line === "looking" ? undefined : { left: `${working.line * 100}%` }} />
          )}
          {!peaks && (
            <span className="absolute inset-0 flex items-center justify-center gap-2 px-6 text-center text-sm text-mute">
              {failed ? "No waveform: the recording can't be read." : <><Spinner /> Drawing the waveform</>}
            </span>
          )}
        </div>
      </div>
      {working && <div className="flex items-center gap-3 border-t border-ink px-5 py-4">{play}{working.foot}</div>}
      {working?.under}
    </Section>
  );
}
