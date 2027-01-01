// What the places that listen to the audio interface share (New rip, a rip waiting for its recording, the recording
// itself, Settings › Recording): the interface's picker, the meters, what they say of the level, the monitor, and how
// long there's disk space for.

import { useState } from "react";
import { api, problem, type InputDevice, type RecordStatus } from "./api";
import { num } from "./format";
import { host } from "./host";
import { findDevice, khz, type InputChoice } from "./interfaces";
import type { Listening, MicrophoneRefusal } from "./listening";
import { Select } from "./Select";
import { useSystemSettings } from "./systemSettings";
import { FLOOR_DB, pos, TARGET, type Channel } from "./take";
import { Button, Callout, cx, help, Icon, Spinner, Tip, Warn } from "./ui";

/** macOS counts recording from an interface as using the microphone. Without permission the input is silent. */
export function MicrophoneRefused({ reason }: { reason: MicrophoneRefusal }) {
  const microphone = useSystemSettings()?.microphone;
  const otherwise = !microphone ? "System Settings opens."
    : microphone.opens ? `System Settings opens at ${microphone.pane}.`
    : `System Settings opens: go to ${microphone.pane}.`;
  return (
    <div role="alert">
      <Callout title="Leadertape isn't allowed to record from your interface." actions={
        reason === "denied" ? (
          <Button onClick={host.askForMicrophone}
            {...help(`macOS asks again whether Leadertape may record. Where it can't, ${otherwise}`)}>
            Ask for permission again
          </Button>
        ) : reason === "reopen" ? (
          <Button onClick={host.openAgain}
            {...help("Leadertape quits and opens again. If something's running, it asks first, as quitting does.")}>
            Open Leadertape again
          </Button>
        ) : null
      }>
        {reason === "denied" ? "When macOS asks for microphone access, choose “Allow”."
          : reason === "reopen" ? "macOS will ask when Leadertape opens again."
          : "This Mac's administrator decides that."}
      </Callout>
    </div>
  );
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

/** One channel: its level, the peak held, the target band, and a clip light (red, as on any meter). */
function Meter({ label, ch, onResetClip }: { label: string; ch: Channel | undefined; onResetClip: () => void }) {
  const level = ch ? pos(ch.level) : 0;
  const hold = ch && Number.isFinite(ch.hold) ? pos(ch.hold) : null;
  return (
    <div className="flex items-center gap-2">
      <span className="w-3 text-xs text-mute">{label}</span>
      <div className="relative h-3 flex-1 border border-ink bg-paper">
        <div aria-hidden className="absolute inset-y-0 border-x border-dashed border-accent bg-accent-soft"
          style={{ left: `${pos(TARGET[0]) * 100}%`, width: `${(pos(TARGET[1]) - pos(TARGET[0])) * 100}%` }} />
        <div className="absolute inset-y-px left-px transition-[width] duration-100 ease-linear"
          style={{ width: `calc(${level * 100}% - 2px)`, backgroundImage: "repeating-linear-gradient(to right, var(--ink) 0 3px, transparent 3px 5px)" }} />
        {hold !== null && hold > 0 && <div className="absolute inset-y-0 w-0.5 bg-accent" style={{ left: `calc(${hold * 100}% - 1px)` }} />}
      </div>
      <span className="tabular w-12 text-right text-xs">{ch && Number.isFinite(ch.hold) && ch.hold > FLOOR_DB ? num(ch.hold) : "−∞"}</span>
      <button type="button" onClick={onResetClip} {...help(ch?.clip ? "It reached the top: clipped. Click to reset." : "Clipping indicator: Lights up when the audio is too loud")}
        aria-label={`${label} clip light${ch?.clip ? ": clipped" : ""}`}
        className={cx("size-3.5 shrink-0 border", ch?.clip ? "border-clip bg-clip" : "border-line-strong bg-panel")} />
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
      <span className="w-12 text-scale text-mute">dBFS</span><span className="size-3.5" />
    </div>
  );
}

/** `aim`: "aim here" over the band the loudest parts should peak in, where the level's being set. */
export function Meters({ channels, meters, onResetClips, aim = false }: {
  channels: number; meters: Channel[]; onResetClips: () => void; aim?: boolean;
}) {
  const labels = channels === 1 ? ["M"] : ["L", "R"];
  return (
    <div className="space-y-0.5">
      {aim && (
        <div className="flex items-center gap-2 text-xs font-bold">
          <span className="w-3" />
          <span className="relative h-4 flex-1">
            <span className="absolute -translate-x-1/2 whitespace-nowrap" style={{ left: `${50 * (pos(TARGET[0]) + pos(TARGET[1]))}%` }}>aim here</span>
          </span>
          <span className="w-12" /><span className="size-3.5" />
        </div>
      )}
      {labels.map((l, i) => <Meter key={l} label={l} ch={meters[i]} onResetClip={onResetClips} />)}
      <Scale />
    </div>
  );
}

export const LINK = "underline decoration-dotted underline-offset-4 hover:text-ink";

/** What the live meter says under it: the advice for the loudest peak held, or why it isn't listening. It listens all the
 * time (see listening.ts). */
function CheckLine({ status, live, onMeasureAgain }: {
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
    <p className="flex items-baseline gap-2 pt-1.5 text-sm" aria-live="polite">
      {advice && <Icon name={right ? "check" : "alert"} className={cx("size-3.5 shrink-0 translate-y-0.5", !right && "text-accent-ink")} />}
      <span className="min-w-0 flex-1">
        {/* The advice explains itself, as a label does; the buttons after it are only buttons. */}
        <Tip tip={advice && !right ? "Leadertape can't change the interface's gain: turn its knob by about that much." : undefined}
          className="font-bold">{advice ?? "Play the loudest part of the record…"}</Tip>{" "}
        <button type="button" className={cx(button, "text-mute")} onClick={onMeasureAgain}>Measure again</button>
      </span>
    </p>
  );
}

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

/** "41 hours of disk space", "1 h 20 min of disk space", "25 min of disk space" (in orange, under half an hour). */
export function DiskLeft({ seconds }: { seconds: number }) {
  const low = seconds < 30 * 60;
  const h = Math.floor(seconds / 3600), m = Math.floor((seconds % 3600) / 60);
  return (
    <span className={cx("tabular text-xs", low ? "text-accent-ink" : "text-mute")}
      {...help("How long it can record before the disk is full (24-bit). It stops before then, keeping what's recorded.", true)}>
      {h >= 10 ? `${h} hours` : h ? `${h} h ${m} min` : `${m} min`} of disk space
    </span>
  );
}

/** The level, live (listening.ts), on New rip, on a rip waiting for its recording and in Settings › Recording: the meters,
 * what they say of it, and Monitor. `status` null: the interface isn't known yet, and what's under the meters has only its
 * room, which is always as tall as the longest advice: two lines, or three in a narrow box. The advice changes with the
 * level, and what's under this (Record) mustn't move. */
export function LiveLevel({ status, setStatus, meters, resetClips, live, dev, aim = false }: {
  status: RecordStatus | null; setStatus: (s: RecordStatus) => void; meters: Channel[]; resetClips: () => void;
  live: Listening; dev: InputDevice | undefined; aim?: boolean;
}) {
  const measureAgain = () => {
    resetClips();
    api.resetHold().then(() => api.recordStatus()).then(setStatus).catch(() => {});
  };
  return (
    <>
      <Meters aim={aim} channels={live.ours ? status?.channels ?? 2 : Math.min(2, dev?.channels ?? 2)} meters={live.ours ? meters : []}
        onResetClips={resetClips} />
      <div className="@container mt-3">
        <div className="flex min-h-12 items-start gap-3 @max-[510px]:min-h-17">
          {status && (
            <>
              <div className="min-w-0 flex-1"><CheckLine status={status} live={live} onMeasureAgain={measureAgain} /></div>
              <MonitorButton status={status} setStatus={setStatus} microphone={!!dev?.microphone || (live.ours && status.microphone)} />
            </>
          )}
        </div>
      </div>
    </>
  );
}
