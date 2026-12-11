// Recording: from the audio interface, a whole record side after side, into the to-process folder, with advice
// while it records. Set up and Record on New rip (or on a rip waiting for its take); the take then shows on its
// rip. The recording happens in the server (see src/vinylrip/server/recorder.py), so it carries on if this page
// is closed, and a phone (with --lan) can be the remote at the turntable.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { refreshActivity, useActivity, useTakeSeconds } from "./activity";
import { ActionBar } from "./frame";
import { useLiveCheck, type Listening } from "./listening";
import { choiceKept, findDevice, keptIsHere, khz, savedChoice, useInterfaces, willRecordFrom, type InputChoice } from "./interfaces";
import {
  api, problem, setOnline, type InputDevice, type Job, type LiveState, type RecordMessage, type RecordMessages,
  type RecordMeter, type RecordSnapshot, type RecordStatus, type RecordWave,
} from "./api";
import { useTheme } from "./theme";
import { ReleaseInfoField, sendable, type useRipTracklist } from "./Tracklist";
import {
  BRACKETED, Brackets, Button, Callout, Icon, Label, Section, Select, Spinner, StatusChip, colours, cx, dayAndTime, duration,
  num, size,
} from "./ui";

const STATES: Record<LiveState, string> = {
  waiting: "Waiting for the needle",
  lead_in: "Lead-in",
  playing: "Playing",
  between: "Between tracks",
  run_out: "Run-out",
  needle_up: "Needle up",
};

const FLOOR_DB = -60;                 // the meters' and waveform's lowest level
const TARGET: [number, number] = [-12, -6];   // where the loudest parts should peak (levels.TARGET)
const HOLD_MS = 2000;                 // how long a meter holds its peak
const WAVE_POINTS = 3000;             // as the server's Wave: past this, two points become one
const FRAME_S = 0.05;                 // a meter frame
const BYTES_PER_SAMPLE = 3;           // 24-bit
const RUN_OUT_S = 20;                 // (s) of only groove noise after the music: the side has finished (live.RUN_OUT_S)

// --- the take, as the server tells it ----------------------------------------------------------------

/** The take's waveform, kept as the server keeps it (recorder.Wave), from the frames it sends. */
function addToWave(w: RecordWave, peak: number) {
  if (w.frames % w.per === 0) w.points.push(peak);
  else w.points[w.points.length - 1] = Math.max(w.points[w.points.length - 1], peak);
  w.frames += 1;
  if (w.points.length > WAVE_POINTS) {
    const halved: number[] = [];
    for (let i = 0; i < w.points.length; i += 2) halved.push(Math.max(...w.points.slice(i, i + 2)));
    w.points = halved;
    w.per *= 2;
  }
}

interface Channel { level: number; hold: number; holdAt: number; clip: boolean }

function nextMeters(prev: Channel[], m: RecordMeter): Channel[] {
  const now = Date.now();
  return m.clip.map((clipped, ch) => {
    const level = Math.max(...m.peaks.map((p) => p[ch] ?? -Infinity));
    const p = prev[ch] ?? { level: -Infinity, hold: -Infinity, holdAt: 0, clip: false };
    const hold = level >= p.hold || now - p.holdAt > HOLD_MS;
    return { level, hold: hold ? level : p.hold, holdAt: hold ? now : p.holdAt, clip: p.clip || clipped };
  });
}

/** The take: its status, waveform and meters, live from /api/record/events. */
export function useTake() {
  const [status, setStatus] = useState<RecordStatus | null>(null);
  const [meters, setMeters] = useState<Channel[]>([]);
  const wave = useRef<RecordWave>({ points: [], per: 1, frames: 0 });
  const [, setDrawn] = useState(0);

  useEffect(() => {
    const es = new EventSource("/api/record/events");
    es.onopen = () => setOnline(true);
    es.addEventListener("snapshot", (e) => {
      const { wave: w, seq: _seq, ...rest } = JSON.parse((e as MessageEvent).data) as RecordSnapshot;
      wave.current = { ...w, points: [...w.points] };
      setStatus(rest);
      setDrawn((n) => n + 1);
    });
    es.addEventListener("status", (e) => {
      const s = JSON.parse((e as MessageEvent).data) as RecordStatus;
      if (s.phase === "starting") {                     // a new take: a new waveform and meters
        wave.current = { points: [], per: 1, frames: 0 };
        setMeters([]);
      }
      setStatus(s);
    });
    es.addEventListener("messages", (e) => {
      const m = JSON.parse((e as MessageEvent).data) as RecordMessages;
      setStatus((s) => s && { ...s, messages: m.messages, state: m.state });
    });
    es.addEventListener("meter", (e) => {
      const m = JSON.parse((e as MessageEvent).data) as RecordMeter;
      m.peaks.forEach((p) => addToWave(wave.current, Math.max(...p)));
      setMeters((prev) => nextMeters(prev, m));
      setDrawn((n) => n + 1);
    });
    es.onerror = () => {
      if (es.readyState === EventSource.CONNECTING) setOnline(false);
    };
    return () => es.close();
  }, []);

  return { status, meters, wave: wave.current, setStatus, resetClips: () => setMeters((ms) => ms.map((c) => ({ ...c, clip: false }))) };
}

// --- choosing the input ------------------------------------------------------------------------------


/** The interfaces there are now (asked afresh, so an interface just plugged in shows; see interfaces.ts). */
export function useInputs() {
  return useInterfaces({ fresh: true });
}


/** The interface, which pair of its inputs, and the sample rate, side by side. `fallback`: the interface shown is
 * only the one "Record" falls back on (none kept, or the kept one unplugged), so choosing it keeps it. */
export function InputPicker({ devices, value, onChange, disabled = false, fallback = false }: {
  devices: InputDevice[]; value: InputChoice; onChange: (c: InputChoice) => void; disabled?: boolean; fallback?: boolean;
}) {
  const dev = findDevice(devices, value);
  const pairs = dev ? Math.max(1, Math.floor(dev.channels / 2)) : 1;
  const key = (d: InputDevice) => `${d.hostapi}\u0000${d.name}`;
  const twice = (d: InputDevice) => devices.filter((x) => x.name === d.name).length > 1;
  const inputs = dev?.channels === 1 ? [{ value: 1, label: "Input 1" }]
    : Array.from({ length: pairs }, (_, k) => 2 * k + 1).map((f) => ({ value: f, label: `Inputs ${f}–${f + 1}` }));
  const rates = dev ? [
    { value: 0, label: `${khz(dev.default_rate)}, as the interface is set`, short: khz(dev.default_rate) },
    ...dev.rates.filter((r) => r !== dev.default_rate).map((r) => ({ value: r, label: khz(r) })),
  ] : [];
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)_minmax(0,9rem)] gap-2">
        <Select label="Interface" disabled={disabled} value={dev ? key(dev) : null} placeholder="Choose the audio interface" repick={fallback}
          options={devices.map((d) => ({
            value: key(d), label: twice(d) ? `${d.name} · ${d.hostapi}` : d.name,
            note: d.default ? "the Mac's default input" : undefined,
          }))}
          onChange={(k) => {
            const d = devices.find((x) => key(x) === k);
            if (d) onChange({ device: d.name, hostapi: d.hostapi, first: 1, rate: null });
          }} />
        <Select label="Inputs" disabled={disabled || !dev} value={dev ? value.first : null} options={inputs}
          onChange={(first) => onChange({ ...value, first })} />
        <Select label="Sample rate" disabled={disabled || !dev} value={dev ? value.rate ?? 0 : null} options={rates}
          onChange={(r) => onChange({ ...value, rate: r || null })} />
      </div>
      {dev && dev.channels === 1 && <p className="text-xs text-mute">This interface has one input: it records one channel.</p>}
      {dev && value.rate !== null && value.rate !== dev.default_rate && (
        <p className="text-xs text-mute">
          The interface is set to {khz(dev.default_rate)}. Recording at {khz(value.rate)} sets it to that, for every app using it, until it's set back (in Audio MIDI Setup).
        </p>
      )}
    </div>
  );
}

// --- the meters and the waveform ---------------------------------------------------------------------

function pos(db: number) {
  return Math.min(1, Math.max(0, (db - FLOOR_DB) / -FLOOR_DB));
}

/** One channel: its level, the peak held, the target band, and a clip light (red, as on any meter). */
function Meter({ label, ch, onResetClip }: { label: string; ch: Channel | undefined; onResetClip: () => void }) {
  const level = ch ? pos(ch.level) : 0;
  const hold = ch && Number.isFinite(ch.hold) ? pos(ch.hold) : null;
  return (
    <div className="flex items-center gap-2">
      <span className="w-3 text-xs text-mute">{label}</span>
      <div className="relative h-4 flex-1 border border-ink bg-paper">
        <div aria-hidden className="absolute inset-y-0 border-x border-dashed border-accent bg-accent-soft"
          style={{ left: `${pos(TARGET[0]) * 100}%`, width: `${(pos(TARGET[1]) - pos(TARGET[0])) * 100}%` }} />
        <div className="absolute inset-y-px left-px transition-[width] duration-100 ease-linear"
          style={{ width: `calc(${level * 100}% - 2px)`, backgroundImage: "repeating-linear-gradient(to right, var(--ink) 0 3px, transparent 3px 5px)" }} />
        {hold !== null && hold > 0 && <div className="absolute inset-y-0 w-0.5 bg-accent" style={{ left: `calc(${hold * 100}% - 1px)` }} />}
      </div>
      <span className="tabular w-12 text-right text-xs">{ch && Number.isFinite(ch.hold) && ch.hold > FLOOR_DB ? num(ch.hold) : "−∞"}</span>
      <button type="button" onClick={onResetClip} title={ch?.clip ? "It reached the top: clipped. Click to reset." : "Lights when it clips"}
        aria-label={`${label} clip light${ch?.clip ? ": clipped" : ""}`}
        className={cx("size-4 shrink-0 border", ch?.clip ? "border-clip bg-clip" : "border-line-strong bg-panel")} />
    </div>
  );
}

function Scale() {
  const marks = [-60, -48, -36, -24, -12, -6, 0];
  return (
    <div className="flex items-center gap-2" aria-hidden>
      <span className="w-3" />
      <div className="relative h-3 flex-1 text-[0.6rem] text-mute">
        {marks.map((m) => (
          <span key={m} className={cx("tabular absolute -translate-x-1/2", TARGET.includes(m) && "font-bold text-accent-ink")}
            style={{ left: `${pos(m) * 100}%` }}>{m === 0 ? "0" : num(m, 0)}</span>
        ))}
      </div>
      <span className="w-12 text-[0.6rem] tracking-[0.1em] text-mute">dBFS</span><span className="size-4" />
    </div>
  );
}

export function Meters({ channels, meters, onResetClips }: { channels: number; meters: Channel[]; onResetClips: () => void }) {
  const labels = channels === 1 ? ["M"] : ["L", "R"];
  return (
    <div className="space-y-1.5">
      {labels.map((l, i) => <Meter key={l} label={l} ch={meters[i]} onResetClip={onResetClips} />)}
      <Scale />
    </div>
  );
}

// The waveform shows the last WINDOW_S of the take. New audio is drawn at Now, NOW_AT of the way across, and slides
// left; what's right of Now stays empty.
const WINDOW_S = 6 * 60;
const NOW_AT = 0.84;

/** Horizontal hairlines, one device pixel every three, in a colour: the quiet detail's fill (as Waveform's). */
function hatch(ctx: CanvasRenderingContext2D, colour: string) {
  const dpr = window.devicePixelRatio || 1;
  const tile = document.createElement("canvas");
  tile.width = 1;
  tile.height = 3;
  const t = tile.getContext("2d")!;
  t.fillStyle = colour;
  t.fillRect(0, 0, 1, 1);
  const pattern = ctx.createPattern(tile, "repeat")!;
  pattern.setTransform(new DOMMatrix().scale(1 / dpr));
  return pattern;
}

/** The last six minutes of the take, drawn as the rip's waveform is: the loudest peak in each pixel's time, solid in
 * proportion to full scale, with the quiet detail (the meters' dB scale) behind it in hairlines. The newest audio is
 * at Now ("End" once it's stopped) and slides left; until six minutes have passed, it starts at a dashed "Record
 * pressed". A minute's time under each minute. */
function TakeWave({ wave, ended, height = 150 }: { wave: RecordWave; ended: boolean; height?: number }) {
  useTheme();   // redrawn (it draws on every render) in the page's colours when light or dark changes
  const ref = useRef<HTMLCanvasElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(0);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const ro = new ResizeObserver(() => setWidth(el.clientWidth));
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);
  const now = Math.floor(width * NOW_AT);                   // (px) Now: the audio is drawn in the columns left of it
  const perPx = now > 0 ? WINDOW_S / now : 1;               // (s) a pixel's time
  const total = wave.frames * FRAME_S;                      // (s) recorded
  const xOf = (t: number) => now - (total - t) / perPx;
  const pressed = xOf(0);
  const marks: [number, number][] = [];                     // each minute shown: [minute, x]
  for (let m = Math.max(0, Math.ceil((total - WINDOW_S) / 60)); m * 60 <= total; m++) marks.push([m, xOf(m * 60)]);

  useEffect(() => {
    const canvas = ref.current;
    if (!canvas || !width) return;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round(height * dpr);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height}px`;
    const ctx = canvas.getContext("2d")!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const c = colours();
    ctx.clearRect(0, 0, width, height);
    const mid = height / 2, half = mid - 6;
    ctx.fillStyle = c.line;                                  // a hairline at each minute
    for (const [, x] of marks) if (x >= 0) ctx.fillRect(Math.round(x), 0, 1, height);
    ctx.strokeStyle = c.line;                                // the band the loudest parts should peak in
    ctx.setLineDash([2, 3]);
    for (const db of TARGET) {
      const y = pos(db) * half;
      ctx.beginPath(); ctx.moveTo(0, mid - y); ctx.lineTo(now, mid - y); ctx.moveTo(0, mid + y); ctx.lineTo(now, mid + y); ctx.stroke();
    }
    ctx.setLineDash([]);
    // The loudest point in each column, from the points (each `per` frames) that fall in it.
    const cols = new Float64Array(now).fill(-Infinity);
    const secs = wave.per * FRAME_S;
    const first = Math.max(0, Math.floor((total - WINDOW_S) / secs) - 1);
    for (let i = first; i < wave.points.length; i++) {
      const a = Math.max(0, Math.floor(xOf(i * secs)));
      const b = Math.min(now, Math.max(a + 1, Math.ceil(xOf(Math.min((i + 1) * secs, total)))));
      for (let x = a; x < b; x++) cols[x] = Math.max(cols[x], wave.points[i]);
    }
    const detail = hatch(ctx, c.ink);
    for (let x = 0; x < now; x++) {
      if (!Number.isFinite(cols[x])) continue;
      const quiet = Math.max(0.5, pos(cols[x]) * half);
      const loud = Math.max(0.5, Math.min(1, 10 ** (cols[x] / 20)) * half);
      ctx.fillStyle = detail;
      ctx.fillRect(x, mid - quiet, 1, 2 * quiet);
      ctx.fillStyle = c.ink;
      ctx.fillRect(x, mid - loud, 1, 2 * loud);
    }
  });

  const label = "absolute text-[0.62rem] tracking-[0.15em] uppercase";
  return (
    <div>
      <div ref={box} className="relative" style={{ height }}>
        <canvas ref={ref} className="block" aria-label="The recording's waveform" data-now={now} />
        {pressed > 0 && (
          <>
            <span aria-hidden className="absolute inset-y-0 border-l border-dashed border-mute" style={{ left: Math.round(pressed) }} />
            <span className={cx(label, "bottom-2 text-ink-2 whitespace-nowrap", pressed < 120 ? "pl-2" : "-translate-x-full pr-2")}
              style={{ left: Math.round(pressed) }}>Record pressed</span>
          </>
        )}
        <span aria-hidden className="absolute inset-y-0 w-px bg-accent" style={{ left: now }} />
        <span className={cx(label, "top-2 pl-2 font-medium text-accent-ink")} style={{ left: now }}>{ended ? "End" : "Now"}</span>
      </div>
      <div className="relative h-7 border-t border-dotted border-line-strong" aria-hidden>
        {marks.map(([m, x]) => x >= 16 && x <= now - 16 && (
          <span key={m} className="tabular absolute top-1.5 -translate-x-1/2 text-[0.62rem] tracking-[0.1em] text-mute" style={{ left: x }}>
            {duration(m * 60)}
          </span>
        ))}
      </div>
    </div>
  );
}

// --- advice ------------------------------------------------------------------------------------------

/** The recorder's advice, each line with a warning (or a tick, when there's nothing to put right), each dismissable:
 * the side has finished (with Stop now and the auto-stop settings), what means starting the side again, what to fix
 * before the next record, and what's just so. Once it's stopping, only what's about the recording itself. */
function Notes({ status, recording, onDismiss, onStop }: {
  status: RecordStatus; recording: boolean; onDismiss: (id: string) => void; onStop: () => void;
}) {
  const messages = status.messages;
  const runOut = messages.find((m) => m.id === "run_out");
  const restart = messages.filter((m) => m.level === "restart");
  const fix = messages.filter((m) => m.level === "fix");
  const info = messages.filter((m) => m.level === "info" && m.id !== "run_out");
  const autoStop = status.stop_at_end && ` It stops by itself after ${inWords(status.stop_after_s)} of run-out groove.`;
  const dismiss = (m: RecordMessage) => (
    <button type="button" onClick={() => onDismiss(m.id)} aria-label="Dismiss" title="Dismiss"
      className="grid size-5 shrink-0 place-items-center text-faint hover:text-accent-ink"><Icon name="close" className="size-3" /></button>
  );
  const line = (m: RecordMessage, className?: string) => (
    <li key={m.id} className={cx("flex items-start gap-2", className)}>
      <Icon name="alert" className="mt-0.5 size-3.5 shrink-0" />
      <span className="min-w-0 flex-1">{m.text}</span>
      {m.id === "needle_up" && <Button variant="ghost" className="-my-1 h-6 text-xs" onClick={onStop} disabled={!recording}>Stop now</Button>}
      {dismiss(m)}
    </li>
  );
  return (
    <div aria-live="polite" className="space-y-4">
      {runOut && recording && (
        <Callout title="The record has ended" onDismiss={() => onDismiss(runOut.id)}>
          <p>Nothing but run-out groove for {inWords(RUN_OUT_S)}. Flip it and the recording carries on, or press “Stop”.{autoStop}</p>
          <p className="mt-3 flex flex-wrap gap-x-4 gap-y-1">
            <Button variant="ghost" className="-ml-1.5 h-6" onClick={onStop} disabled={!recording}>Stop now</Button>
            <a href="#/settings/recording" className={BRACKETED}><Brackets>Auto-stop settings</Brackets></a>
          </p>
        </Callout>
      )}
      {restart.length > 0 && (
        <div className="border border-accent bg-panel">
          <div className="flex items-center gap-2 border-b border-dashed border-accent px-3 py-1.5 text-xs font-medium tracking-[0.15em] text-accent-ink uppercase">
            <Icon name="alert" className="size-3.5" /> Start the side again
          </div>
          <ul className="space-y-2 px-3 py-2.5 text-sm text-accent-ink">
            {restart.map((m) => <li key={m.id} className="flex items-start gap-2"><span className="min-w-0 flex-1">{m.text}</span>{dismiss(m)}</li>)}
          </ul>
        </div>
      )}
      {fix.length > 0 && (
        <div>
          <Label className="mb-2">To fix before the next record</Label>
          <ul className="space-y-2 text-sm text-accent-ink">{fix.map((m) => line(m))}</ul>
        </div>
      )}
      <ul className="space-y-2 text-sm">
        {info.map((m) => line(m))}
        {!restart.length && !fix.length && (
          <li className="flex items-start gap-2"><Icon name="check" className="mt-0.5 size-3.5 shrink-0" />Nothing to put right so far</li>
        )}
      </ul>
      {recording && <p className="text-sm text-mute">Flip the record whenever you like. The recording carries on.{!runOut && autoStop}</p>}
    </div>
  );
}

// --- setting up ------------------------------------------------------------------------------------

const LINK = "underline decoration-dotted underline-offset-4 hover:text-ink";

/** The input to record from: the one last recorded from (kept in Settings), or the Mac's default input if that
 * isn't plugged in now. */
function useInputChoice() {
  const { devices, why, reload } = useInputs();
  const [choice, setChoice] = useState<InputChoice | null>(null);
  const [kept, setKept] = useState<InputChoice | null>(null);       // as Settings keeps it
  useEffect(() => {
    api.settings().then((s) => {
      setKept(savedChoice(s));
      setChoice((c) => c ?? savedChoice(s));
    }).catch(() => setChoice((c) => c ?? { device: null, hostapi: null, first: 1, rate: null }));
  }, []);
  const dev = devices && choice ? findDevice(devices, choice) : undefined;
  useEffect(() => {
    if (devices?.length && choice && !dev) setChoice(willRecordFrom(devices, choice)!.choice);
  }, [devices, choice, dev]);
  /** Chosen, and kept in Settings at once (as Settings' own picker does). */
  const choose = (c: InputChoice) => {
    setChoice(c);
    setKept(c);
    api.saveSettings({ record_device: c.device, record_hostapi: c.hostapi, record_first: c.first, record_rate: c.rate })
      .then(choiceKept).catch(() => {});
  };
  return { devices, why, reload, choice, setChoice, choose, kept, dev };
}

/** "Scarlett 2i2 · inputs 1–2 · 48 kHz" */
function inputLine(dev: InputDevice, c: InputChoice) {
  return [dev.name, dev.channels > 2 && `inputs ${c.first}–${c.first + 1}`, khz(c.rate ?? dev.default_rate)].filter(Boolean).join(" · ");
}

/** Set up and press Record, for a rip waiting for its take (New rip has RecordItNow, below). The input doesn't
 * listen until Record, or Check level. (`rip` not given: a new rip, as New rip was before its live meter.) `tracklist` is the tracklist's field; a new rip's text goes with
 * Record. Record waits while a rip's files are made (the two never run at once), or another take records. */
export function RecordPanel({ rip, tracklist, tracklistText, tracklistProblem, onRecording }: {
  rip?: Job; tracklist: ReactNode; tracklistText: string | null; tracklistProblem: string | null;
  onRecording: (job: string) => void;
}) {
  const { status, meters, setStatus, resetClips } = useTake();
  const { devices, why, reload, choice, setChoice, dev } = useInputChoice();
  const activity = useActivity();
  const [changing, setChanging] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  async function act(name: string, fn: () => Promise<RecordStatus>) {
    setBusy(name);
    setError(null);
    try {
      const s = await fn();
      setStatus(s);
      return s;
    } catch (e) {
      setError(problem(e));
      return null;
    } finally {
      setBusy(null);
    }
  }

  const start = async (mode: "check" | "record") => {
    const s = await act(mode, () => api.record({
      mode, device: choice?.device ?? null, hostapi: choice?.hostapi ?? null, first: choice?.first ?? 1,
      rate: choice?.rate ?? null, job: rip?.id ?? null,     // auto-stop: as Settings says
      tracklist_text: mode === "record" && !rip ? tracklistText : null,
    }));
    if (s?.job && mode === "record") {
      refreshActivity();
      onRecording(s.job);
    }
  };

  if (!status) return <div className="mt-16 flex justify-center text-mute"><Spinner /></div>;

  const phase = status.phase;
  const checking = status.mode === "check" && phase !== "idle";
  const elsewhere = status.mode === "record" && phase !== "idle" ? status.job : undefined;
  const making = activity?.running?.status === "rendering" ? activity.running : null;
  const waitFor = elsewhere !== undefined ? "Another rip is recording."
    : making ? "Recording waits while the files are made."
    : !dev ? "Choose the audio interface first." : tracklistProblem;
  const rate = choice?.rate ?? dev?.default_rate ?? 48000;
  const diskLeft = status.free_bytes / (rate * Math.min(2, dev?.channels ?? 2) * BYTES_PER_SAMPLE);

  return (
    <Section title="Record" aside={<DiskLeft seconds={diskLeft} />}>
      {error && <div className="mb-5"><Callout tone="red" title={error} onDismiss={() => setError(null)} /></div>}
      {/* What went wrong with the last take, said once (Record may have said it already). */}
      {status.error && phase === "idle" && status.error !== error && (
        <div className="mb-5"><Callout tone="red" title={status.error} onDismiss={() => api.clearRecordResult().then(setStatus).catch(() => {})} /></div>
      )}
      <div className="space-y-6">
        <div>
          <Label className="mb-2">Interface</Label>
          {devices === null || choice === null ? <div className="flex h-8 items-center text-mute"><Spinner /></div>
            : devices.length === 0 ? (
              <p className="text-sm text-accent-ink">{why ?? "No audio interface found. Plug it in, then"} <Button variant="ghost" className="h-6 text-xs" onClick={reload}>Look again</Button></p>
            ) : changing || !dev ? (
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1"><InputPicker devices={devices} value={choice} onChange={setChoice} disabled={checking} /></div>
                <Button variant="ghost" className="text-xs" onClick={reload} disabled={checking} title="List the interfaces again (one just plugged in)"><Icon name="reset" className="size-3.5" /></Button>
                {dev && <Button variant="ghost" className="text-xs" onClick={() => setChanging(false)}>Done</Button>}
              </div>
            ) : (
              <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
                <span className="font-medium">{inputLine(dev, choice)}</span>
                <button type="button" className={cx(LINK, "text-xs text-mute")} onClick={() => setChanging(true)} disabled={checking}>Change</button>
              </p>
            )}
          <div className="mt-4">
            <Meters channels={checking ? status.channels ?? 2 : Math.min(2, dev?.channels ?? 2)} meters={checking ? meters : []} onResetClips={resetClips} />
          </div>
          <div className="mt-2 flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
            {checking ? (
              <>
                <p className="min-w-0 flex-1 font-medium" aria-live="polite">
                  {status.peak_hold !== null && <span className="tabular mr-2 text-mute">Peak {num(status.peak_hold)} dBFS ·</span>}
                  {status.gain_advice ?? "Play the loudest part of the record…"}
                </p>
                <button type="button" className={cx(LINK, "text-xs")} onClick={() => { resetClips(); act("hold", async () => { await api.resetHold(); return api.recordStatus(); }); }}>Measure again</button>
                <button type="button" className={cx(LINK, "text-xs")} onClick={() => act("stop", api.stopCheck)}>Stop checking</button>
              </>
            ) : (
              <p className="text-xs text-mute">
                The interface listens once you press “Record”. <button type="button" className={LINK} disabled={!dev || phase !== "idle"}
                  onClick={() => start("check")}>Check level</button>{busy === "check" && <Spinner />} first, if the gain wants setting (nothing is saved).
              </p>
            )}
          </div>
          {checking && <p className="mt-1 text-xs text-mute">The meter holds the peak (clicks don't count). vinylrip can't change the interface's gain: turn its knob by about that much.</p>}
        </div>

        <div>
          <Label className="mb-2">Release info <span className="normal-case tracking-normal text-faint">· optional: given now (or while it records), “ID tracks” starts at “Stop”</span></Label>
          {tracklist}
        </div>
      </div>

      <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-dotted border-line-strong pt-4">
        <span title={waitFor ?? undefined}>
          <Button variant="primary" onClick={() => start("record")} busy={busy === "record"}
            disabled={!!waitFor || !(phase === "idle" || phase === "checking")}>
            <span aria-hidden className="size-2.5 bg-clip" /> Record
          </Button>
        </span>
        <p className="min-w-0 flex-1 text-xs text-mute">
          {elsewhere ? <>Another rip is recording: <a href={`#/rip/${elsewhere}`} className={LINK}>open it</a>.</>
            : waitFor ?? "Press “Record”, then drop the needle: the first seconds, with the needle up, are how vinylrip tells the needle up from the groove and the music."}
        </p>
      </div>
    </Section>
  );
}

// --- New rip: the live meter and Record -------------------------------------------------------------

/** What the live meter says under it: the advice for the loudest peak held, or why it isn't listening. */
export function CheckLine({ status, live, kept, onMeasureAgain }: {
  status: RecordStatus; live: Listening; kept: InputChoice | null; onMeasureAgain: () => void;
}) {
  const quiet = "text-mute";
  const button = cx(LINK, "text-xs");
  if (!live.ours) {
    const asked = status.mode === "check" && status.phase === "starting" || live.pending;
    return (
      <p className={cx("text-sm", quiet)}>
        {status.mode === "record" && status.phase !== "idle" ? "The interface is recording."
          : !live.listen ? <>
              {kept?.device ? `“${kept.device}” isn't plugged in now. ` : ""}Not listening.{" "}
              <button type="button" className={button} onClick={live.start}>Listen</button>
            </>
          : asked ? <>Listening to the interface<Spinner /></>
          : live.elsewhere ? `Another window is listening to “${live.elsewhere}”.`
          : <>Not listening. <button type="button" className={button} onClick={live.start}>Listen again</button></>}
      </p>
    );
  }
  const advice = status.gain_advice;
  const right = advice?.startsWith("The level's right");
  return (
    <p className="flex items-baseline gap-2 text-sm" aria-live="polite"
      title="vinylrip can't change the interface's gain: turn its knob by about that much.">
      {advice && <Icon name={right ? "check" : "alert"} className={cx("size-3.5 shrink-0 translate-y-0.5", !right && "text-accent-ink")} />}
      <span className="min-w-0 flex-1">
        <span className="font-medium">{advice ?? "Play the loudest part of the record…"}</span>{" "}
        <span className={quiet}>The meter holds the peak; clicks don't count.</span>{" "}
        <button type="button" className={cx(button, "text-mute")} onClick={onMeasureAgain}>Measure again</button>{" "}
        <button type="button" className={cx(button, "text-mute")} onClick={live.stop}>Stop listening</button>
      </span>
    </p>
  );
}

/** New rip's "Record it now": the interface, its inputs and rate (a change is kept in Settings at once), and the
 * live meter (see listening.ts), with "Record" (and what happens at "Stop") in the action bar. The release info
 * typed below goes with Record (`tracklistText`, unless it can't be read: `tracklistProblem`). Record waits while a
 * rip's files are made, or another rip records. */
export function RecordItNow({ tracklistText, tracklistProblem, onRecording, className }: {
  tracklistText: string | null; tracklistProblem: string | null; onRecording: (job: string) => void; className?: string;
}) {
  const { status, meters, setStatus, resetClips } = useTake();
  const { devices, why, reload, choice, choose, kept, dev } = useInputChoice();
  const activity = useActivity();
  const recordPressed = useRef(false);
  const live = useLiveCheck({ status, setStatus, devices, kept, choice, dev, recordPressed });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const record = async () => {
    recordPressed.current = true;
    setBusy(true);
    setError(null);
    try {
      const s = await api.record({
        mode: "record", device: choice?.device ?? null, hostapi: choice?.hostapi ?? null, first: choice?.first ?? 1,
        rate: choice?.rate ?? null, job: null, tracklist_text: tracklistText,       // auto-stop: as Settings says
      });
      setStatus(s);
      if (s.job) {
        refreshActivity();
        choiceKept();                                  // (Record keeps the choice)
        onRecording(s.job);
      }
    } catch (e) {
      setError(problem(e));
      recordPressed.current = false;
    } finally {
      setBusy(false);
    }
  };

  const phase = status?.phase;
  const elsewhere = status?.mode === "record" && phase !== "idle" ? status.job : undefined;
  const making = activity?.running?.status === "rendering" ? activity.running : null;
  const waitFor = elsewhere !== undefined ? "Another rip is recording."
    : making ? "Recording waits while the files are made."
    : !dev ? "Choose the audio interface first."
    : tracklistProblem ? "The release info can't be read: fix it, or empty the box." : null;
  const rate = choice?.rate ?? dev?.default_rate ?? 48000;
  const diskLeft = status ? status.free_bytes / (rate * Math.min(2, dev?.channels ?? 2) * BYTES_PER_SAMPLE) : null;
  const problemNow = error ?? live.error;
  const reloadAll = () => {
    reload();
    if (live.listen) live.start();
  };

  return (
    <>
      <Section title="Record it now" aside={diskLeft !== null && <DiskLeft seconds={diskLeft} />} className={className}>
        {problemNow && <div className="mb-5"><Callout tone="red" title={problemNow}
          onDismiss={() => (error ? setError(null) : live.dismiss())} /></div>}
        {/* What went wrong with the last take, said once (Record may have said it already). */}
        {status?.error && phase === "idle" && status.error !== problemNow && (
          <div className="mb-5"><Callout tone="red" title={status.error}
            onDismiss={() => api.clearRecordResult().then(setStatus).catch(() => {})} /></div>
        )}
        {!status || devices === null || choice === null ? <div className="flex h-8 items-center text-mute"><Spinner /></div>
          : devices.length === 0 ? (
            <Callout title="No audio interface found">
              {why && <p className="mb-2 text-mute">{why}</p>}
              <p className="flex flex-wrap items-center gap-x-2">
                Plug the interface in, then refresh the list
                <Button variant="ghost" className="h-6" onClick={reloadAll} aria-label="Refresh the list"
                  title="List the interfaces again">
                  <Icon name="reset" className="size-3.5" />
                </Button>
              </p>
            </Callout>
          ) : (
            <>
              <div className="mb-2 flex items-center justify-between">
                <Label>Interface</Label>
                <button type="button" onClick={reloadAll} aria-label="Refresh the list"
                  title="List the interfaces again (one just plugged in)"
                  className="-my-1 grid size-6 place-items-center text-faint transition-colors hover:text-accent-ink">
                  <Icon name="reset" className="size-3.5" />
                </button>
              </div>
              <InputPicker devices={devices} value={choice} onChange={choose} disabled={busy}
                fallback={!kept || !keptIsHere(devices, kept)} />
              <Label className="mt-5 mb-2">Level <span className="text-faint">//</span> the peaks should land in the highlighted area</Label>
              <Meters channels={live.ours ? status.channels ?? 2 : Math.min(2, dev?.channels ?? 2)} meters={live.ours ? meters : []}
                onResetClips={resetClips} />
              <div className="mt-3">
                <CheckLine status={status} live={live} kept={kept} onMeasureAgain={() => {
                  resetClips();
                  api.resetHold().then(() => api.recordStatus()).then(setStatus).catch(() => {});
                }} />
              </div>
            </>
          )}
      </Section>
      <ActionBar>
        <p className="mr-auto min-w-0 text-sm text-ink-2">
          {elsewhere ? <>Another rip is recording: <a href={`#/rip/${elsewhere}`} className={LINK}>open it</a>.</>
            : waitFor ?? (tracklistText ? "At “Stop”, “ID tracks” starts." : "At “Stop”, the rip asks for its release info.")}
        </p>
        <span title={waitFor ?? "Press “Record”, then drop the needle: the first seconds, with the needle up, are how vinylrip tells the needle up from the groove and the music."}>
          <Button variant="accent" onClick={record} busy={busy}
            disabled={!status || !!waitFor || live.pending || !(phase === "idle" || phase === "checking")}>
            {!busy && <span aria-hidden className="size-2 rounded-full bg-current" />} Record
          </Button>
        </span>
      </ActionBar>
    </>
  );
}

// --- recording ---------------------------------------------------------------------------------------

/** "21:40 recorded", counting on between the server's answers: the rip's header line while it records. */
export function RecordedSoFar({ job }: { job: Job }) {
  const activity = useActivity();
  const seconds = useTakeSeconds(activity);
  return <>{activity?.take?.job === job.id && seconds !== null ? `${duration(seconds)} recorded` : "Recording"}</>;
}

/** The big clock: "02:10", "1:02:10". */
function clock(seconds: number) {
  const t = duration(seconds);
  return t.length === 4 ? `0${t}` : t;
}

/** REC, filled from the needle dropping until the side has finished, outlined while it waits for the needle, sits in
 * the run-out or is lifted (still recording). */
function RecLight({ down }: { down: boolean }) {
  return (
    <span className={cx("inline-flex h-6 shrink-0 items-center gap-1.5 border px-2 text-[0.62rem] font-medium tracking-[0.14em] uppercase",
      down ? "border-accent bg-accent text-white" : "border-dashed border-line-strong text-mute")}>
      {down && <span aria-hidden className="size-1.5 rounded-full bg-current" />}REC
    </span>
  );
}

/** The rip's take as it records: the time, what's happening, the meters, the last six minutes of waveform, its
 * release info (“ID tracks” starts with it at “Stop”) and the recorder's notes; in the action bar, “Stop” and
 * “Start again”. `tracklist`: the rip's release info, sent before “Stop”. */
export function RecordingStage({ rip, tracklist }: { rip: Job; tracklist: ReturnType<typeof useRipTracklist> }) {
  const { status, meters, wave, setStatus, resetClips } = useTake();
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ending, setEnding] = useState<"stop" | "discard" | null>(null);    // what the take ended with, here

  async function act(name: string, fn: () => Promise<RecordStatus>) {
    if (name === "stop" || name === "discard") setEnding(name);
    setBusy(name);
    setError(null);
    try {
      setStatus(await fn());
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(null);
    }
  }
  const stop = () => act("stop", async () => { await tracklist.flush(); return api.stopRecording(); });

  // Between the take ending and the rip saying so: a moment.
  if (!status || status.job !== rip.id || status.phase === "idle") {
    return <div className="mt-16 flex justify-center gap-2 text-sm text-mute">
      {ending === "discard" ? "Moving the recording to the Trash" : "Saving the recording"}<Spinner /></div>;
  }
  const phase = status.phase;
  const recording = phase === "recording";
  const saving = phase === "stopping" || phase === "saving";
  const given = tracklist.text.trim() !== "" && sendable(tracklist.text, tracklist.check);
  const channels = status.channels ?? 2;
  const bytes = status.seconds * (status.rate ?? 0) * Math.min(2, channels) * BYTES_PER_SAMPLE;

  return (
    <>
      <Section title="Recording" bodyClassName=""
        aside={saving ? "Saving" : status.disk_seconds !== null && <DiskLeft seconds={status.disk_seconds} />}>
        {error && <div className="px-5 pt-5"><Callout tone="red" title={error} onDismiss={() => setError(null)} /></div>}
        <div className="flex items-center gap-x-10 gap-y-4 px-5 py-4">
          <div className="shrink-0">
            <div className={cx("tabular text-7xl leading-none font-medium tracking-tight", saving && "text-mute")}>{clock(status.seconds)}</div>
            <div className="mt-4 flex items-center gap-3 text-sm" aria-live="polite">
              {saving ? <StatusChip job={rip} saving /> : <RecLight down={!!status.state && ["lead_in", "playing", "between"].includes(status.state)} />}
              {recording ? <span>{status.state ? STATES[status.state] : "Starting"}</span>
                : phase === "saving" ? <span>Saving the recording <span className="text-mute">{size(bytes)}, 24-bit</span></span>
                : <span>Stopping</span>}
            </div>
            <p className="mt-2 text-xs text-mute">{status.device} · {khz(status.rate ?? 0)}</p>
          </div>
          <div className="min-w-0 flex-1">
            <Meters channels={channels} meters={recording ? meters : []} onResetClips={resetClips} />
          </div>
        </div>
        <div className="border-t border-ink"><TakeWave wave={wave} ended={!recording} /></div>
        <p className="border-t border-dotted border-line-strong px-5 py-2 text-[0.68rem] tracking-[0.18em] text-mute uppercase">
          <span className="text-ink-2">The last 6 minutes</span> <span className="text-faint">//</span> new audio is drawn at Now and slides left <span aria-hidden>←</span>
        </p>
      </Section>

      <div className="mt-6 grid grid-cols-[minmax(0,1.4fr)_minmax(0,1fr)] gap-5 [&>section]:mt-0">
        <Section title="Release info">
          <ReleaseInfoField text={tracklist.text} onText={tracklist.setText} check={tracklist.check} cover={rip.art_url} disabled={!tracklist.loaded}
            empty={<p className="text-sm text-mute">It can wait. Without it, the rip asks for it when you press “Stop”.</p>}
            note={saving ? "“ID tracks” starts as soon as the recording is saved." : "At “Stop”, “ID tracks” starts."} />
          {tracklist.error && <p className="mt-2 text-xs text-accent-ink">The release info wasn't kept: {tracklist.error}</p>}
        </Section>
        <Section title="Notes">
          <Notes status={status} recording={recording} onStop={stop}
            onDismiss={(id) => act("dismiss", () => api.dismissAdvice(id))} />
        </Section>
      </div>

      <ActionBar>
        <p className="mr-auto min-w-0 truncate text-[0.68rem] tracking-[0.18em] text-mute uppercase">
          Recording <span className="text-faint">//</span> {dayAndTime(rip.created)}
        </p>
        <Button variant="danger" disabled={!recording} busy={busy === "discard"}
          title="The recording goes to the Trash (Put Back in Finder brings it back); the rip stays, to record again"
          onClick={() => act("discard", api.discardTake)}>Start again</Button>
        <span title={given ? "At “Stop”, “ID tracks” starts." : "At “Stop”, the rip asks for its release info."}>
          <Button variant="accent" onClick={stop} busy={busy === "stop"} disabled={!recording}>
            {busy !== "stop" && <span aria-hidden className="size-2.5 bg-current" />} Stop
          </Button>
        </span>
      </ActionBar>
    </>
  );
}

/** Auto-stop's time, in words: "10 seconds", "1 minute", "5 minutes". */
function inWords(seconds: number) {
  const [n, unit] = seconds % 60 ? [seconds, "second"] : [seconds / 60, "minute"];
  return `${n} ${unit}${n === 1 ? "" : "s"}`;
}

/** "41 hours of disk space", "1 h 20 min of disk space", "25 min of disk space" (in orange, under half an hour). */
function DiskLeft({ seconds }: { seconds: number }) {
  const low = seconds < 30 * 60;
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60);
  return (
    <span className={cx("tabular text-xs", low ? "text-accent-ink" : "text-mute")}
      title="How long it can record before the disk is full (24-bit). It stops before then, keeping what's recorded.">
      {h >= 10 ? `${h} hours` : h ? `${h} h ${m} min` : `${m} min`} of disk space
    </span>
  );
}

