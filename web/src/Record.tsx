// Setting up and pressing Record: on New rip, and on a rip waiting for its recording. The recording then shows on its rip
// (RecordingStage.tsx). It happens in the server (see src/leadertape/server/recorder.py), so it carries on if this page
// is closed.

import { useEffect, useRef, useState } from "react";
import { refreshActivity, useActivity } from "./activity";
import { host, useHostEvent, type MicrophoneAllowed } from "./host";
import { useLiveCheck } from "./listening";
import {
  choiceKept, findDevice, keptIsHere, savedChoice, useInterfaces, willRecordFrom, type InputChoice,
} from "./interfaces";
import { api, problem } from "./api";
import { DiskLeft, InputPicker, LINK, LiveLevel } from "./RecordParts";
import { useSystemSettings } from "./systemSettings";
import type { RipChoices } from "./choices";
import { BYTES_PER_SAMPLE, useTake } from "./take";
import { Button, Callout, cx, help, Icon, LoadingInterfaces, Section, Warn } from "./ui";

/** The input to record from: the one last recorded from (kept in Settings), or the Mac's default input if that
 * isn't plugged in now. */
function useInputChoice() {
  const { devices, why, reload } = useInterfaces({ fresh: true });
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

/** The box to record from: the interface, its inputs and rate (a change is kept in Settings at once), the live meter
 * (see listening.ts), and "Record", with what to do beside it. `job`: the rip this recording is for, its first or its next
 * side (`onCancel`: which it can do without); without
 * one, Record starts a new rip, which is given the release info typed on the page (`tracklistText`, unless it can't be
 * read: `tracklistProblem`) and what it will make (`makes`: what isn't as Settings says). Record waits while a rip's
 * files are made (the two never run at once), or another rip records. */
export function RecordBox({ title, job = null, tracklistText = null, tracklistProblem = null, makes = {}, onRecording, onCancel, className }: {
  title: string; job?: string | null; onCancel?: () => void; tracklistText?: string | null; tracklistProblem?: string | null; makes?: RipChoices;
  onRecording: (job: string) => void; className?: string;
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
        job, tracklist_text: tracklistText, ...makes,             // auto-stop: as Settings says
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
    <Section title={title} aside={diskLeft !== null && <DiskLeft seconds={diskLeft} />} className={className}>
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
          <Callout title="No audio interface found" actions={
            <Button variant="quiet" small className="-mr-1.5" onClick={reload} aria-label="Refresh the list" {...help("List the interfaces again")}>
              <Icon name="reset" className="size-3.5" />
            </Button>
          }>
            {why && <p className="mb-2 text-mute">{why}</p>}
            <p>Plug the interface in, then refresh the list</p>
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
            <LiveLevel aim status={listed ? status : null} setStatus={setStatus} meters={meters} resetClips={resetClips} live={live} dev={dev} />
          </>
        )}
      <div className="@container mt-4">
        <div className="flex flex-wrap items-center justify-end gap-x-4 gap-y-2 border-t border-line pt-4 @max-[510px]:min-h-[64px]">
          <MicrophoneRefused />
          <p className={cx("min-w-0 flex-[1_1_12rem]", waitFor ? "text-sm text-ink-2" : "text-lg")}>
            {elsewhere ? <>Another rip is recording: <a href={`#/rip/${elsewhere}`} className={LINK}>open it</a>.</>
              : waitFor ?? "Press “Record”, then drop the needle."}
          </p>
          {onCancel && <Button variant="quiet" disabled={busy} onClick={onCancel}>Cancel</Button>}
          <span {...help(waitFor ?? "The first seconds, with the needle up, are how Leadertape tells the needle up from the groove and the music.")}>
            <Button variant="record" onClick={record} busy={busy}
              disabled={!status || !!waitFor || live.pending || !(phase === "idle" || phase === "checking")}>
              {!busy && <span aria-hidden className="size-2 rounded-full bg-current" />} Record
            </Button>
          </span>
        </div>
      </div>
    </Section>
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
    <Warn className="basis-full"><span className="flex flex-wrap items-center gap-x-4 gap-y-1">
      Leadertape isn't allowed to record from your interface.
      {allowed === "denied" ? (
        <Button variant="quiet" className="-mx-1.5 -my-1" onClick={host.askForMicrophone}
          {...help(`macOS asks again whether Leadertape may record. Where it can't, ${otherwise}`)}>
          Ask for permission again
        </Button>
      ) : allowed === "reopen" ? (
        <>
          <span>macOS will ask when Leadertape opens again.</span>
          <Button variant="quiet" className="-mx-1.5 -my-1" onClick={host.openAgain}
            {...help("Leadertape quits and opens again. If something's running, it asks first, as quitting does.")}>
            Open Leadertape again
          </Button>
        </>
      ) : <span>This Mac's administrator decides that.</span>}
    </span></Warn>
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
