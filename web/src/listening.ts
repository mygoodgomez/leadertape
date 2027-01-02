// Listening to the interface for a live meter (New rip's, Settings › Recording's, and a rip's own Record box): the
// level check that does it, started and stopped with the page. Nothing is saved by a check, and it runs at the
// interface's own rate (the server sees to both).
//
// It listens while the page is shown and macOS permits it, to whatever input is selected (the Mac's own microphone too).
// It stops when the page is left, hidden or closed, and when Record is pressed (which carries straight on from it);
// the server stops a check no page is watching (Recorder.watched), so a tab that crashed can't leave the interface
// listening. A check that stops by itself (the interface unplugged, the recorder failing) starts again by itself;
// one that can't start, or stops again straight away, says why, and is tried again when the window comes back to the
// front or the list of interfaces changes, not in a loop.

import { useEffect, useRef, useState, type RefObject } from "react";
import { api, problem, type InputDevice, type RecordStatus } from "./api";
import { host, onHost, type MicrophoneAllowed } from "./host";
import type { InputChoice } from "./interfaces";

/** Only a refusal prevents listening. The first macOS question must still be able to come up. A browser has no host. */
export function microphoneRefusal(allowed: MicrophoneAllowed | null) {
  return allowed === "denied" || allowed === "restricted" || allowed === "reopen" ? allowed : null;
}

export type MicrophoneRefusal = NonNullable<ReturnType<typeof microphoneRefusal>>;

/** The app checks as its window comes to the front. Ask on opening the meter too, and just before recording:
 * permission may have changed in System Settings before the page hears of it. */
function useMicrophone() {
  const [refused, setRefused] = useState(() => microphoneRefusal(host.microphoneAtLoad));
  const revision = useRef(0);
  const check = async () => {
    const request = ++revision.current;
    const answer = await host.microphone();
    if (request !== revision.current) return false;   // a newer answer, or this box has gone
    if (answer === null) return false;                // no answer from the app can't clear a refusal
    const refusal = microphoneRefusal(answer);
    setRefused(refusal);
    return !refusal;
  };
  useEffect(() => {
    if (!host.native) return;
    const stop = onHost("microphone", ({ allowed }) => {
      revision.current++;
      setRefused(microphoneRefusal(allowed));
    });
    void check();
    return () => { revision.current++; stop(); };
  }, []);
  return { refused, check };
}

/** Keeping the default interface by name leaves the same check running on the same pair of inputs. */
export function checkKey(dev: Pick<InputDevice, "name" | "hostapi">, choice: InputChoice): string {
  return JSON.stringify([dev.name, dev.hostapi, choice.first]);
}

/** Whether a check running is on `dev` as this page would start one: its name, its own rate, its channels. */
export function checkIsOn(status: RecordStatus, dev: InputDevice): boolean {
  return status.device === dev.name && status.rate === dev.default_rate && status.channels === Math.min(2, dev.channels);
}

const STEADY_S = 5;

/** Whether the check that's over stopped by itself straight away: with less than STEADY_S of the interface heard, however
 * long it took to start (a process of its own, slow to on a busy Mac). It isn't started again by itself (see the top). */
export function stoppedAtOnce(status: Pick<RecordStatus, "error" | "seconds">): boolean {
  return status.error !== null && status.seconds < STEADY_S;
}

export interface Listening {
  microphone: ReturnType<typeof useMicrophone>;
  /** Whether the check running is this page's, on its interface: its meter and advice are to be shown. */
  ours: boolean;
  /** The interface another window is listening to, which this page leaves alone; null if none. */
  elsewhere: string | null;
  /** A check asked for and not started yet: Record waits for it. */
  pending: boolean;
  /** Why it isn't listening: it couldn't start, or stopped by itself straight away. */
  error: string | null;
}

/** The live check, for the page showing `status` (from /api/record/events), on `choice` (`dev`, the interface).
 * `recordPressed`: set when Record is pressed, which turns the check into the recording; the page leaves the check
 * alone from then on. */
export function useLiveCheck({ status, setStatus, devices, choice, dev, recordPressed }: {
  status: RecordStatus | null; setStatus: (s: RecordStatus) => void; devices: InputDevice[] | null;
  choice: InputChoice | null; dev: InputDevice | undefined; recordPressed: RefObject<boolean>;
}): Listening {
  const microphone = useMicrophone();
  const [shown, setShown] = useState(() => document.visibilityState === "visible");
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const startedFor = useRef<string | null>(null);    // the choice this page last started (or took over) a check for
  const mine = useRef(false);                        // whether this page stops the check when it goes
  const starting = useRef<Promise<void> | null>(null);
  const stopping = useRef(false);                    // asked to stop, and not yet heard to be stopping
  const latest = useRef(status);
  latest.current = status;
  // (Not the rate: a check listens at the interface's own.)
  const key = dev && choice ? checkKey(dev, choice) : null;
  const phase = status?.phase, mode = status?.mode;
  const ours = !!status && !!dev && mode === "check" && phase === "checking" && mine.current && status.device === dev.name;
  const elsewhere = status && dev && mode === "check" && phase === "checking" && status.device !== dev.name && !mine.current
    ? status.device : null;

  /** One that couldn't start, tried again. */
  const again = () => setError((e) => {
    if (e) startedFor.current = null;
    return null;
  });
  useEffect(again, [key, devices, microphone.refused]);

  useEffect(() => {
    const on = () => setShown(document.visibilityState === "visible");
    // The tab closed, or another page loaded in it: no render comes after, so it's stopped here.
    const gone = () => {
      if (mine.current && !recordPressed.current) api.stopCheck().catch(() => {});
      mine.current = false;
      startedFor.current = null;                       // (kept for Back, it listens again when it's shown)
    };
    document.addEventListener("visibilitychange", on);
    window.addEventListener("focus", again);           // the window back in front
    window.addEventListener("pagehide", gone);
    return () => {
      document.removeEventListener("visibilitychange", on);
      window.removeEventListener("focus", again);
      window.removeEventListener("pagehide", gone);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const stopIt = () => {
    mine.current = false;
    stopping.current = true;
    api.stopCheck().then(setStatus).catch(() => { stopping.current = false; });
  };

  useEffect(() => {
    if (phase !== "checking") stopping.current = false;
    if (!status || !phase || !key || !dev || !choice || recordPressed.current || starting.current || stopping.current) return;
    const checking = mode === "check" && phase !== "idle";
    if (!shown || microphone.refused) {
      if (checking && mine.current && phase !== "stopping") stopIt();
      startedFor.current = null;                       // shown again: it starts afresh
      return;
    }
    if (checking) {
      if (phase !== "checking") return;
      if (mine.current) {
        if (status.device !== dev.name || startedFor.current !== key) {
          if (document.hasFocus()) stopIt();           // another choice here: it starts again for that
          else mine.current = false;                   // (another window's now: let it be)
        }
      } else if (checkIsOn(status, dev)) {             // found running, on this interface: taken over
        mine.current = true;
        startedFor.current = key;
      } else if (document.hasFocus()) {
        stopIt();                                      // on another: the window in use has its own
      }
      return;
    }
    if (phase !== "idle" || error) return;             // (recording; or it couldn't start: until tried again)
    if (startedFor.current === key && mine.current) {
      // This page's check has stopped, and not because this page asked: another window that shared it was closed,
      // or it stopped by itself (saying why). It starts again, unless it stopped by itself straight away, which
      // would only happen again.
      mine.current = false;
      if (stoppedAtOnce(status)) {
        setError(status.error);
        return;
      }
    }
    startedFor.current = key;
    mine.current = true;
    setPending(true);
    starting.current = api.record({
      mode: "check", device: choice.device, hostapi: choice.hostapi, first: choice.first,
      job: null, tracklist_text: null,
    }).then(setStatus).catch((e) => {
      mine.current = false;
      setError(problem(e));
    }).finally(() => {
      starting.current = null;
      setPending(false);                               // (and the choice may have changed meanwhile)
    });
  }); // eslint-disable-line react-hooks/exhaustive-deps

  // Leaving the page: the check stops (once it's started, if it's starting).
  useEffect(() => () => {
    if (!mine.current || recordPressed.current) return;
    const stopNow = () => {
      if (!recordPressed.current) api.stopCheck().catch(() => {});
    };
    if (starting.current) starting.current.then(stopNow);
    else if (latest.current?.mode === "check" && latest.current.phase !== "idle") stopNow();
    // React may mount it again (in development): that waits for this stop, then listens afresh.
    mine.current = false;
    stopping.current = true;
    startedFor.current = null;
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  // A check due to start (by the effect above, once this is drawn) is pending already: otherwise Record could be
  // pressed for a moment as the page opens, or another interface is chosen, before it greys out until the check
  // listens.
  const due = !!status && phase === "idle" && !!key && shown && !microphone.refused && !error && !recordPressed.current;
  return { microphone, ours, elsewhere, pending: pending || due, error };
}
