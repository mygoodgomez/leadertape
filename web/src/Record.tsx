// Record: from the audio interface, a whole record side after side, into the to-process folder, with advice
// while it records. The recording happens in the server (see src/vinylrip/server/recorder.py), so it carries on
// if this page is closed, and a phone (with --lan) can be the remote at the turntable.

import { useEffect, useRef, useState } from "react";
import {
  api, problem, setOnline, type InputDevice, type LiveState, type RecordMessage, type RecordMessages,
  type RecordMeter, type RecordSnapshot, type RecordStatus, type RecordWave, type TracklistCheck, type Unfinished,
} from "./api";
import { go } from "./nav";
import { useTheme } from "./theme";
import { Button, Callout, Group, Icon, Label, Section, Spinner, colours, CANVAS_FONT, cx, duration, num, size } from "./ui";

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

export interface InputChoice { device: string | null; hostapi: string | null; first: number; rate: number | null }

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

export function findDevice(devices: InputDevice[], c: InputChoice): InputDevice | undefined {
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
        <select aria-label="Audio input" className={cx(SELECT, "flex-1")} disabled={disabled}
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
      {dev && dev.channels === 1 && <p className="text-xs text-mute">This input is mono: it records one channel.</p>}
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

export function Meters({ channels, meters, onResetClips }: { channels: number; meters: Channel[]; onResetClips: () => void }) {
  const labels = channels === 1 ? ["M"] : ["L", "R"];
  return (
    <div className="space-y-1.5">
      {labels.map((l, i) => <Meter key={l} label={l} ch={meters[i]} onResetClip={onResetClips} />)}
      <Scale />
    </div>
  );
}

const MARK_STEPS = [1, 2, 5, 10, 15, 30, 60];   // (min) between the waveform's time marks: the first that isn't crowded
const MARK_GAP_PX = 56;
const AXIS_H = 14;

/** What's been recorded so far, the whole take across the width (at least two minutes of it), with a mark
 * every minute (or 5, 10… as the take grows) and the minutes under it. The time recorded is the big one above. */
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
    const every = MARK_STEPS.find((m) => m * pxPerMin >= MARK_GAP_PX) ?? 60;
    ctx.font = CANVAS_FONT;
    ctx.textBaseline = "top";
    for (let m = every; m * pxPerMin < width; m += every) {   // under the waveform, so they're never hidden by it
      const x = Math.round(m * pxPerMin) + 0.5;
      ctx.fillStyle = c.line;
      ctx.fillRect(x - 0.5, 0, 1, height);
      ctx.fillStyle = c.lineStrong;
      ctx.fillRect(x - 0.5, height, 1, 4);
      ctx.fillStyle = c.mute;
      const label = m < 60 ? `${m} min` : m % 60 ? `${Math.floor(m / 60)} h ${m % 60}` : `${m / 60} h`;
      ctx.fillText(label, Math.min(x + 3, width - ctx.measureText(label).width), height + 3);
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
  return <div ref={box}><canvas ref={ref} className="block" aria-label="The take's waveform" /></div>;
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

// --- the page ----------------------------------------------------------------------------------------

export function RecordPage() {
  const { status, meters, wave, setStatus, resetClips } = useTake();
  const { devices, why, reload } = useInputs();
  const [choice, setChoice] = useState<InputChoice | null>(null);
  const [text, setText] = useState("");
  const [showText, setShowText] = useState(false);
  const [check, setCheck] = useState<TracklistCheck | null>(null);
  const [stopAtEnd, setStopAtEnd] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const saw = useRef(false);        // this page saw a take recording, so goes on to it when it stops

  useEffect(() => {
    api.settings().then((s) => setChoice((c) => c ?? {
      device: s.record_device, hostapi: s.record_hostapi, first: s.record_first, rate: s.record_rate,
    })).catch(() => setChoice((c) => c ?? { device: null, hostapi: null, first: 1, rate: null }));
  }, []);

  // A remembered input that isn't plugged in now: the Mac's default input instead.
  const dev = devices && choice ? findDevice(devices, choice) : undefined;
  useEffect(() => {
    if (devices?.length && choice && !dev) {
      const d = devices.find((x) => x.default) ?? devices[0];
      setChoice({ device: d.name, hostapi: d.hostapi, first: 1, rate: null });
    }
  }, [devices, choice, dev]);

  useEffect(() => {
    if (!text.trim()) { setCheck(null); return; }
    let live = true;
    const t = setTimeout(() => api.checkTracklist(text).then((c) => live && setCheck(c)).catch(() => {}), 250);
    return () => { live = false; clearTimeout(t); };
  }, [text]);

  // Once the take this page saw is saved: on to its rip, or to the New rip box with it chosen.
  useEffect(() => {
    if (!status) return;
    if (status.mode === "record" && ["recording", "stopping", "saving"].includes(status.phase)) saw.current = true;
    if (status.phase === "idle" && saw.current && status.result?.file && !status.result.problem) {
      saw.current = false;
      go(status.result.job ? `/rip/${status.result.job}` : `/?recording=${encodeURIComponent(status.result.file)}`);
    }
  }, [status]);

  async function act(name: string, fn: () => Promise<RecordStatus | unknown>) {
    setBusy(name);
    setError(null);
    try {
      const s = await fn();
      if (s && typeof s === "object" && "phase" in s) setStatus(s as RecordStatus);
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(null);
    }
  }

  const start = (mode: "check" | "record") => act(mode, () => api.record({
    mode, device: choice?.device ?? null, hostapi: choice?.hostapi ?? null, first: choice?.first ?? 1,
    rate: choice?.rate ?? null, stop_at_end: stopAtEnd, tracklist_text: mode === "record" && text.trim() ? text : null,
  }));

  // While recording, the tracklist or link can be given (or changed) too: it's sent once it reads (or is
  // cleared), for Find tracks to start with at Stop. `sent` is what the server has for this take.
  const takeOn = !!status && status.mode === "record" && status.phase !== "idle";
  const sent = useRef<string | null>(null);
  const serverText = status?.tracklist_text ?? "";
  useEffect(() => {
    if (!takeOn) { sent.current = null; return; }
    if (sent.current === null) {                    // this take, first seen: what it was started with (or given elsewhere)
      sent.current = serverText;
      if (serverText && !text.trim()) { setText(serverText); setShowText(true); }
    } else if (serverText !== sent.current && serverText !== text) {   // changed on another page (a phone)
      sent.current = serverText;
      setText(serverText);
    }
  }, [takeOn, serverText]); // eslint-disable-line react-hooks/exhaustive-deps
  const unsent = takeOn && sent.current !== null && text.trim() !== sent.current.trim()
    && (!text.trim() || !!check?.readable) ? text : null;
  async function sendTracklist() {
    if (unsent === null) return;
    sent.current = unsent;
    try {
      setStatus(await api.setRecordTracklist(unsent.trim() ? unsent : null));
    } catch (e) {
      setError(problem(e));
    }
  }
  useEffect(() => {
    if (unsent === null) return;
    const t = setTimeout(sendTracklist, 600);
    return () => clearTimeout(t);
  }, [unsent]); // eslint-disable-line react-hooks/exhaustive-deps
  const stop = () => act("stop", async () => { await sendTracklist(); return api.stopRecording(); });

  // What went wrong with the last take, said until it's dismissed (or another take starts): the server forgets it,
  // so it doesn't come back on another visit, or on another page.
  const clearResult = () => { api.clearRecordResult().then(setStatus).catch(() => {}); };

  if (!status) return <div className="mt-16 flex justify-center text-mute"><Spinner /></div>;

  const phase = status.phase;
  const recording = status.mode === "record" && phase !== "idle";
  const checking = status.mode === "check" && phase !== "idle";
  const textProblem = text.trim() && check && !check.readable ? check.problem : null;
  const rate = choice?.rate ?? dev?.default_rate ?? 48000;
  const perSecond = rate * Math.min(2, dev?.channels ?? 2) * BYTES_PER_SAMPLE;
  const diskLeft = recording && status.disk_seconds !== null ? status.disk_seconds : status.free_bytes / perSecond;

  return (
    <>
      <div className="flex items-end justify-between border-b border-ink pb-2">
        <h1 className="text-lg font-bold tracking-tight">Record</h1>
        <span className="text-xs text-mute">{recording ? `${status.device} · ${khz(status.rate ?? 0)}` : "From the audio interface, into the to-process folder"}</span>
      </div>

      {error && <div className="mt-6"><Callout tone="red" title={error} onDismiss={() => setError(null)} /></div>}
      {status.error && phase === "idle" && <div className="mt-6"><Callout tone="red" title={status.error} onDismiss={clearResult} /></div>}
      {status.result?.problem && phase === "idle" && (
        <div className="mt-6"><Callout tone="amber" title={status.result.problem} onDismiss={clearResult}>
          <Button variant="secondary" className="h-7 text-xs" onClick={() => {
            const file = status.result?.file ?? "";
            clearResult();
            go(`/?recording=${encodeURIComponent(file)}`);
          }}>
            Go to Rips
          </Button>
        </Callout></div>
      )}
      {phase === "idle" && <UnfinishedTakes takes={status.unfinished} onChanged={() => api.recordStatus().then(setStatus).catch(() => {})} />}

      {recording ? (
        <Section title="Recording" aside={phase === "saving" ? "Saving" : phase === "stopping" ? "Stopping" : (
          <span className="inline-flex items-center gap-1.5">
            <span aria-hidden className="rec-light size-2 rounded-full bg-accent" />REC
          </span>
        )}>
          <div className="flex flex-wrap items-baseline justify-between gap-x-6 gap-y-1">
            <div className="tabular text-3xl font-bold tracking-tight">{duration(status.seconds)}</div>
            <div className="text-sm" aria-live="polite">
              {phase === "recording" && status.state ? STATES[status.state] : phase === "saving" ? <>Saving the recording<Spinner /></> : <>Stopping<Spinner /></>}
            </div>
            <DiskLeft seconds={diskLeft} />
          </div>
          <div className="mt-4"><Meters channels={status.channels ?? 2} meters={meters} onResetClips={resetClips} /></div>
          <div className="mt-4"><TakeWave wave={wave} /></div>
          {status.messages.length > 0 && <div className="mt-4"><Advice messages={status.messages}
            onDismiss={(id) => act("dismiss", () => api.dismissAdvice(id))} onStop={stop} /></div>}
          <div className="mt-4">
            <TracklistBox text={text} onText={setText} check={check} open={showText} onOpen={setShowText}
              hint={status.tracklist_text ? "Find tracks starts with it at Stop" : "a link or the tracklist, given while it records: Find tracks starts at Stop"} />
          </div>
          <div className="mt-5 flex flex-wrap items-center gap-3 border-t border-dotted border-line-strong pt-4">
            <Button variant="primary" onClick={stop} busy={busy === "stop"} disabled={phase !== "recording"}>
              <span aria-hidden className="size-2.5 bg-current" /> Stop
            </Button>
            <Button variant="danger" disabled={phase !== "recording"} title="The take goes to the Trash (Put Back in Finder brings it back)"
              onClick={() => act("discard", api.discardTake)}>Start again</Button>
            <p className="ml-auto text-xs text-mute">
              {status.tracklist_text ? "At Stop, the recording goes into the to-process folder and Find tracks starts." : "At Stop, the recording goes into the to-process folder."}
              {status.stop_at_end && " It stops by itself once the needle's been up 2 minutes after the music."}
            </p>
          </div>
        </Section>
      ) : (
        <Section title="Set up">
          <div className="space-y-6">
            <div>
              <Label className="mb-2">Input</Label>
              {devices === null || choice === null ? <div className="flex h-8 items-center text-mute"><Spinner /></div>
                : devices.length === 0 ? (
                  <p className="text-sm text-accent-ink">{why ?? "No audio input found. Plug the interface in, then"} <Button variant="ghost" className="h-6 text-xs" onClick={reload}>Look again</Button></p>
                ) : (
                  <div className="flex items-start gap-2">
                    <div className="min-w-0 flex-1"><InputPicker devices={devices} value={choice} onChange={setChoice} disabled={checking} /></div>
                    <Button variant="ghost" className="text-xs" onClick={reload} disabled={checking} title="List the inputs again (an interface just plugged in)"><Icon name="reset" className="size-3.5" /></Button>
                  </div>
                )}
            </div>

            {checking ? (
              <Group legend="Check level" aside="nothing is saved">
                <p className="mb-3 text-sm text-mute">Play the loudest part of the record. The meter holds the peak (clicks don't count).</p>
                <Meters channels={status.channels ?? 2} meters={meters} onResetClips={resetClips} />
                <div className="mt-3 flex flex-wrap items-center gap-3">
                  <p className="min-w-0 flex-1 text-sm font-medium" aria-live="polite">
                    {status.peak_hold !== null && <span className="tabular mr-2 text-mute">Peak {num(status.peak_hold)} dBFS ·</span>}
                    {status.gain_advice ?? "Listening…"}
                  </p>
                  <Button variant="ghost" className="text-xs" onClick={() => { resetClips(); act("hold", api.resetHold); }}>Measure again</Button>
                  <Button variant="ghost" className="text-xs" onClick={() => act("stop", api.stopRecording)}>Stop checking</Button>
                </div>
                <p className="mt-2 text-xs text-mute">vinylrip can't change the interface's gain: turn its knob by about that much.</p>
              </Group>
            ) : null}

            <TracklistBox text={text} onText={setText} check={check} open={showText} onOpen={setShowText}
              hint="optional: given now, Find tracks starts at Stop" />

            <label className="flex items-center gap-2 text-sm">
              <input type="checkbox" className="check" checked={stopAtEnd} onChange={(e) => setStopAtEnd(e.target.checked)} />
              Stop when the record ends <span className="text-xs text-mute">(the needle up for 2 minutes after the music)</span>
            </label>
          </div>

          <div className="mt-6 flex flex-wrap items-center gap-3 border-t border-dotted border-line-strong pt-4">
            {!checking && (
              <Button variant="secondary" onClick={() => start("check")} busy={busy === "check"} disabled={!dev || phase !== "idle"}>
                Check level
              </Button>
            )}
            <span title={textProblem || undefined}>
              <Button variant="primary" onClick={() => start("record")} busy={busy === "record"} disabled={!dev || !!textProblem || !(phase === "idle" || phase === "checking")}>
                <span aria-hidden className="size-2.5 bg-clip" /> Record
              </Button>
            </span>
            <p className="text-xs text-mute">Press Record, then drop the needle: the first seconds, with the needle up, are how the app tells the needle up from the groove and the music.</p>
            <DiskLeft seconds={diskLeft} className="ml-auto" />
          </div>
        </Section>
      )}
    </>
  );
}

/** The tracklist or release link, folded away until wanted, with what's read from it (or what's wrong) under it. */
function TracklistBox({ text, onText, check, open, onOpen, hint }: {
  text: string; onText: (t: string) => void; check: TracklistCheck | null; open: boolean; onOpen: (o: boolean) => void; hint: string;
}) {
  return (
    <div>
      <button type="button" onClick={() => onOpen(!open)} aria-expanded={open} className="text-xs text-mute hover:text-ink">
        <span aria-hidden className="mr-1.5 inline-block w-2">{open ? "▾" : "▸"}</span>
        Tracklist <span className="text-faint">({hint})</span>
      </button>
      {open && (
        <div className="mt-2">
          <textarea value={text} onChange={(e) => onText(e.target.value)} rows={6} spellCheck={false}
            aria-label="Tracklist or release link" placeholder="A link to the release, or the tracklist"
            className="block w-full resize-y border border-line-strong bg-paper px-3 py-2 font-mono text-[13px] placeholder:text-faint focus:border-ink focus:outline-none" />
          <div className="mt-1.5 text-xs">
            {text.trim() && check ? (check.readable ? check.releases.map((r) => <p key={r} className="text-ink">{r}</p>)
              : <p className="text-accent-ink">{check.problem}</p>) : null}
          </div>
        </div>
      )}
    </div>
  );
}

function DiskLeft({ seconds, className }: { seconds: number; className?: string }) {
  const low = seconds < 30 * 60;
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60);
  return (
    <span className={cx("tabular text-xs", low ? "text-accent-ink" : "text-mute", className)}
      title="How long it can record before the disk is full (24-bit). It stops before then, keeping what's recorded.">
      {h ? `${h} h ${m} min` : `${m} min`} of disk left
    </span>
  );
}

/** Takes that were being recorded when vinylrip or the Mac stopped: made whole up to there, or thrown away. */
export function UnfinishedTakes({ takes, onChanged, className = "mt-6" }: { takes: Unfinished[]; onChanged: () => void; className?: string }) {
  const [error, setError] = useState<string | null>(null);
  if (!takes.length) return null;
  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(problem(e));
    }
    onChanged();
  }
  return (
    <div className={className}>
      <Callout tone="amber" title={takes.length === 1 ? "A take didn't finish recording: vinylrip or the Mac stopped while it recorded." : `${takes.length} takes didn't finish recording: vinylrip or the Mac stopped while they recorded.`}>
        <ul className="space-y-1">
          {takes.map((t) => (
            <li key={t.name} className="flex flex-wrap items-center gap-2">
              <span className="min-w-0 flex-1 truncate">{t.name} <span className="text-xs text-mute">· {size(t.bytes)}</span></span>
              <Button variant="ghost" className="h-7 text-xs" onClick={() => run(async () => {
                const r = await api.recover(t.name);
                go(`/?recording=${encodeURIComponent(r.saved)}`);
              })}>Recover it</Button>
              <Button variant="danger" className="h-7 text-xs" title="It goes to the Trash" onClick={() => run(() => api.throwAway(t.name))}>Throw away</Button>
            </li>
          ))}
        </ul>
        <p className="mt-2 text-xs text-mute">Recovering keeps it up to a few seconds before it stopped, and puts it in the to-process folder.</p>
        {error && <p className="mt-2 text-xs text-accent-ink">{error}</p>}
      </Callout>
    </div>
  );
}
