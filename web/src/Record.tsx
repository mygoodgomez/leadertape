// Recording: from the audio interface, a whole record side after side, into the Recordings folder, with advice
// while it records. Set up and Record on New rip (or on a rip waiting for its take); the take then shows on its
// rip. The recording happens in the server (see src/leadertape/server/recorder.py), so it carries on if this page
// is closed.

import { useEffect, useRef, useState, type ReactNode } from "react";
import { refreshActivity, useActivity } from "./activity";
import { host, useHostEvent, type MicrophoneAllowed } from "./host";
import { useLiveCheck } from "./listening";
import { choiceKept, findDevice, keptIsHere, khz, savedChoice, useInterfaces, willRecordFrom, type InputChoice } from "./interfaces";
import { api, problem, type InputDevice, type Job } from "./api";
import { CheckLine, DiskLeft, InputPicker, LINK, Meters, MonitorButton } from "./RecordParts";
import { useSystemSettings } from "./systemSettings";
import type { RipChoices } from "./choices";
import { BYTES_PER_SAMPLE, useTake } from "./take";
import { Button, Callout, cx, help, Icon, Label, LoadingInterfaces, Section, Spinner, Warn } from "./ui";

/** The interfaces there are now (asked afresh, so an interface just plugged in shows; see interfaces.ts). */
export function useInputs() {
  return useInterfaces({ fresh: true });
}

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
