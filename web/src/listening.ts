// Listening to the interface for a live meter (New rip's; Settings' can use it too): when a page may listen
// without being asked, and the level check that does it, started and stopped with the page. Nothing is saved by
// a check, and it runs at the interface's own rate (the server sees to both).
//
// The rule: a page listens by itself only to the interface Settings keeps, and only when it's plugged in. When
// it isn't (or none was ever chosen) and the page falls back to the Mac's default input, it waits for "Listen".
// It stops when the page is left, hidden or closed, and the server stops a check no page is watching
// (Recorder.watched), so a tab that crashed can't leave the interface listening.

import { useEffect, useRef, useState, type RefObject } from "react";
import { api, problem, type InputDevice, type RecordStatus } from "./api";
import { keptIsHere, type InputChoice } from "./interfaces";

/** Whether a check running is on `dev` as this page would start one: its name, its own rate, its channels. */
export function checkIsOn(status: RecordStatus, dev: InputDevice): boolean {
  return status.device === dev.name && status.rate === dev.default_rate && status.channels === Math.min(2, dev.channels);
}

const same = (a: InputChoice, b: InputChoice) => a.device === b.device && a.hostapi === b.hostapi && a.first === b.first;

export interface Listening {
  /** Whether the page means to listen: by itself (the rule), or as asked with "Listen" / "Stop listening". */
  listen: boolean;
  /** Whether the check running is this page's, on its interface: its meter and advice are to be shown. */
  ours: boolean;
  /** The interface another window is listening to, which this page leaves alone; null if none. */
  elsewhere: string | null;
  /** A check asked for and not started yet: Record waits for it. */
  pending: boolean;
  error: string | null;
  dismiss: () => void;
  /** "Listen", and "Listen again" after a check that ended by itself. */
  start: () => void;
  /** "Stop listening". */
  stop: () => void;
}

/** The live check, for the page showing `status` (from /api/record/events). `kept`: the interface Settings keeps;
 * `choice` and `dev`: the one the page shows. `recordPressed`: set when Record is pressed, which turns the check
 * into the recording; the page leaves the check alone from then on. */
export function useLiveCheck({ status, setStatus, devices, kept, choice, dev, recordPressed }: {
  status: RecordStatus | null; setStatus: (s: RecordStatus) => void; devices: InputDevice[] | null;
  kept: InputChoice | null; choice: InputChoice | null; dev: InputDevice | undefined; recordPressed: RefObject<boolean>;
}): Listening {
  const [shown, setShown] = useState(() => document.visibilityState === "visible");
  const [asked, setAsked] = useState<boolean | null>(null);   // Listen or Stop listening; null: as the rule says
  const [error, setError] = useState<string | null>(null);
  const [pending, setPending] = useState(false);
  const [, rerun] = useState(0);
  const startedFor = useRef<string | null>(null);    // the choice this page last started (or took over) a check for
  const mine = useRef(false);                        // whether this page stops the check when it goes
  const starting = useRef<Promise<void> | null>(null);
  const stopping = useRef(false);                    // asked to stop, and not yet heard to be stopping
  const latest = useRef(status);
  latest.current = status;
  // (Not the rate: a check listens at the interface's own.)
  const key = dev && choice ? JSON.stringify([choice.device, choice.hostapi, choice.first]) : null;
  const byItself = !!devices && !!kept && !!choice && keptIsHere(devices, kept) && same(kept, choice);
  const listen = asked ?? byItself;
  const phase = status?.phase, mode = status?.mode;
  const ours = !!status && !!dev && mode === "check" && phase === "checking" && mine.current && status.device === dev.name;
  const elsewhere = status && dev && mode === "check" && phase === "checking" && status.device !== dev.name && !mine.current
    ? status.device : null;

  useEffect(() => setAsked(null), [key]);            // another interface chosen: as the rule says again

  useEffect(() => {
    const on = () => setShown(document.visibilityState === "visible");
    // The tab closed, or another page loaded in it: no render comes after, so it's stopped here.
    const gone = () => {
      if (mine.current && !recordPressed.current) api.stopCheck().catch(() => {});
      mine.current = false;
      startedFor.current = null;                       // (kept for Back, it listens again when it's shown)
    };
    document.addEventListener("visibilitychange", on);
    window.addEventListener("pagehide", gone);
    return () => {
      document.removeEventListener("visibilitychange", on);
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
    if (!shown || !listen) {
      if (checking && mine.current && phase !== "stopping") stopIt();
      startedFor.current = null;                       // shown again, or Listen: it starts afresh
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
    if (phase !== "idle" || startedFor.current === key) return;    // (one that ended by itself: until asked)
    startedFor.current = key;
    mine.current = true;
    setError(null);
    setPending(true);
    starting.current = api.record({
      mode: "check", device: choice.device, hostapi: choice.hostapi, first: choice.first, rate: null,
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

  return {
    listen, ours, elsewhere, pending, error,
    dismiss: () => setError(null),
    start: () => {
      recordPressed.current = false;
      startedFor.current = null;
      setError(null);
      setAsked(true);
      rerun((n) => n + 1);
    },
    stop: () => setAsked(false),
  };
}
