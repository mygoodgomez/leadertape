// Recording: from the audio interface, a whole record side after side, into the Recordings folder, with advice
// while it records. Set up and Record on New rip (or on a rip waiting for its take); the take then shows on its
// rip. The recording happens in the server (see src/leadertape/server/recorder.py), so it carries on if this page
// is closed.

import { memo, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import { refreshActivity, takeTold, useActivity, useTakeSeconds } from "./activity";
import { ActionBar } from "./frame";
import { host, useHostEvent, type MicrophoneAllowed } from "./host";
import { useLiveCheck, type Listening } from "./listening";
import { choiceKept, findDevice, keptIsHere, khz, savedChoice, useInterfaces, willRecordFrom, type InputChoice } from "./interfaces";
import {
  api, problem, setOnline, type InputDevice, type Job, type RecordMessage, type RecordMessages,
  type RecordMeter, type RecordSnapshot, type RecordStatus, type RecordWave,
} from "./api";
import { useTheme } from "./theme";
import { useSystemSettings } from "./systemSettings";
import { hatch, setup, useWidth } from "./Waveform";
import type { RipChoices } from "./choices";
import { useReleases } from "./ReleaseSearch";
import { played, said, sideNow, sidesOf, type Said, type Sides } from "./sides";
import { ReleaseInfoField, isSearch, sendable, type Checked, type useRipTracklist } from "./Tracklist";
import {
  BRACKETED, Brackets, Button, Callout, CANVAS_FONT, colours, cx, duration, help, Icon, Label,
  LoadingInterfaces, num, Section, Select, Sign, size, Spinner, Tip, Warn,
} from "./ui";

const FLOOR_DB = -60;                 // the meters' and waveform's lowest level
const TARGET: [number, number] = [-16, -6];   // where the loudest parts should peak (levels.TARGET)
const HOLD_MS = 2000;                 // how long a meter holds its peak
const FRAME_S = 0.05;                 // a meter frame
const BYTES_PER_SAMPLE = 3;           // 24-bit
// The waveform shows the last WINDOW_S of the take. New audio is drawn at Now, NOW_AT of the way across, and slides
// left; what's right of Now stays empty.
const WINDOW_S = 6 * 60;
const NOW_AT = 0.84;
const WINDOW_FRAMES = WINDOW_S / FRAME_S;

// --- the take, as the server tells it ----------------------------------------------------------------

/** The last six minutes of the take at the meters' rate, each frame's peak (dBFS, the louder channel), from the
 * frames the server sends: frame f is at `peaks[f % WINDOW_FRAMES]`, for the last WINDOW_FRAMES of `frames`. */
interface Recent { peaks: Float32Array; frames: number }

/** The last six minutes, from the whole take's waveform the server keeps (recorder.Wave, each point `per` frames):
 * as fine as it is, until the frames that follow come one by one. */
function recentOf(w: RecordWave): Recent {
  const r: Recent = { peaks: new Float32Array(WINDOW_FRAMES).fill(-Infinity), frames: w.frames };
  for (let f = Math.max(0, w.frames - WINDOW_FRAMES); f < w.frames; f++) {
    r.peaks[f % WINDOW_FRAMES] = w.points[Math.floor(f / w.per)] ?? -Infinity;
  }
  return r;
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

/** The take: its status, its last six minutes and the meters, live from /api/record/events. The recording's time
 * goes to the activity too (`takeTold`), so every clock on the page counts from the same moment. */
export function useTake() {
  const [status, setStatus] = useState<RecordStatus | null>(null);
  const [meters, setMeters] = useState<Channel[]>([]);
  const recent = useRef<Recent>(recentOf({ points: [], per: 1, frames: 0 }));

  useEffect(() => {
    const es = new EventSource("/api/record/events");
    es.onopen = () => setOnline(true);
    es.addEventListener("snapshot", (e) => {
      const { wave, seq: _seq, ...rest } = JSON.parse((e as MessageEvent).data) as RecordSnapshot;
      recent.current = recentOf(wave);
      takeTold(rest);
      setStatus(rest);
    });
    es.addEventListener("status", (e) => {
      const s = JSON.parse((e as MessageEvent).data) as RecordStatus;
      if (s.phase === "starting") {                     // a new take: a new waveform and meters
        recent.current = recentOf({ points: [], per: 1, frames: 0 });
        setMeters([]);
      }
      takeTold(s);
      setStatus(s);
    });
    es.addEventListener("messages", (e) => {
      const m = JSON.parse((e as MessageEvent).data) as RecordMessages;
      setStatus((s) => s && { ...s, ...m });
    });
    es.addEventListener("meter", (e) => {
      const m = JSON.parse((e as MessageEvent).data) as RecordMeter;
      const r = recent.current;
      for (const p of m.peaks) r.peaks[r.frames++ % WINDOW_FRAMES] = Math.max(...p);
      setMeters((prev) => nextMeters(prev, m));
    });
    es.onerror = () => {
      if (es.readyState === EventSource.CONNECTING) setOnline(false);
    };
    return () => es.close();
  }, []);

  return { status, meters, recent, setStatus, resetClips: () => setMeters((ms) => ms.map((c) => ({ ...c, clip: false }))) };
}

// --- choosing the input ------------------------------------------------------------------------------


/** The interfaces there are now (asked afresh, so an interface just plugged in shows; see interfaces.ts). */
export function useInputs() {
  return useInterfaces({ fresh: true });
}


/** The interface, which pair of its inputs, and the sample rate it's set to (Leadertape doesn't change it), side by side. `fallback`: the interface shown is
 * only the one "Record" falls back on (none kept, or the kept one unplugged), so choosing it keeps it. */
const RATE_TIP = "The rate the interface is set to, which it records at. To record at another, set the interface to it in Audio MIDI Setup or its own app.";

export function InputPicker({ devices, value, onChange, disabled = false, fallback = false }: {
  devices: InputDevice[]; value: InputChoice; onChange: (c: InputChoice) => void; disabled?: boolean; fallback?: boolean;
}) {
  const dev = findDevice(devices, value);
  const pairs = dev ? Math.max(1, Math.floor(dev.channels / 2)) : 1;
  const key = (d: InputDevice) => `${d.hostapi}\u0000${d.name}`;
  const twice = (d: InputDevice) => devices.filter((x) => x.name === d.name).length > 1;
  const inputs = dev?.channels === 1 ? [{ value: 1, label: "Input 1" }]
    : Array.from({ length: pairs }, (_, k) => 2 * k + 1).map((f) => ({ value: f, label: `Inputs ${f}–${f + 1}` }));
  return (
    <div className="space-y-2">
      <div className="grid grid-cols-[minmax(0,1fr)_minmax(0,9rem)_auto] gap-2">
        <Select label="Interface" disabled={disabled} value={dev ? key(dev) : null} placeholder="Choose the audio interface" repick={fallback}
          options={devices.map((d) => ({
            value: key(d), label: twice(d) ? `${d.name} · ${d.hostapi}` : d.name,
            note: d.default ? "the Mac's default input" : undefined,
          }))}
          onChange={(k) => {
            const d = devices.find((x) => key(x) === k);
            if (d) onChange({ device: d.name, hostapi: d.hostapi, first: 1 });
          }} />
        <Select label="Inputs" disabled={disabled || !dev} value={dev ? value.first : null} options={inputs}
          onChange={(first) => onChange({ ...value, first })} />
        {/* Text, not a box: there's nothing to choose (Leadertape doesn't set the rate). */}
        <p aria-label="Sample rate" className={cx("flex h-control items-center px-1 text-sm whitespace-nowrap", (disabled || !dev) && "text-mute")}>
          {dev ? <Tip tip={RATE_TIP}>{khz(dev.default_rate)}</Tip> : null}
        </p>
      </div>
      {dev && dev.channels === 1 && <p className="text-xs text-mute">This interface has one input: it records one channel.</p>}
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
      <button type="button" onClick={onResetClip} {...help(ch?.clip ? "It reached the top: clipped. Click to reset." : "Clipping indicator: Lights up when the audio is too loud")}
        aria-label={`${label} clip light${ch?.clip ? ": clipped" : ""}`}
        className={cx("size-4 shrink-0 border", ch?.clip ? "border-clip bg-clip" : "border-line-strong bg-panel")} />
    </div>
  );
}

function Scale() {
  const marks = [-60, -48, -36, -24, -12, 0];
  return (
    <div className="flex items-center gap-2" aria-hidden>
      <span className="w-3" />
      <div className="relative h-3 flex-1 text-scale text-mute">
        {marks.map((m) => (
          <span key={m} className="tabular absolute -translate-x-1/2"
            style={{ left: `${pos(m) * 100}%` }}>{m === 0 ? "0" : num(m, 0)}</span>
        ))}
      </div>
      <span className="w-12 text-scale text-mute">dBFS</span><span className="size-4" />
    </div>
  );
}

/** `aim`: "aim here" over the band the loudest parts should peak in, where the level's being set. */
export function Meters({ channels, meters, onResetClips, aim = false }: {
  channels: number; meters: Channel[]; onResetClips: () => void; aim?: boolean;
}) {
  const labels = channels === 1 ? ["M"] : ["L", "R"];
  return (
    <div className="space-y-1.5">
      {aim && (
        <div className="flex items-center gap-2 text-xs font-bold">
          <span className="w-3" />
          <span className="relative h-4 flex-1">
            <span className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${50 * (pos(TARGET[0]) + pos(TARGET[1]))}%` }}>aim here</span>
          </span>
          <span className="w-12" /><span className="size-4" />
        </div>
      )}
      {labels.map((l, i) => <Meter key={l} label={l} ch={meters[i]} onResetClip={onResetClips} />)}
      <Scale />
    </div>
  );
}

// --- the monitor -------------------------------------------------------------------------------------

const MONITOR_TIP = "Plays the input through the system's output as it comes in. Your interface may already let "
  + "you hear its inputs with no delay (direct monitoring). Use that if it does: Leadertape's monitor is a little "
  + "behind.";
const MICROPHONE_TIP = "Leadertape doesn't play a microphone (the Mac's, a display's, a phone's or headphones'), so it can't "
  + "feed back through the speakers or play the room into headphones.";

/** Monitor: the input played through the Mac's current output while the page listens or records (see
 * server/recorder.py). One state for every page, kept as it was left; off for this take if it stopped by itself,
 * saying why. Greyed out for a microphone (`microphone`: the Mac's, a display's, a phone's or headphones'). */
export function MonitorButton({ status, microphone, setStatus, small = false }: {
  status: RecordStatus; microphone: boolean; setStatus: (s: RecordStatus) => void; small?: boolean;      // small: in a box's title
}) {
  const [error, setError] = useState<string | null>(null);
  const on = status.monitor && !microphone;
  const why = microphone ? null : status.monitor_problem ?? error;
  const tip = microphone ? MICROPHONE_TIP
    : on && status.monitor_output ? `Playing to “${status.monitor_output}”. Press to stop monitoring.`
    : MONITOR_TIP;
  const press = () => {
    setError(null);
    api.monitor(!on).then(setStatus).catch((e) => setError(problem(e)));
  };
  return (
    <div className="flex shrink-0 items-center gap-2">
      {why && <div className={small ? undefined : "max-w-64"} aria-live="polite"><Warn small>{why}</Warn></div>}
      {/* (A disabled button can't give its reason itself in every browser: the wrapper does.) */}
      <span {...help(tip)}>
        <button type="button" aria-pressed={on} disabled={microphone} onClick={press}
          className={cx("inline-flex items-center gap-2 border transition-colors select-none", small ? "h-small px-2 text-xs" : "h-control px-3 text-sm",
            "disabled:cursor-not-allowed disabled:border-dashed disabled:border-faint disabled:text-mute",
            on ? "border-ink bg-ink text-paper"
              : "border-ink bg-panel text-ink enabled:hover:bg-ink enabled:hover:text-paper")}>
          <Icon name="headphones" className="size-3.5" /> Monitor
        </button>
      </span>
    </div>
  );
}

const AXIS_H = 22;                    // (px) under the waveform: each minute's time

/** The last six minutes of the take, drawn as the rip's waveform is: the loudest peak in each pixel's time, solid in
 * proportion to full scale, with the quiet detail (the meters' dB scale) behind it in hairlines. The newest audio is
 * at the Now line ("End" once it's stopped) and slides left; until six minutes have passed, it starts at a dashed
 * "Start". Each minute's time under it. Drawn in an animation frame when there's something new (so not
 * while the tab is hidden), and never because something else on the page changed. */
const TakeWave = memo(function TakeWave({ recent, ended, height = 150 }: {
  recent: RefObject<Recent>; ended: boolean; height?: number;
}) {
  const theme = useTheme();     // redrawn in the page's colours when light or dark changes
  const ref = useRef<HTMLCanvasElement>(null);
  const pressedLabel = useRef<HTMLSpanElement>(null);
  const box = useRef<HTMLDivElement>(null);
  const width = useWidth(box);
  const now = Math.floor(width * NOW_AT);                   // (px) Now: the audio is drawn in the columns left of it

  useEffect(() => {
    let frame = 0, drawn = -1;
    const draw = () => {
      frame = requestAnimationFrame(draw);
      const canvas = ref.current, r = recent.current;
      if (!canvas || !width || r.frames === drawn) return;
      drawn = r.frames;
      const full = height + AXIS_H, dpr = window.devicePixelRatio || 1;
      let ctx: CanvasRenderingContext2D;
      if (canvas.width === Math.round(width * dpr) && canvas.height === Math.round(full * dpr)) {
        ctx = canvas.getContext("2d")!;
        ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
        ctx.clearRect(0, 0, width, full);
      } else ctx = setup(canvas, width, full);
      const c = colours();
      const perPx = WINDOW_S / now;                         // (s) a pixel's time
      const total = r.frames * FRAME_S;                     // (s) recorded
      const xOf = (t: number) => now - (total - t) / perPx;
      const mid = height / 2, half = mid - 6;

      ctx.font = CANVAS_FONT;
      ctx.textAlign = "center";
      ctx.textBaseline = "top";
      for (let m = Math.max(0, Math.ceil((total - WINDOW_S) / 60)); m * 60 <= total; m++) {
        const x = Math.round(xOf(m * 60));
        if (x < 0) continue;
        ctx.fillStyle = c.line;                             // a hairline at each minute, and its time under it
        ctx.fillRect(x, 0, 1, height);
        ctx.fillStyle = c.lineStrong;
        ctx.fillRect(x, height, 1, 4);
        if (x >= 16 && x <= now - 16) {
          ctx.fillStyle = c.mute;
          ctx.fillText(duration(m * 60), x, height + 7);
        }
      }
      ctx.fillStyle = c.lineStrong;
      ctx.fillRect(0, height, width, 1);
      ctx.strokeStyle = c.line;                             // the band the loudest parts should peak in
      ctx.setLineDash([2, 3]);
      for (const db of TARGET) {
        const y = pos(db) * half;
        ctx.beginPath(); ctx.moveTo(0, mid - y); ctx.lineTo(now, mid - y); ctx.moveTo(0, mid + y); ctx.lineTo(now, mid + y); ctx.stroke();
      }
      // Each column: the loudest of the frames in its time.
      const detail = hatch(ctx, c.ink);
      const first = Math.max(0, r.frames - WINDOW_FRAMES);
      for (let x = 0; x < now; x++) {
        const end = Math.floor((total - (now - x - 1) * perPx) / FRAME_S);   // (frames) the column's time
        if (end <= first) continue;                         // before Record was pressed, or six minutes ago
        const a = Math.max(first, Math.floor((total - (now - x) * perPx) / FRAME_S));
        const b = Math.min(r.frames, Math.max(a + 1, end));
        let peak = -Infinity;
        for (let f = a; f < b; f++) peak = Math.max(peak, r.peaks[f % WINDOW_FRAMES]);
        if (!Number.isFinite(peak)) continue;
        const quiet = Math.max(0.5, pos(peak) * half);
        const loud = Math.max(0.5, Math.min(1, 10 ** (peak / 20)) * half);
        ctx.fillStyle = detail;
        ctx.fillRect(x, mid - quiet, 1, 2 * quiet);
        ctx.fillStyle = c.ink;
        ctx.fillRect(x, mid - loud, 1, 2 * loud);
      }
      const pressed = Math.round(xOf(0));                   // the "Start" marker, until it's slid out of view
      const label = pressedLabel.current;
      if (pressed > 0) {
        ctx.strokeStyle = c.mute;
        ctx.setLineDash([3, 3]);
        ctx.beginPath(); ctx.moveTo(pressed + 0.5, 0); ctx.lineTo(pressed + 0.5, height); ctx.stroke();
      }
      ctx.setLineDash([]);
      if (label) {
        label.hidden = pressed <= 0;
        label.style.left = `${pressed}px`;
        label.style.transform = pressed < 120 ? "none" : "translateX(-100%)";
      }
      ctx.fillStyle = c.accent;                             // Now
      ctx.fillRect(now, 0, 1, height);
    };
    frame = requestAnimationFrame(draw);
    return () => cancelAnimationFrame(frame);
  }, [recent, width, height, now, theme]);

  return (
    <div ref={box} className="relative">
      <canvas ref={ref} className="block" aria-label="The recording's waveform" style={{ height: height + AXIS_H }} />
      <span ref={pressedLabel} hidden className="absolute bottom-[30px] caps px-2 whitespace-nowrap text-ink-2">
        Start
      </span>
      <span className="absolute top-2 caps pl-2 text-accent-ink" style={{ left: now }}>
        {ended ? "End" : "Now"}
      </span>
    </div>
  );
});

// --- advice ------------------------------------------------------------------------------------------

const AUTO_STOP = "#/settings/recording";

function Dismiss({ id, onDismiss }: { id: string; onDismiss: (id: string) => void }) {
  return (
    <button type="button" onClick={() => onDismiss(id)} aria-label="Dismiss" {...help("Dismiss")}
      className="grid size-5 shrink-0 place-items-center text-mute hover:text-ink"><Icon name="close" className="size-3" /></button>
  );
}

/** What means starting the side again, at the top of the Recording box, big enough to read from the turntable: what's
 * wrong, what to do about it, the button that does it, and Carry on, which puts it away. More than one at a time is a
 * list in the same warning. `side`: the side to start again, while the take has no other (it can't keep one side and
 * lose the next yet); after that, the button says it's the whole recording that goes. */
function Alerts({ status, side, busy, onStartAgain, onCarryOn }: {
  status: RecordStatus; side: string | null; busy: boolean; onStartAgain: () => void; onCarryOn: (ids: string[]) => void;
}) {
  const restart = status.messages.filter((m) => m.level === "restart");
  if (!restart.length) return null;
  return (
    <div aria-live="polite" data-notice="look" className="flex border-b border-ink text-sm">
      <Sign kind="look" className="h-auto w-[40px]" />
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-2 px-3.5 py-3">
        <ul className="min-w-0 flex-1 basis-72 space-y-2">
          {/* (The recorder's whole sentence is in the balloon: when it first happened, too.) */}
          {restart.map((m) => <li key={m.id} {...help(m.text, true)}><strong className="block">{m.title}</strong>{m.fix}</li>)}
        </ul>
        <div className="flex shrink-0 items-center gap-2">
          <Button variant="sure" busy={busy} onClick={onStartAgain}
            {...help(side ? AGAIN_TIP : "The whole recording goes to the Trash, the sides before this one too (Put Back in Finder brings it back); the rip stays, to record again")}>
            {side ? `Start side ${side} again` : "Start again"}
          </Button>
          <Button variant="quiet" onClick={() => onCarryOn(restart.map((m) => m.id))}>Carry on</Button>
        </div>
      </div>
    </div>
  );
}

const AGAIN_TIP = "The recording goes to the Trash (Put Back in Finder brings it back); the rip stays, to record again";

/** The recorder's calmer advice, each line dismissable; that nothing's wrong, when nothing is; and what happens at the
 * side's end (`more`: there's another side after this one, or may be). What's to fix waits for the next record, so it's
 * headed so once this one's `over`. */
function Notes({ status, recording, over, more, onDismiss, onStop }: {
  status: RecordStatus; recording: boolean; over: boolean; more: boolean; onDismiss: (id: string) => void; onStop: () => void;
}) {
  const messages = status.messages;
  const fix = messages.filter((m) => m.level === "fix");
  const info = messages.filter((m) => m.level === "info" && m.id !== "run_out");        // (the panel says the side's over)
  const line = (m: RecordMessage) => (
    <li key={m.id} className="flex items-start gap-2">
      <Icon name="alert" className={cx("mt-0.5 size-3.5 shrink-0", m.level === "fix" && "text-accent-ink")} />
      <span className="min-w-0 flex-1">{m.text}</span>
      {m.id === "needle_up" && recording && <Button variant="quiet" small className="-my-1" onClick={onStop}>Stop now</Button>}
      <Dismiss id={m.id} onDismiss={onDismiss} />
    </li>
  );
  return (
    <div aria-live="polite" className="space-y-4 text-sm">
      {fix.length > 0 && (
        <div>
          {(over || !recording) && <Label className="mb-2">To fix before the next record</Label>}
          <ul className="space-y-2">{fix.map(line)}</ul>
        </div>
      )}
      {info.length > 0 && <ul className="space-y-2">{info.map(line)}</ul>}
      {!fix.length && !messages.some((m) => m.level === "restart") && (
        <p className="flex items-start gap-2"><Icon name="check" className="mt-0.5 size-3.5 shrink-0" />Things look good so far!</p>
      )}
      {recording && (
        <div>
          <p className="text-mute">
            {more && "Flip the record when this side ends. "}
            {status.stop_at_end ? `The recording will stop by itself ${inWords(status.stop_after_s)} after the music is done.`
              : "It keeps recording until you press “Stop”."}
          </p>
          <a href={AUTO_STOP} className={cx(BRACKETED, "mt-1 -ml-1.5")}><Brackets>Auto-stop settings</Brackets></a>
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
  const [kept, setKept] = useState<InputChoice | null>(null);       // as Settings keeps it
  useEffect(() => {
    api.settings().then((s) => {
      setKept(savedChoice(s));
      setChoice((c) => c ?? savedChoice(s));
    }).catch(() => setChoice((c) => c ?? { device: null, hostapi: null, first: 1 }));
  }, []);
  const dev = devices && choice ? findDevice(devices, choice) : undefined;
  useEffect(() => {
    if (devices?.length && choice && !dev) setChoice(willRecordFrom(devices, choice)!.choice);
  }, [devices, choice, dev]);
  /** Chosen, and kept in Settings at once (as Settings' own picker does). */
  const choose = (c: InputChoice) => {
    setChoice(c);
    setKept(c);
    api.saveSettings({ record_device: c.device, record_hostapi: c.hostapi, record_first: c.first })
      .then(choiceKept).catch(() => {});
  };
  return { devices, why, reload, choice, setChoice, choose, kept, dev };
}

/** "Scarlett 2i2 · inputs 1–2 · 48 kHz" */
function inputLine(dev: InputDevice, c: InputChoice) {
  return [dev.name, dev.channels > 2 && `inputs ${c.first}–${c.first + 1}`, khz(dev.default_rate)].filter(Boolean).join(" · ");
}

/** Set up and press Record, for a rip waiting for its take (New rip has RecordItNow, below), with the same live meter
 * (see listening.ts). (`rip` not given: a new rip, as New rip was before its live meter.) `tracklist` is the
 * tracklist's field; a new rip's text goes with Record. Record waits while a rip's files are made (the two never run
 * at once), or another take records. */
export function RecordPanel({ rip, tracklist, tracklistText, tracklistProblem, onRecording }: {
  rip?: Job; tracklist: ReactNode; tracklistText: string | null; tracklistProblem: string | null;
  onRecording: (job: string) => void;
}) {
  const { status, meters, setStatus, resetClips } = useTake();
  const { devices, why, reload, choice, setChoice, dev } = useInputChoice();
  const recordPressed = useRef(false);
  const live = useLiveCheck({ status, setStatus, devices, choice, dev, recordPressed });
  const activity = useActivity();
  const [changing, setChanging] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const record = async () => {
    recordPressed.current = true;
    setBusy("record");
    setError(null);
    try {
      const s = await api.record({
        mode: "record", device: choice?.device ?? null, hostapi: choice?.hostapi ?? null, first: choice?.first ?? 1,
        job: rip?.id ?? null,     // auto-stop: as Settings says
        tracklist_text: !rip ? tracklistText : null,
      });
      setStatus(s);
      if (s.job) {
        refreshActivity();
        onRecording(s.job);
      }
    } catch (e) {
      setError(problem(e));
      recordPressed.current = false;
    } finally {
      setBusy(null);
    }
  };

  if (!status) return <div className="mt-16 flex justify-center text-mute"><Spinner /></div>;

  const phase = status.phase;
  // (Not its own, in the moment before its page shows.)
  const elsewhere = status.mode === "record" && phase !== "idle" && !recordPressed.current ? status.job : undefined;
  const making = activity?.running?.status === "rendering" ? activity.running : null;
  const waitFor = elsewhere !== undefined ? "Another rip is recording."
    : making ? "Recording waits while the files are made."
    : !dev ? "Choose the audio interface first." : tracklistProblem;
  const rate = dev?.default_rate ?? 48000;
  const diskLeft = status.free_bytes / (rate * Math.min(2, dev?.channels ?? 2) * BYTES_PER_SAMPLE);

  return (
    <Section title="Record" aside={<DiskLeft seconds={diskLeft} />}>
      {error && <div className="mb-5"><Callout kind="failed" title={error} onDismiss={() => setError(null)} /></div>}
      {/* What went wrong with the last take, said once (Record may have said it already; a check's, the line under
          the meter says). */}
      {status.error && phase === "idle" && status.mode !== "check" && status.error !== error && (
        <div className="mb-5"><Callout kind="failed" title={status.error} onDismiss={() => api.clearRecordResult().then(setStatus).catch(() => {})} /></div>
      )}
      <div className="space-y-6">
        <div>
          <Label className="mb-2">Interface</Label>
          {devices === null || choice === null ? <LoadingInterfaces className="h-control" />
            : devices.length === 0 ? (
              <Warn>{why ?? "No audio interface found. Plug it in, then"} <Button variant="quiet" small onClick={reload}>Look again</Button></Warn>
            ) : changing || !dev ? (
              <div className="flex items-start gap-2">
                <div className="min-w-0 flex-1"><InputPicker devices={devices} value={choice} onChange={setChoice} disabled={busy === "record"} /></div>
                <Button variant="quiet" small onClick={reload} aria-label="Refresh the list" {...help("List the interfaces again (one just plugged in)")}><Icon name="reset" className="size-3.5" /></Button>
                {dev && <Button variant="quiet" small onClick={() => setChanging(false)}>Done</Button>}
              </div>
            ) : (
              <p className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm">
                <span className="font-medium">{inputLine(dev, choice)}</span>
                <button type="button" className={cx(LINK, "text-xs text-mute")} onClick={() => setChanging(true)}>Change</button>
              </p>
            )}
          {dev && (
            <>
              <div className="mt-4">
                <Meters aim channels={live.ours ? status.channels ?? 2 : Math.min(2, dev.channels)} meters={live.ours ? meters : []}
                  onResetClips={resetClips} />
              </div>
              <div className="mt-3 flex items-start gap-3">
                <div className="min-w-0 flex-1">
                  <CheckLine status={status} live={live} onMeasureAgain={() => {
                    resetClips();
                    api.resetHold().then(() => api.recordStatus()).then(setStatus).catch(() => {});
                  }} />
                </div>
                <MonitorButton status={status} setStatus={setStatus} microphone={dev.microphone || (live.ours && status.microphone)} />
              </div>
            </>
          )}
        </div>

        <div>
          <Label className="mb-2">Release info <span className="font-normal normal-case tracking-normal">· optional: given now (or while it records), “ID tracks” starts at “Stop”</span></Label>
          {tracklist}
        </div>
      </div>

      <div className="mt-6 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line pt-4">
        <span {...help(waitFor ?? undefined)}>
          <Button variant="primary" onClick={record} busy={busy === "record"}
            disabled={!!waitFor || live.pending || !(phase === "idle" || phase === "checking")}>
            <span aria-hidden className="size-2.5 bg-clip" /> Record
          </Button>
        </span>
        <p className="min-w-0 flex-1 text-xs text-mute">
          {elsewhere ? <>Another rip is recording: <a href={`#/rip/${elsewhere}`} className={LINK}>open it</a>.</>
            : waitFor ?? "Press “Record”, then drop the needle: the first seconds, with the needle up, are how Leadertape tells the needle up from the groove and the music."}
        </p>
      </div>
    </Section>
  );
}

// --- New rip: the live meter and Record -------------------------------------------------------------

/** What the live meter says under it (New rip, a rip's own Record box, Settings › Recording): the advice for the
 * loudest peak held, or why it isn't listening. It listens all the time (see listening.ts). */
export function CheckLine({ status, live, onMeasureAgain }: {
  status: RecordStatus; live: Listening; onMeasureAgain: () => void;
}) {
  const quiet = "text-mute";
  const button = cx(LINK, "text-xs");
  if (!live.ours) {
    return (
      <p className={cx("text-sm", quiet)} aria-live="polite">
        {status.mode === "record" && status.phase !== "idle" ? "The interface is recording."
          : live.error ? <span className="text-ink"><Icon name="alert" className="mr-2 inline-block size-3.5 align-[-2px] text-accent-ink" />{live.error}</span>
          : live.elsewhere ? `Another window is listening to “${live.elsewhere}”.`
          : <>Listening to the interface<Spinner /></>}
      </p>
    );
  }
  const advice = status.gain_advice;
  const right = advice?.startsWith("The level's right");
  return (
    <p className="flex items-baseline gap-2 pt-1 text-sm" aria-live="polite">
      {advice && <Icon name={right ? "check" : "alert"} className={cx("size-3.5 shrink-0 translate-y-0.5", !right && "text-accent-ink")} />}
      <span className="min-w-0 flex-1 leading-6">
        {/* The advice explains itself, as a label does; the buttons after it are only buttons. */}
        <Tip tip={advice && !right ? "Leadertape can't change the interface's gain: turn its knob by about that much." : undefined}
          className="font-bold">{advice ?? "Play the loudest part of the record…"}</Tip>{" "}
        <button type="button" className={cx(button, "text-mute")} onClick={onMeasureAgain}>Measure again</button>
      </span>
    </p>
  );
}

/** New rip's "Record it now": the interface, its inputs and rate (a change is kept in Settings at once), the live meter
 * (see listening.ts), and "Record", with what to do beside it. The release info typed below goes with Record
 * (`tracklistText`, unless it can't be read: `tracklistProblem`), and so does what the rip will make (`makes`: what
 * isn't as Settings says). Record waits while a rip's files are made, or another rip records. */
export function RecordItNow({ tracklistText, tracklistProblem, makes, onRecording, className }: {
  tracklistText: string | null; tracklistProblem: string | null; makes: RipChoices; onRecording: (job: string) => void;
  className?: string;
}) {
  const { status, meters, setStatus, resetClips } = useTake();
  const { devices, why, reload, choice, choose, kept, dev } = useInputChoice();
  const activity = useActivity();
  const recordPressed = useRef(false);
  const live = useLiveCheck({ status, setStatus, devices, choice, dev, recordPressed });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const record = async () => {
    recordPressed.current = true;
    setBusy(true);
    setError(null);
    try {
      const s = await api.record({
        mode: "record", device: choice?.device ?? null, hostapi: choice?.hostapi ?? null, first: choice?.first ?? 1,
        job: null, tracklist_text: tracklistText, ...makes,       // auto-stop: as Settings says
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
  // (Not its own, in the moment before its page shows.)
  const elsewhere = status?.mode === "record" && phase !== "idle" && !recordPressed.current ? status.job : undefined;
  const making = activity?.running?.status === "rendering" ? activity.running : null;
  const waitFor = elsewhere !== undefined ? "Another rip is recording."
    : making ? "Recording waits while the files are made."
    : !dev ? "Choose the audio interface first."
    : tracklistProblem ? "The release info can't be read: fix it, or empty the box." : null;
  const rate = dev?.default_rate ?? 48000;
  const diskLeft = status ? status.free_bytes / (rate * Math.min(2, dev?.channels ?? 2) * BYTES_PER_SAMPLE) : null;
  const listed = status !== null && devices !== null && choice !== null;

  return (
    <>
      <Section title="Record it now" aside={diskLeft !== null && <DiskLeft seconds={diskLeft} />} className={className}>
        {error && <div className="mb-5"><Callout kind="failed" title={error} onDismiss={() => setError(null)} /></div>}
        {/* What went wrong with the last take, said once (Record may have said it already; a check's, the line under
            the meter says). */}
        {status?.error && phase === "idle" && status.mode !== "check" && status.error !== error && (
          <div className="mb-5"><Callout kind="failed" title={status.error}
            onDismiss={() => api.clearRecordResult().then(setStatus).catch(() => {})} /></div>
        )}
        {/* (While the interfaces are asked for, everything's in its place but the interface, so the box doesn't jump
            as the app opens.) */}
        {devices?.length === 0 ? (
            <Callout title="No audio interface found">
              {why && <p className="mb-2 text-mute">{why}</p>}
              <p className="flex flex-wrap items-center gap-x-2">
                Plug the interface in, then refresh the list
                <Button variant="quiet" small onClick={reload} aria-label="Refresh the list"
                  {...help("List the interfaces again")}>
                  <Icon name="reset" className="size-3.5" />
                </Button>
              </p>
            </Callout>
          ) : (
            <>
              <div className="flex items-start gap-1">
                <div className="min-w-0 flex-1">
                  {listed ? <InputPicker devices={devices} value={choice} onChange={choose} disabled={busy}
                    fallback={!kept || !keptIsHere(devices, kept)} /> : <LoadingInterfaces className="h-control" />}
                </div>
                {/* (Its room is there before it is, so the picker comes in at the width it stays at.) */}
                <span className="size-control shrink-0">
                  {listed && (
                    <button type="button" onClick={reload} aria-label="Refresh the list"
                      {...help("List the interfaces again (one just plugged in)")}
                      className="grid size-control place-items-center text-mute transition-colors hover:text-ink">
                      <Icon name="reset" className="size-3.5" />
                    </button>
                  )}
                </span>
              </div>
              <div className="h-1.5" />
              <Meters aim channels={live.ours ? status?.channels ?? 2 : Math.min(2, dev?.channels ?? 2)} meters={live.ours ? meters : []}
                onResetClips={resetClips} />
              {/* (As tall as the longest advice, from before there's any: two lines, or three in a narrow box. It changes
                  with the level, and Record under it mustn't move. What's beside Record takes two lines there too.) */}
              <div className="@container mt-3">
                <div className="flex min-h-[3.25rem] items-start gap-3 @max-[510px]:min-h-[4.75rem]">
                  {listed && (
                    <>
                      <div className="min-w-0 flex-1">
                        <CheckLine status={status} live={live} onMeasureAgain={() => {
                          resetClips();
                          api.resetHold().then(() => api.recordStatus()).then(setStatus).catch(() => {});
                        }} />
                      </div>
                      <MonitorButton status={status} setStatus={setStatus} microphone={!!dev?.microphone || (live.ours && status.microphone)} />
                    </>
                  )}
                </div>
              </div>
            </>
          )}
        <div className="@container mt-4">
          <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-2 border-t border-line pt-4 @max-[510px]:min-h-[64px]">
            <MicrophoneRefused />
            <p className={cx("min-w-0 flex-[1_1_12rem]", waitFor ? "text-sm text-ink-2" : "text-lg")}>
              {elsewhere ? <>Another rip is recording: <a href={`#/rip/${elsewhere}`} className={LINK}>open it</a>.</>
                : waitFor ?? "Press “Record”, then drop the needle."}
            </p>
            <span {...help(waitFor ?? "The first seconds, with the needle up, are how Leadertape tells the needle up from the groove and the music.")}>
              <Button variant="record" onClick={record} busy={busy}
                disabled={!status || !!waitFor || live.pending || !(phase === "idle" || phase === "checking")}>
                {!busy && <span aria-hidden className="size-2 rounded-full bg-current" />} Record
              </Button>
            </span>
          </div>
        </div>
      </Section>
    </>
  );
}

/** In the Mac app, when macOS doesn't let Leadertape record: its Microphone permission covers the interface too, and
 * refused, a recording is silent with nothing else to say why. Refused, macOS doesn't ask again by itself, so a
 * button has it asked again (or opens System Settings where it can't be). Where macOS asks only once Leadertape opens
 * again (`reopen`: macOS 14), a button for that. Nothing in a browser. */
function MicrophoneRefused() {
  const allowed = useMicrophoneAllowed();
  const microphone = useSystemSettings()?.microphone;
  if (allowed !== "denied" && allowed !== "restricted" && allowed !== "reopen") return null;
  // Where macOS can't be made to ask again: System Settings, at Microphone in this macOS's words (systemSettings.ts).
  const otherwise = !microphone ? "System Settings opens."
    : microphone.opens ? `System Settings opens at ${microphone.pane}.`
    : `System Settings opens: go to ${microphone.pane}.`;
  return (
    <p className="flex basis-full flex-wrap items-center gap-x-3 gap-y-1 text-sm">
      <Icon name="alert" className="-mr-1 size-4 shrink-0 text-accent-ink" />
      Leadertape isn't allowed to record from your interface.
      {allowed === "denied" ? (
        <Button variant="quiet" onClick={host.askForMicrophone}
          {...help(`macOS asks again whether Leadertape may record. Where it can't, ${otherwise}`)}>
          Ask for permission again
        </Button>
      ) : allowed === "reopen" ? (
        <>
          <span>macOS will ask when Leadertape opens again.</span>
          <Button variant="quiet" onClick={host.openAgain}
            {...help("Leadertape quits and opens again. If something's running, it asks first, as quitting does.")}>
            Open Leadertape again
          </Button>
        </>
      ) : <span>This Mac's administrator decides that.</span>}
    </p>
  );
}

/** In the Mac app, whether macOS lets Leadertape record: as the app said when the page loaded, asked again as this
 * opens, and then as the app tells it (it checks each time it comes to the front, so a change in System Settings is
 * seen). Null in a browser. */
function useMicrophoneAllowed(): MicrophoneAllowed | null {
  const [allowed, setAllowed] = useState<MicrophoneAllowed | null>(host.microphoneAtLoad);
  useEffect(() => {
    if (!host.native) return;
    let live = true;
    host.microphone().then((a) => live && a && setAllowed(a));
    return () => { live = false; };
  }, []);
  useHostEvent("microphone", (d) => setAllowed(d.allowed));
  return allowed;
}

// --- recording ---------------------------------------------------------------------------------------

/** The big clock: "02:10", "1:02:10". */
function clock(seconds: number) {
  const t = duration(seconds);
  return t.length === 4 ? `0${t}` : t;
}

/** The release's sides, from the release info in the rip's box: a typed list's, or each link's, once it's been read. */
function useSides(text: string, check: Checked | null): Sides {
  const lines = text.split("\n").map((l) => l.trim()).filter(Boolean);
  const links = lines.length > 0 && lines.every((l) => /^https?:\/\/\S+$/i.test(l));
  const releases = useReleases(links ? lines : []);
  return useMemo(() => {
    if (!lines.length || isSearch(text)) return "none";
    if (links) {
      if (releases.includes(null)) return "reading";
      const each = releases.map((r) => (r === "unread" ? null : sidesOf(r!.listed)));
      return each.includes(null) ? "unsaid" : each.flatMap((s) => s!);
    }
    if (!check) return "reading";
    return check.readable ? sidesOf(check.listed) ?? "unsaid" : "none";
  }, [text, check, ...releases]); // eslint-disable-line react-hooks/exhaustive-deps
}

/** What's happening, the biggest words on the page, beside the clock, with the track and how long is left under them. The
 * same height whatever it says, so nothing moves; and turned over, ink and paper swapped, once a side's over. The line
 * never wraps: a long title is cut short, and how long is left is always whole. */
function Happening({ said, saving, seconds, children }: {
  said: Said; saving: { words: string; line: string } | null; seconds: number; children: ReactNode;
}) {
  const { words, line, track, sign } = saving ? { ...saving, track: "", sign: null } : said;
  return (
    <div data-turned={!saving && said.turned ? "" : undefined}
      className={cx("@container px-5 py-4", !saving && said.turned && "turned")}>
      {/* (In the smallest window the meters give way, so the words are whole.) */}
      <div className="grid grid-cols-[minmax(0,1fr)_15rem] items-center gap-x-8 @4xl:grid-cols-[minmax(0,1fr)_24rem]">
        <div className="min-w-0">
          <div className="flex items-center justify-between gap-4 text-readout">
            <p className="flex min-w-0 items-center gap-3.5" aria-live="polite">
              {sign === "live" ? <span aria-hidden className="size-[15px] shrink-0 rounded-full bg-accent" />
                : sign && <Icon name={sign === "flip" ? "flip" : "check"} className="size-[28px] shrink-0" />}
              <span className="truncate">{words}</span>
            </p>
            <p className={cx("tabular shrink-0", saving && "text-mute")}>{clock(seconds)}</p>
          </div>
          <p className="mt-2 flex h-[20px] text-sm whitespace-pre text-mute" aria-live="polite">
            {track && <strong className="truncate text-ink">{track}</strong>}
            <span className={track ? "shrink-0" : "truncate"}>{line}</span>
          </p>
        </div>
        {children}
      </div>
    </div>
  );
}

/** The side's tracks, each as wide as it is long, filling as it plays, with a tick once it's done. Between sides, the
 * next side's. */
function Strip({ strip }: { strip: NonNullable<Said["strip"]> }) {
  const { side, next } = strip;
  const { parts, playing } = played(strip);
  return (
    <div className="flex h-[36px] border-t border-ink text-sm text-mute">
      <p className="caps flex shrink-0 items-center px-5">{next ? `Next, side ${side.name}` : `Side ${side.name}`}</p>
      <ol aria-label={`Side ${side.name}'s tracks`} className="flex min-w-0 flex-1">
        {side.tracks.map((t, i) => {
          const done = parts[i] === 1 && i !== playing, now = i === playing;
          return (
            <li key={i} aria-current={now || undefined} style={{ flexGrow: side.seconds ? t.seconds! : 1 }}
              {...help(`${t.position} ${t.title}`, true)}
              className={cx("relative flex min-w-0 basis-[54px] items-center gap-2 overflow-hidden border-l border-ink px-3", now && "text-ink")}>
              {done && <Icon name="check" className="-mr-0.5 size-3.5 shrink-0" />}
              <span className="shrink-0 font-bold">{t.position}</span>
              <span className="min-w-0 flex-1 truncate">{t.title}</span>
              {t.seconds !== null && <span className="tabular shrink-0">{duration(t.seconds)}</span>}
              <span aria-hidden className={cx("absolute bottom-0 left-0 h-1", now ? "bg-accent" : "bg-ink")} style={{ width: `${parts[i] * 100}%` }} />
            </li>
          );
        })}
      </ol>
    </div>
  );
}

/** The rip's take as it records: what means starting again, what's happening and the time, the meters, the side's
 * tracks, the last six minutes of waveform, its release info (“ID tracks” starts with it at “Stop”) and the recorder's
 * notes; in the action bar, “Stop”, and away from it, “Start again”. `tracklist`: the rip's release info, sent before “Stop”. */
export function RecordingStage({ rip, tracklist }: { rip: Job; tracklist: ReturnType<typeof useRipTracklist> }) {
  const { status, meters, recent, setStatus, resetClips } = useTake();
  const activity = useActivity();
  const told = useTakeSeconds(activity);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [ending, setEnding] = useState<"stop" | "discard" | null>(null);    // what the take ended with, here
  const sides = useSides(tracklist.text, tracklist.check);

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
  const startAgain = () => act("discard", api.discardTake);
  const dismiss = (...ids: string[]) => act("dismiss", async () => {
    let s = status!;
    for (const id of ids) s = await api.dismissAdvice(id);
    return s;
  });

  // Between the take ending and the rip saying so: a moment. And one left from the last time, being saved as Leadertape
  // starts: there's nothing playing, so no meters or advice (nor a rate).
  if (!status || status.job !== rip.id || status.phase === "idle" || (status.phase === "saving" && !status.rate)) {
    return <div className="mt-16 flex justify-center gap-2 text-sm text-mute">
      {ending === "discard" ? "Moving the recording to the Trash" : "Saving the recording"}<Spinner /></div>;
  }
  const phase = status.phase;
  const recording = phase === "recording";
  const saving = phase === "stopping" || phase === "saving";
  const given = tracklist.text.trim() !== "" && sendable(tracklist.text, tracklist.check);
  const seconds = activity?.take?.job === rip.id && told !== null ? told : status.seconds;   // as the title bar says
  const channels = status.channels ?? 2;
  const bytes = status.seconds * (status.rate ?? 0) * Math.min(2, channels) * BYTES_PER_SAMPLE;
  const says = said({ ...status, seconds }, sides);
  const drops = sideNow(status.drops, typeof sides === "string" ? null : sides);

  return (
    <>
      <Section title="Recording" live={recording} className="mt-0!" bodyClassName="" aside={<>
        {saving ? "Saving" : status.disk_seconds !== null && <DiskLeft seconds={status.disk_seconds} />}
        <MonitorButton small status={status} setStatus={setStatus} microphone={status.microphone} />
      </>}>
        {error && <div className="p-4 pb-0"><Callout kind="failed" title={error} onDismiss={() => setError(null)} /></div>}
        {recording && <Alerts status={status} side={drops.side === 0 ? says.name : null} busy={busy === "discard"}
          onStartAgain={startAgain} onCarryOn={(ids) => dismiss(...ids)} />}
        <Happening said={says} seconds={seconds}
          saving={recording ? null : { words: status.status_line ?? "", line: phase === "saving" && bytes ? `${size(bytes)}, 24-bit` : "" }}>
          <Meters channels={channels} meters={recording ? meters : []} onResetClips={resetClips} />
        </Happening>
        {says.strip && <Strip strip={says.strip} />}
        <div className="border-t border-ink"><TakeWave recent={recent} ended={!recording} /></div>
      </Section>

      <div className="mt-5 grid grid-cols-[minmax(0,2fr)_minmax(0,1fr)] gap-5 [&>section]:mt-0">
        <Section title="Release info" aside={!tracklist.text.trim() && "no hurry: it can wait until after"}>
          <ReleaseInfoField text={tracklist.text} onText={tracklist.setText} check={tracklist.check} cover={rip.art_url}
            disabled={!tracklist.loaded} memo={rip.id} backLabel="Change" />
          {tracklist.error && <Warn small className="mt-2">The release info wasn't kept: {tracklist.error}</Warn>}
        </Section>
        <Section title="Notes">
          <Notes status={status} recording={recording} over={says.over} more={!says.turned && !says.last} onStop={stop} onDismiss={dismiss} />
        </Section>
      </div>

      {/* “Stop” is alone at the right, with what it'll do; what takes the recording away is at the other end. */}
      <ActionBar
        left={<Button variant="away" disabled={!recording} busy={busy === "discard"} {...help(AGAIN_TIP)} onClick={startAgain}>Start again</Button>}
        right={<>
          <p className="min-w-0 truncate text-sm text-mute">
            {!given ? "At “Stop”, the rip asks for its release info."
              : saving ? "“ID tracks” starts as soon as the recording is saved." : "When recording stops, the app will ID the tracks."}
          </p>
          <Button variant="primary" onClick={stop} busy={busy === "stop"} disabled={!recording}
            className={says.sign === "done" && recording ? "outline-2 outline-offset-2 outline-accent" : undefined}>
            {busy !== "stop" && <span aria-hidden className="size-2.5 bg-current" />} Stop
          </Button>
        </>} />
    </>
  );
}

/** Auto-stop's time, in words: "30 seconds", "1 minute", "5 minutes". */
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
      {...help("How long it can record before the disk is full (24-bit). It stops before then, keeping what's recorded.", true)}>
      {h >= 10 ? `${h} hours` : h ? `${h} h ${m} min` : `${m} min`} of disk space
    </span>
  );
}

