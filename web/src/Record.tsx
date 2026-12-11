// Recording: from the audio interface, a whole record side after side, into the to-process folder, with advice
// while it records. Set up and Record on New rip (or on a rip waiting for its take); the take then shows on its
// rip. The recording happens in the server (see src/vinylrip/server/recorder.py), so it carries on if this page
// is closed, and a phone (with --lan) can be the remote at the turntable.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { refreshActivity, useActivity } from "./activity";
import {
  api, problem, setOnline, type InputDevice, type Job, type LiveState, type RecordMessage, type RecordMessages,
  type RecordMeter, type RecordSnapshot, type RecordStatus, type RecordWave,
} from "./api";
import { useTheme } from "./theme";
import { Button, Callout, Icon, Label, Section, Spinner, colours, CANVAS_FONT, cx, duration, num } from "./ui";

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
function useTake() {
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

interface InputChoice { device: string | null; hostapi: string | null; first: number; rate: number | null }

/** The inputs there are now (asked afresh, so an interface just plugged in shows). */
export function useInputs() {
  const [devices, setDevices] = useState<InputDevice[] | null>(null);
  const [why, setWhy] = useState<string | null>(null);
  const load = () => {
    setDevices(null);
    api.inputs().then((r) => { setDevices(r.devices); setWhy(r.problem); }).catch((e) => { setDevices([]); setWhy(problem(e)); });
  };
  useEffect(load, []);
  return { devices, why, reload: load };
}

function findDevice(devices: InputDevice[], c: InputChoice): InputDevice | undefined {
  return devices.find((d) => d.name === c.device && (!c.hostapi || d.hostapi === c.hostapi))
    ?? (c.device === null ? devices.find((d) => d.default) : undefined);
}

function khz(rate: number) {
  return `${num(rate / 1000, rate % 1000 ? 1 : 0)} kHz`;
}

const SELECT = "select h-8 min-w-0 border border-ink bg-panel pl-2 text-sm hover:bg-ink/[0.04] focus:outline-none disabled:opacity-50";

/** The interface, which pair of its inputs, and the sample rate. */
export function InputPicker({ devices, value, onChange, disabled = false }: {
  devices: InputDevice[]; value: InputChoice; onChange: (c: InputChoice) => void; disabled?: boolean;
}) {
  const dev = findDevice(devices, value);
  const pairs = dev ? Math.max(1, Math.floor(dev.channels / 2)) : 1;
  const key = (d: InputDevice) => `${d.hostapi}\u0000${d.name}`;
  return (
    <div className="space-y-3">
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Interface" className={cx(SELECT, "flex-1")} disabled={disabled}
          value={dev ? key(dev) : ""}
          onChange={(e) => {
            const d = devices.find((x) => key(x) === e.target.value);
            if (d) onChange({ device: d.name, hostapi: d.hostapi, first: 1, rate: null });
          }}>
          {!dev && <option value="">Choose the audio interface</option>}
          {devices.map((d) => (
            <option key={key(d)} value={key(d)}>
              {d.name}{d.default ? " (the Mac's default input)" : ""}{devices.filter((x) => x.name === d.name).length > 1 ? ` · ${d.hostapi}` : ""}
            </option>
          ))}
        </select>
        {dev && dev.channels > 2 && (
          <select aria-label="Inputs" className={SELECT} disabled={disabled} value={value.first}
            onChange={(e) => onChange({ ...value, first: Number(e.target.value) })}>
            {Array.from({ length: pairs }, (_, k) => 2 * k + 1).map((f) => (
              <option key={f} value={f}>Inputs {f}–{f + 1}</option>
            ))}
          </select>
        )}
        {dev && (
          <select aria-label="Sample rate" className={SELECT} disabled={disabled} value={value.rate ?? ""}
            onChange={(e) => onChange({ ...value, rate: e.target.value ? Number(e.target.value) : null })}>
            <option value="">{khz(dev.default_rate)}, as the interface is set</option>
            {dev.rates.filter((r) => r !== dev.default_rate).map((r) => <option key={r} value={r}>{khz(r)}</option>)}
          </select>
        )}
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
        <div aria-hidden className="absolute inset-y-0 border-x border-dashed border-line-strong bg-ink/[0.04]"
          style={{ left: `${pos(TARGET[0]) * 100}%`, width: `${(pos(TARGET[1]) - pos(TARGET[0])) * 100}%` }} />
        <div className="absolute inset-y-0 left-0 bg-ink transition-[width] duration-100 ease-linear" style={{ width: `${level * 100}%` }} />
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
  const marks = [-60, -48, -36, -24, -12, -6, -3, 0];
  // On a phone the scale is too narrow for −48 and −3 beside their neighbours.
  const wide = new Set([-48, -3]);
  return (
    <div className="flex items-center gap-2" aria-hidden>
      <span className="w-3" />
      <div className="relative h-3 flex-1 text-[0.6rem] text-mute">
        {marks.map((m) => (
          <span key={m} className={`tabular absolute -translate-x-1/2 ${wide.has(m) ? "max-sm:hidden" : ""}`} style={{ left: `${pos(m) * 100}%` }}>{m === 0 ? "0" : num(m, 0)}</span>
        ))}
      </div>
      <span className="w-12" /><span className="size-4" />
    </div>
  );
}

function Meters({ channels, meters, onResetClips }: { channels: number; meters: Channel[]; onResetClips: () => void }) {
  const labels = channels === 1 ? ["M"] : ["L", "R"];
  return (
    <div className="space-y-1.5">
      {labels.map((l, i) => <Meter key={l} label={l} ch={meters[i]} onResetClip={onResetClips} />)}
      <Scale />
    </div>
  );
}

// (min) between the waveform's time marks: every minute for the first 10, then every 5 up to 50, then every 10.
// A narrow screen skips on to the next step instead of crowding them.
const MARK_STEPS = [1, 5, 10, 30, 60];
const markEvery = (minutes: number) => (minutes <= 10 ? 1 : minutes <= 50 ? 5 : 10);
const MARK_GAP_PX = 56;
const AXIS_H = 14;

/** What's been recorded so far, the whole take across the width (at least two minutes of it), with a mark
 * every minute (every 5 once it passes 10 minutes, every 10 once it passes 50) and the minutes under it. The
 * time recorded is the big one above. */
function TakeWave({ wave, height = 96 }: { wave: RecordWave; height?: number }) {
  useTheme();   // redrawn (it draws on every render) in the page's colours when light or dark changes
  const ref = useRef<HTMLCanvasElement>(null);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const canvas = ref.current, el = box.current;
    if (!canvas || !el) return;
    const width = el.clientWidth;
    const dpr = window.devicePixelRatio || 1;
    canvas.width = Math.round(width * dpr);
    canvas.height = Math.round((height + AXIS_H) * dpr);
    canvas.style.width = `${width}px`;
    canvas.style.height = `${height + AXIS_H}px`;
    const ctx = canvas.getContext("2d")!;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    const c = colours();
    ctx.clearRect(0, 0, width, height + AXIS_H);
    ctx.fillStyle = c.paper;
    ctx.fillRect(0, 0, width, height);
    const mid = height / 2;
    const span = Math.max(wave.frames, 120 / FRAME_S) / wave.per;        // points across the width
    const step = width / span;
    const pxPerMin = (60 / FRAME_S / wave.per) * step;
    const least = markEvery(wave.frames * FRAME_S / 60);
    const every = MARK_STEPS.find((m) => m >= least && m * pxPerMin >= MARK_GAP_PX) ?? 60;
    ctx.font = CANVAS_FONT;
    ctx.textBaseline = "top";
    let labelEnd = -Infinity;                                 // where the last label drawn ends
    for (let m = every; m * pxPerMin < width; m += every) {   // under the waveform, so they're never hidden by it
      const x = Math.round(m * pxPerMin) + 0.5;
      ctx.fillStyle = c.line;
      ctx.fillRect(x - 0.5, 0, 1, height);
      ctx.fillStyle = c.lineStrong;
      ctx.fillRect(x - 0.5, height, 1, 4);
      // The label, unless it would run into the one before (the newest mark, at the right edge, until there's room).
      const label = m < 60 ? `${m} min` : m % 60 ? `${Math.floor(m / 60)} h ${m % 60}` : `${m / 60} h`;
      const w = ctx.measureText(label).width;
      const at = Math.min(x + 3, width - w);
      if (at < labelEnd + 6) continue;
      ctx.fillStyle = c.mute;
      ctx.fillText(label, at, height + 3);
      labelEnd = at + w;
    }
    ctx.strokeStyle = c.line;
    ctx.setLineDash([2, 3]);
    for (const db of TARGET) {                            // the band the loudest parts should peak in
      const y = pos(db) * (mid - 2);
      ctx.beginPath(); ctx.moveTo(0, mid - y); ctx.lineTo(width, mid - y); ctx.moveTo(0, mid + y); ctx.lineTo(width, mid + y); ctx.stroke();
    }
    ctx.setLineDash([]);
    ctx.fillStyle = c.ink;
    wave.points.forEach((p, i) => {
      const h = Math.max(0.5, pos(p) * (mid - 2));
      ctx.fillRect(i * step, mid - h, Math.max(step, 1), 2 * h);
    });
    ctx.strokeStyle = c.ink;
    ctx.lineWidth = 1;
    ctx.strokeRect(0.5, 0.5, width - 1, height - 1);
  });
  return <div ref={box}><canvas ref={ref} className="block" aria-label="The recording's waveform" /></div>;
}

// --- advice ------------------------------------------------------------------------------------------

function Advice({ messages, onDismiss, onStop }: { messages: RecordMessage[]; onDismiss: (id: string) => void; onStop: () => void }) {
  const restart = messages.filter((m) => m.level === "restart");
  const fix = messages.filter((m) => m.level === "fix");
  const info = messages.filter((m) => m.level === "info");
  const line = (m: RecordMessage, className?: string) => (
    <li key={m.id} className={cx("flex items-start gap-2", className)}>
      <span className="min-w-0 flex-1">{m.text}</span>
      {m.id === "needle_up" && <Button variant="ghost" className="h-6 text-xs" onClick={onStop}>Stop</Button>}
      <button type="button" onClick={() => onDismiss(m.id)} aria-label="Dismiss" title="Dismiss"
        className="grid size-6 shrink-0 place-items-center text-faint hover:text-accent-ink"><Icon name="close" className="size-3" /></button>
    </li>
  );
  return (
    <div aria-live="polite" className="space-y-3">
      {restart.length > 0 && (
        <div className="border border-accent bg-panel">
          <div className="flex items-center gap-2 border-b border-dashed border-accent px-3 py-1.5 text-xs font-medium tracking-[0.15em] text-accent-ink uppercase">
            <Icon name="alert" className="size-3.5" /> Start the side again
          </div>
          <ul className="space-y-2 px-3 py-2.5 text-sm text-accent-ink">{restart.map((m) => line(m))}</ul>
        </div>
      )}
      {info.length > 0 && <ul className="space-y-1.5 text-sm">{info.map((m) => line(m))}</ul>}
      {fix.length > 0 && (
        <div className="border border-dashed border-line-strong">
          <div className="px-3 pt-2 text-[0.68rem] tracking-[0.15em] text-mute uppercase">To fix before the next record</div>
          <ul className="space-y-1.5 px-3 py-2 text-xs text-ink-2">{fix.map((m) => line(m))}</ul>
        </div>
      )}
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
  useEffect(() => {
    api.settings().then((s) => setChoice((c) => c ?? {
      device: s.record_device, hostapi: s.record_hostapi, first: s.record_first, rate: s.record_rate,
    })).catch(() => setChoice((c) => c ?? { device: null, hostapi: null, first: 1, rate: null }));
  }, []);
  const dev = devices && choice ? findDevice(devices, choice) : undefined;
  useEffect(() => {
    if (devices?.length && choice && !dev) {
      const d = devices.find((x) => x.default) ?? devices[0];
      setChoice({ device: d.name, hostapi: d.hostapi, first: 1, rate: null });
    }
  }, [devices, choice, dev]);
  return { devices, why, reload, choice, setChoice, dev };
}

/** "Scarlett 2i2 · inputs 1–2 · 48 kHz" */
function inputLine(dev: InputDevice, c: InputChoice) {
  return [dev.name, dev.channels > 2 && `inputs ${c.first}–${c.first + 1}`, khz(c.rate ?? dev.default_rate)].filter(Boolean).join(" · ");
}

/** Set up and press Record, for a new rip (`rip` not given: New rip) or a rip waiting for its take. The input
 * doesn't listen until Record, or Check level. `tracklist` is the tracklist's field; a new rip's text goes with
 * Record. Record waits while a rip's files are made (the two never run at once), or another take records. */
export function RecordPanel({ rip, tracklist, tracklistText, tracklistProblem, onRecording }: {
  rip?: Job; tracklist: ReactNode; tracklistText: string | null; tracklistProblem: string | null;
  onRecording: (job: string) => void;
}) {
  const { status, meters, setStatus, resetClips } = useTake();
  const { devices, why, reload, choice, setChoice, dev } = useInputChoice();
  const activity = useActivity();
  const [changing, setChanging] = useState(false);
  const [stopAtEnd, setStopAtEnd] = useState(false);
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
      rate: choice?.rate ?? null, stop_at_end: stopAtEnd, job: rip?.id ?? null,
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
                <button type="button" className={cx(LINK, "text-xs")} onClick={() => act("stop", api.stopRecording)}>Stop checking</button>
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

        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" className="check" checked={stopAtEnd} onChange={(e) => setStopAtEnd(e.target.checked)} />
          Stop by itself when the record ends <span className="text-xs text-mute">(the needle up for 2 minutes after the music)</span>
        </label>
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

// --- recording ---------------------------------------------------------------------------------------

/** The rip's take as it records: the time, what's happening, the meters and waveform, advice, its tracklist
 * (Find tracks starts with it at Stop), and Stop or Start again. `beforeStop`: the tracklist typed, sent. */
export function RecordingStage({ rip, tracklist, hasTracklist, beforeStop }: {
  rip: Job; tracklist: ReactNode; hasTracklist: boolean; beforeStop: () => Promise<void>;
}) {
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
  const stop = () => act("stop", async () => { await beforeStop(); return api.stopRecording(); });

  // Between the take ending and the rip saying so: a moment.
  if (!status || status.job !== rip.id || status.phase === "idle") {
    return <div className="mt-16 flex justify-center gap-2 text-sm text-mute">
      {ending === "discard" ? "Moving the recording to the Trash" : "Saving the recording"}<Spinner /></div>;
  }
  const phase = status.phase;
  return (
    <Section title="Recording" aside={phase === "saving" ? "Saving" : phase === "stopping" ? "Stopping" : undefined}>
      {error && <div className="mb-5"><Callout tone="red" title={error} onDismiss={() => setError(null)} /></div>}
      <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
        <div className="tabular text-3xl font-bold tracking-tight">{duration(status.seconds)}</div>
        <div className="text-sm" aria-live="polite">
          {phase === "recording" && status.state ? STATES[status.state] : phase === "saving" ? <>Saving the recording<Spinner /></> : <>Stopping<Spinner /></>}
        </div>
        {status.disk_seconds !== null && <DiskLeft seconds={status.disk_seconds} />}
      </div>
      <p className="mt-1 text-xs text-mute">{status.device} · {khz(status.rate ?? 0)}</p>
      <div className="mt-4"><Meters channels={status.channels ?? 2} meters={meters} onResetClips={resetClips} /></div>
      <div className="mt-4"><TakeWave wave={wave} /></div>
      {status.messages.length > 0 && <div className="mt-4"><Advice messages={status.messages}
        onDismiss={(id) => act("dismiss", () => api.dismissAdvice(id))} onStop={stop} /></div>}
      <div className="mt-5">
        <Label className="mb-2">Release info <span className="normal-case tracking-normal text-faint">· “ID tracks” starts with it at “Stop”</span></Label>
        {tracklist}
      </div>
      <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-dotted border-line-strong pt-4">
        <Button variant="primary" onClick={stop} busy={busy === "stop"} disabled={phase !== "recording"}>
          <span aria-hidden className="size-2.5 bg-current" /> Stop
        </Button>
        <Button variant="danger" disabled={phase !== "recording"} busy={busy === "discard"}
          title="The recording goes to the Trash (Put Back in Finder brings it back); the rip stays, to record again"
          onClick={() => act("discard", api.discardTake)}>Start again</Button>
        <p className="ml-auto text-xs text-mute">
          {hasTracklist ? "At “Stop”, “ID tracks” starts." : "At “Stop”, the rip asks for its release info."}
          {status.stop_at_end && " It stops by itself once the needle's been up 2 minutes after the music."}
        </p>
      </div>
    </Section>
  );
}

function DiskLeft({ seconds }: { seconds: number }) {
  const low = seconds < 30 * 60;
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60);
  return (
    <span className={cx("tabular text-xs", low ? "text-accent-ink" : "text-mute")}
      title="How long it can record before the disk is full (24-bit). It stops before then, keeping what's recorded.">
      {h ? `${h} h ${m} min` : `${m} min`} of disk left
    </span>
  );
}

