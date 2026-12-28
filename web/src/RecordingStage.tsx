// A rip's page while its take records: what's happening, big enough to read from the turntable, the meters, the side's
// tracks, the waveform, its release info and the recorder's advice. The recording happens in the server (see
// src/leadertape/server/recorder.py), so it carries on if this page is closed.

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useActivity, useTakeSeconds } from "./activity";
import { api, problem, type Job, type RecordMessage, type RecordStatus } from "./api";
import { duration, size } from "./format";
import { ActionBar } from "./frame";
import { KeyShown } from "./keys";
import { DiskLeft, Meters, MonitorButton } from "./RecordParts";
import { isSearch, useReleases } from "./ReleaseSearch";
import { sidesBefore } from "./joined";
import { played, playing, said, sidesOf, type Said, type Sides } from "./sides";
import { splitsSaid } from "./splits";
import { BYTES_PER_SAMPLE, useTake } from "./take";
import { TakeWave } from "./TakeWave";
import { ReleaseInfoField, sendable, useRipTracklist, type Checked } from "./Tracklist";
import { BRACKETED, Brackets, Button, Callout, cx, help, Icon, Label, Section, Sign, Spinner, Warn } from "./ui";

/** The rip's take as it records: what means starting again, what's happening and the time, the meters, the side's
 * tracks, the last six minutes of waveform, its release info (“ID tracks” starts with it at “Stop”) and the recorder's
 * notes; in the action bar, “Stop”, and away from it, “Start again”. `tracklist`: the rip's release info, sent before “Stop”.
 * `onRecordNext`: this side is to be recorded again, into the rip that keeps the ones before it. */
export function RecordingStage({ rip, tracklist, onRecordNext }: {
  rip: Job; tracklist: ReturnType<typeof useRipTracklist>; onRecordNext?: () => void;
}) {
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
  const again = (end: () => Promise<RecordStatus>, next: boolean) => act("discard", async () => {
    const s = await end();
    if (next) onRecordNext?.();
    return s;
  });
  const startAgain = () => again(api.discardTake, rip.next_side);
  const sideAgain = (at: number) => again(() => api.sideAgain(at), true);
  // (Not through `act`: one can follow another before it's answered, and nothing waits for it.)
  const split = async (send: () => Promise<RecordStatus>) => {
    try {
      setStatus(await send());
    } catch (e) {
      setError(problem(e));
    }
  };
  useSplitKey(status?.phase === "recording" && status.job === rip.id, () => split(api.setSplit));
  const setAt = status?.splits.join() ?? "";
  const splits = useMemo(() => (setAt ? setAt.split(",").map(Number) : []), [setAt]);      // (another only when one's set)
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
  const before = sidesBefore(rip);
  const says = said({ ...status, seconds }, sides, before);
  const now = playing(status.drops, typeof sides === "string" ? null : sides, before);
  const keeps = now.here > 0 || rip.next_side;            // (a side before this one, in this recording or the rip's others)

  return (
    <>
      <Section title="Recording" live={recording} className="mt-0!" bodyClassName="" aside={<>
        {saving ? "Saving" : status.disk_seconds !== null && <DiskLeft seconds={status.disk_seconds} />}
        <MonitorButton small status={status} setStatus={setStatus} microphone={status.microphone} />
      </>}>
        {error && <div className="p-4 pb-0"><Callout kind="failed" title={error} onDismiss={() => setError(null)} /></div>}
        {recording && <Alerts status={status} side={says.name} tip={now.here > 0 ? SIDE_AGAIN_TIP : keeps ? NEXT_AGAIN_TIP : AGAIN_TIP}
          busy={busy === "discard"} onStartAgain={now.here > 0 ? () => sideAgain(now.on[0].at) : startAgain}
          onCarryOn={(ids) => dismiss(...ids)} />}
        <Happening said={says} seconds={seconds}
          saving={recording ? null : { words: status.status_line ?? "", line: phase === "saving" && bytes ? `${size(bytes)}, 24-bit` : "" }}>
          <Meters channels={channels} meters={recording ? meters : []} onResetClips={resetClips} />
        </Happening>
        {says.strip && <Strip strip={says.strip} />}
        <div className="border-t border-ink"><TakeWave recent={recent} ended={!recording} splits={splits} /></div>
        <div className="flex items-center gap-2 border-t border-line px-5 py-2">
          <p aria-live="polite" className="min-w-0 flex-1 truncate text-sm text-mute">{splitsSaid(splits)}</p>
          {splits.length > 0 && (
            <Button variant="quiet" disabled={!recording} {...help("Take back the last split")} onClick={() => split(api.undoSplit)}>Undo split</Button>
          )}
          <Button disabled={!recording} aria-keyshortcuts="s" {...help(SPLIT_TIP)} onClick={() => split(api.setSplit)}>
            Set track split <KeyShown k="S" />
          </Button>
        </div>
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
        left={<Button variant="away" disabled={!recording} busy={busy === "discard"} {...help(rip.next_side ? NEXT_AGAIN_TIP : AGAIN_TIP)} onClick={startAgain}>Start again</Button>}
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
    if (check.readable && !check.lookup && !check.listed.length) return "unreleased";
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
      <div className="grid grid-cols-[minmax(0,1fr)_240px] items-center gap-x-8 @4xl:grid-cols-[minmax(0,1fr)_400px]">
        <div className="min-w-0">
          <div className="flex items-center justify-between gap-4 text-readout">
            <p className="flex min-w-0 items-center gap-3" aria-live="polite">
              {sign === "live" ? <span aria-hidden className="size-[15px] shrink-0 rounded-full bg-accent" />
                : sign && <Icon name={sign === "flip" ? "flip" : "check"} className="size-[28px] shrink-0" />}
              <span className="truncate">{words}</span>
            </p>
            <p className={cx("tabular shrink-0", saving && "text-mute")}>{bigClock(seconds)}</p>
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

/** The big clock: "02:10", "1:02:10". */
function bigClock(seconds: number) {
  const t = duration(seconds);
  return t.length === 4 ? `0${t}` : t;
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

const SPLIT_TIP = "Press as a track starts, or just after (S). ID tracks takes each split as a hint, and puts the start at the nearest quiet point or change in the music. Miss one and nothing's lost: the gaps are still found.";

/** S sets a split, while the take records (`on`): not in a field that's typed in, an open list or a modal, and once
 * however long it's held. */
function useSplitKey(on: boolean, set: () => void) {
  const latest = useRef(set);
  latest.current = set;
  useEffect(() => {
    if (!on) return;
    const onKey = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement).closest("input, textarea, select, [contenteditable], dialog, [role=listbox]")) return;
      if (e.key.toLowerCase() !== "s" || e.repeat || e.metaKey || e.ctrlKey || e.altKey) return;
      latest.current();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [on]);
}

const AGAIN_TIP = "The recording goes to the Trash (Put Back in Finder brings it back); the rip stays, to record again";
const NEXT_AGAIN_TIP = "This recording goes to the Trash (Put Back in Finder brings it back); the rip keeps the one it had, and this side is recorded again";
const SIDE_AGAIN_TIP = "The rip keeps what was recorded before this side, and this side is recorded again. The whole recording goes to the Trash (Put Back in Finder brings it back)";

/** What means starting the side again, at the top of the Recording box, big enough to read from the turntable: what's
 * wrong, what to do about it, the button that does it, and Carry on, which puts it away. More than one at a time is a
 * list in the same warning. `side`: the side to start again, "" when nothing says its letter; `tip`: what's kept and what
 * goes. */
function Alerts({ status, side, tip, busy, onStartAgain, onCarryOn }: {
  status: RecordStatus; side: string; tip: string; busy: boolean; onStartAgain: () => void; onCarryOn: (ids: string[]) => void;
}) {
  const restart = status.messages.filter((m) => m.level === "restart");
  if (!restart.length) return null;
  return (
    <div aria-live="polite" data-notice="look" className="flex border-b border-ink text-sm">
      <Sign kind="look" className="h-auto w-[40px]" />
      <div className="flex min-w-0 flex-1 flex-wrap items-center gap-x-4 gap-y-2 px-4 py-3">
        <ul className="min-w-0 flex-1 basis-72 space-y-2">
          {/* (The recorder's whole sentence is in the balloon: when it first happened, too.) */}
          {restart.map((m) => <li key={m.id} {...help(m.text, true)}><strong className="block">{m.title}</strong>{m.fix}</li>)}
        </ul>
        <div className="flex shrink-0 items-center gap-2">
          <Button variant="sure" busy={busy} onClick={onStartAgain} {...help(tip)}>
            {side ? `Start side ${side} again` : "Start the side again"}
          </Button>
          <Button variant="quiet" onClick={() => onCarryOn(restart.map((m) => m.id))}>Carry on</Button>
        </div>
      </div>
    </div>
  );
}

const AUTO_STOP = "#/settings/recording";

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
    <div aria-live="polite" className="space-y-3 text-sm">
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
          <a href={AUTO_STOP} className={cx(BRACKETED, "mt-2 -ml-1.5")}><Brackets>Auto-stop settings</Brackets></a>
        </div>
      )}
    </div>
  );
}

function Dismiss({ id, onDismiss }: { id: string; onDismiss: (id: string) => void }) {
  return (
    <button type="button" onClick={() => onDismiss(id)} aria-label="Dismiss" {...help("Dismiss")}
      className="grid size-5 shrink-0 place-items-center text-mute hover:text-ink"><Icon name="close" className="size-3" /></button>
  );
}

/** Auto-stop's time, in words: "30 seconds", "1 minute", "5 minutes". */
function inWords(seconds: number) {
  const [n, unit] = seconds % 60 ? [seconds, "second"] : [seconds / 60, "minute"];
  return `${n} ${unit}${n === 1 ? "" : "s"}`;
}
