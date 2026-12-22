// Review: the recording as a waveform with each track's start and end on it, the things to check, and the tracks
// (each release's info and each track's tags, start and end, edited under its row); in the inspector at the right,
// what applies to the whole rip: the cleanup, the EQ and the output; under the waveform, playing it. All editable
// before (and after) the files are made. Every change is saved straight away and can be undone with ⌘Z.

import { Fragment, useCallback, useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { api, problem, type CheckKind, type Job, type Peaks, type Plan, type PlanCheck, type PlanEdit, type PlanMark, type PlanRelease, type PlanTrack, type Split, type Variant } from "./api";
import { CleanupPanel, cleanupKey, cleansTrack, toggleCleaned } from "./Cleanup";
import { EqPanel } from "./Eq";
import { useHostEvent } from "./host";
import { ActionBar, Inspector } from "./frame";
import { khz } from "./interfaces";
import { OutputGroup } from "./Output";
import { ReleaseCover, type OnCover } from "./ReleaseCover";
import { player, usePlayer } from "./player";
import {
  BRACKETED, Brackets, Button, Callout, Cover, Icon, Label, Segmented, Spinner, Switch, Tag, TitleBar, Tip, duration, fileName, showAndFlash, cx, signed,
  help,
} from "./ui";
import {
  Waveform, changeAt, clock, edgeRange, pushed, trackNumber, type Edge, type EdgeAt, type EdgeRef, type HandMark, type View,
} from "./Waveform";

const SPAN = 20;   // seconds shown around a track change
const SAVING_AFTER_MS = 400;   // a save quicker than this isn't announced, so the title bar doesn't blink
// C while playing looks for the click just heard from this long before it was heard to this long after (a person
// presses some 0.2 to 0.3 s after hearing a click); C while stopped, this far either side of the playhead.
const HEARD = [0.6, 0.1] as const, AT_PLAYHEAD = 0.05;

/** Saving edits to the plan, with ⌘Z to undo them. The rip page holds it, so the header's release fields
 * share the undo history with the rest. */
export function usePlanEdits(jobId: string, onPlan: (p: Plan) => void) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const history = useRef<PlanEdit[]>([]);

  // The saves and undos still on their way. ⌘Z waits for them: an edit can be undone only once its save
  // has answered, so pressed any sooner it would do nothing, or undo the edit before.
  const busy = useRef<Promise<unknown>>(Promise.resolve());

  const send = useCallback(async (body: PlanEdit, undo?: PlanEdit) => {
    const slow = setTimeout(() => setSaving(true), SAVING_AFTER_MS);
    setError(null);
    try {
      onPlan(await api.edit(jobId, body));
      if (undo) history.current.push(undo);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      clearTimeout(slow);
      setSaving(false);
    }
  }, [jobId, onPlan]);

  const edit = useCallback((body: PlanEdit, undo?: PlanEdit) => {
    const sent = send(body, undo);
    busy.current = Promise.all([busy.current, sent]);
    return sent;
  }, [send]);

  /** Undo the last edit, once everything before this has been saved (so two ⌘Zs undo two edits, in order). */
  const undo = useCallback(() => {
    const done = busy.current.then(async () => {
      const last = history.current.pop();
      if (last) await send(last);   // with no inverse, so undoing doesn't add to the history
    });
    busy.current = done;
    return done;
  }, [send]);

  /** Change a release's tags, through its first track. */
  const saveTags = useCallback((i: number, tags: Record<string, string>, before: Record<string, string>) =>
    edit({ tags: { [i]: tags } }, { tags: { [i]: before } }), [edit]);

  /** Choose a release's cover: one kept with `api.keepCover` (its name), or null for the release's own. */
  const saveCover = useCallback((release: string, cover: string | null, before: string | null) =>
    edit({ covers: { [release]: cover } }, { covers: { [release]: before } }), [edit]);

  return { edit, undo, saveTags, saveCover, saving, error, setError, canUndo: history.current.length > 0 };
}
export type PlanEditor = ReturnType<typeof usePlanEdits>;

/** `editingRelease` is whose details are open under its heading in the tracks; the rip page holds it, so a thing to
 * check about a release can open them too (`onShowRelease`, by the release's index). `bar`: the rip page's buttons
 * in the action bar: Delete rip at its left, what's next at its right. */
/** The review's action bar: Delete rip, and what's next. */
export interface ReviewBar {
  deleting: boolean;
  onDelete: () => void;
  onBack?: () => void;                                          // a make that stopped: back to where it got to
  next?: { label: ReactNode; busy: boolean; run: () => void };  // make the files, carry on, or a new rip
}

export function Review({ job, plan, editor, editingRelease, onEditRelease, onShowRelease, bar }: {
  job: Job; plan: Plan; editor: PlanEditor;
  editingRelease: string | null; onEditRelease: (id: string | null) => void; onShowRelease: (n: number) => void;
  bar: ReviewBar;
}) {
  const { edit, undo, saving, error, setError } = editor;
  const [peaks, setPeaks] = useState<Peaks | null>(null);
  // The waveform's own trouble, kept apart from a change's: a change saved after it doesn't take it away.
  const [noPeaks, setNoPeaks] = useState<string | null>(null);
  const [view, setView] = useState<View | null>(null);
  const [selected, setSelected] = useState<EdgeRef | null>(null);   // the start or end the arrow keys nudge
  const [draft, setDraft] = useState<EdgeAt | null>(null);           // where it's been nudged to, not saved yet
  const [editing, setEditing] = useState<number | null>(null);
  const nudge = useRef<number | null>(null);
  const playerState = usePlayer();
  const [shortcuts, setShortcuts] = useState(false);
  const [variant, setVariant] = useState<Variant>("original");
  const [marks, setMarks] = useState<number[] | null>(null);
  const [marking, setMarking] = useState<HandMark[]>([]);              // clicks marked, being looked for
  const listenAfter = useRef<number | null>(null);                    // a mark to listen to once it's found
  const versionOf = (v: Variant) => cleanupKey(plan, v);

  const splits = useMemo(() => plan.tracks.flatMap((t) => (t.split_after ? [t.split_after] : [])), [plan]);
  // Where one track ends and the next starts, after track i; those Leadertape is unsure of are to check.
  const toCheck = useMemo(() => splits.filter((s) => s.flagged).map((s) => s.index), [splits]);

  useEffect(() => {
    setNoPeaks(null);
    api.peaks(job.id).then(setPeaks).catch((e) => setNoPeaks(problem(e)));
    return () => player.stop();
  }, [job.id]);

  // With nothing to clean there's nothing removed, and with no EQ or wow correction either, nothing but the
  // original to hear.
  useEffect(() => {
    if (variant === "removed" && !plan.settings.clean) setVariant("original");
    if (variant === "cleaned" && !plan.settings.clean && !plan.settings.eq && !plan.settings.wow.on) setVariant("original");
  }, [plan.settings.clean, plan.settings.eq, plan.settings.wow.on, variant]);

  // The EQ is played in the page (not baked into the audio from the server), on Cleaned only: Original is
  // the recording without the cleanup or the EQ.
  const eq = plan.settings.eq;
  useEffect(() => {
    player.setEq(variant === "cleaned" ? eq : null);
  }, [JSON.stringify(eq), variant]); // eslint-disable-line react-hooks/exhaustive-deps

  // The clicks declick would repair in view (when zoomed in to two minutes or less).
  useEffect(() => {
    if (!view || !plan.settings.clean?.declick || view.t1 - view.t0 > 120) {
      setMarks(null);
      return;
    }
    const t = setTimeout(() => {
      api.clicks(job.id, view.t0, view.t1).then((r) => setMarks(r.times)).catch(() => setMarks(null));
    }, 300);
    return () => clearTimeout(t);
  }, [job.id, view?.t0, view?.t1, JSON.stringify(plan.settings.clean)]); // eslint-disable-line react-hooks/exhaustive-deps

  // Changing what to hear, or the settings, carries on from the same moment, also while the stretch
  // is still loading (else the one asked for before would start once ready, under the wrong button). Marking a
  // click doesn't change the original, so marking a run of them while it plays doesn't stop it.
  const keyNow = `${variant}|${versionOf(variant)}`;
  const lastKey = useRef(keyNow);
  useEffect(() => {
    const key = keyNow;
    if (key === lastKey.current) return;
    lastKey.current = key;
    if (player.state.playing || player.state.loading) {
      const { start, end } = player.state;
      player.play(api.audioUrl(job.id, start, end, variant, versionOf(variant)), start, end, player.lastPosition);
    }
  }, [keyNow]); // eslint-disable-line react-hooks/exhaustive-deps

  // Start on the end before the first track change to check, if any (it's what gets set, not the split,
  // which in a long gap such as a side change can be far from it); otherwise on the first track's start,
  // where the record starts playing. Either way selected, and in the middle of the view.
  useEffect(() => {
    if (view || !plan.tracks.length) return;
    const flagged = toCheck[0];
    const at: EdgeRef = flagged !== undefined ? { track: flagged, edge: "end" } : { track: 0, edge: "start" };
    const tr = plan.tracks[at.track];
    setSelected(at);
    setView(around(at.edge === "end" ? tr.ends_at : tr.starts_at, SPAN, plan.duration));
  }, [toCheck, plan, view]);

  /** Set where track i starts or ends (recording time), or null for the automatic point. Undoable. */
  const setTrim = (i: number, edge: Edge, t: number | null): Promise<boolean> => {
    const was = (tr: PlanTrack, e: Edge) => e === "start" ? (tr.start_set ? tr.starts_at : null) : (tr.end_set ? tr.ends_at : null);
    const trims: NonNullable<PlanEdit["trims"]> = { [i]: { [edge]: t === null ? null : round3(t) } };
    const before: NonNullable<PlanEdit["trims"]> = { [i]: { [edge]: was(plan.tracks[i], edge) } };
    // Past the split beside it: the split moves there too, and the other track's edge if it's in the way.
    // The split goes first (the server moves splits before trims), so the new edges fit between it.
    const p = t === null ? null : pushed(plan.tracks, i, edge, t);
    if (!p || t === null) return edit({ trims }, { trims: before });
    // Splits sit on 10 ms frames (counted from the start point), so all three go on the same one.
    const at = round3(plan.start + Math.round((t - plan.start) * 100) / 100);
    trims[i] = { [edge]: at };
    if (p.moves) {
      trims[p.neighbour] = { [p.edge]: at };
      before[p.neighbour] = { [p.edge]: was(plan.tracks[p.neighbour], p.edge) };
    }
    const splitWas = splits.find((s) => s.index === p.split)!.time;
    return edit({ splits: { [p.split]: at }, trims }, { splits: { [p.split]: round3(splitWas) }, trims: before });
  };
  /** Start or end the track the playhead is in, at the playhead. */
  const trimAtPlayhead = (edge: Edge, i?: number) => {
    if (!player.state.end) {
      setError("Play the track first, then set its start or end where the playhead is.");
      return;
    }
    const at = player.lastPosition;
    const tr = i !== undefined ? plan.tracks[i] : plan.tracks.find((t) => at >= t.min_start && at <= t.max_end);
    if (tr) setTrim(tr.index, edge, at);
  };
  /** Track i's start and end back where Leadertape put them: one change to undo. */
  const revertTrims = (i: number) => {
    const tr = plan.tracks[i];
    edit({ trims: { [i]: { start: null, end: null } } },
      { trims: { [i]: { start: tr.start_set ? tr.starts_at : null, end: tr.end_set ? tr.ends_at : null } } });
  };

  const waveformBox = useRef<HTMLElement>(null);
  const showWaveform = () => waveformBox.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });

  /** Select the end before track change i, and bring the change into view. */
  const selectChange = (i: number, span = view ? view.t1 - view.t0 : SPAN) => {
    setSelected({ track: i, edge: "end" });
    setView(around(changeAt(plan.tracks, i), span, plan.duration));
  };
  /** Select a track's start or end, and bring it into view if it isn't. */
  const selectEdge = (track: number, edge: Edge) => {
    setSelected({ track, edge });
    const t = edge === "start" ? plan.tracks[track].starts_at : plan.tracks[track].ends_at;
    if (view && (t < view.t0 || t > view.t1)) setView(around(t, view.t1 - view.t0, plan.duration));
  };

  /** Move the selected start or end by delta seconds, saved once the keys rest for a moment (so a run of
   * nudges is one change to undo). */
  const nudgeEdge = (delta: number) => {
    if (!selected) return;
    const tr = plan.tracks[selected.track];
    const from = draft && draft.track === selected.track && draft.edge === selected.edge ? draft.t
      : selected.edge === "start" ? tr.starts_at : tr.ends_at;
    const [lo, hi] = edgeRange(plan.tracks, selected.track, selected.edge);
    const next = { ...selected, t: Math.min(Math.max(from + delta, lo), hi) };
    setDraft(next);
    if (view && (next.t < view.t0 || next.t > view.t1)) setView(around(next.t, view.t1 - view.t0, plan.duration));
    if (nudge.current) clearTimeout(nudge.current);
    nudge.current = window.setTimeout(() => {
      nudge.current = null;
      setTrim(next.track, next.edge, next.t).finally(() => setDraft(null));
    }, 500);
  };

  const playRange = (a: number, b: number, from = a, as: Variant = variant) => {
    a = Math.max(0, a);
    b = Math.min(plan.duration, b);
    player.play(api.audioUrl(job.id, a, b, as, versionOf(as)), a, b, from);
  };
  const playFrom = (t: number) => playRange(t, t + 30);
  const playOrPause = () => {
    if (playerState.playing) return player.pause();
    const last = player.lastPosition;
    playFrom(view && last > view.t0 && last < view.t1 ? last : view?.t0 ?? 0);
  };
  const zoom = (factor: number) => view && setView(around((view.t0 + view.t1) / 2,
    Math.min(plan.duration, Math.max(2, (view.t1 - view.t0) * factor)), plan.duration));

  // Where the things to check take you, outlined for a moment when you get there.
  const flashWaveform = () => showAndFlash(waveformBox.current, "nearest");
  const showSplit = (sp: Split) => {
    selectChange(sp.index, SPAN);
    flashWaveform();
  };
  const showEnding = (t: PlanTrack) => {
    // The last 15 s of the track and the start of the next, with its end selected to nudge.
    setSelected({ track: t.index, edge: "end" });
    setView({ t0: Math.max(0, t.ends_at - 15), t1: Math.min(plan.duration, t.ends_at + 5) });
    flashWaveform();
  };
  const showMoment = (t: number) => {
    // Four seconds either side: Play plays from the start of the view, just before it.
    setSelected(null);
    setView(around(t, 8, plan.duration));
    flashWaveform();
  };
  const openTrack = (i: number) => {
    setEditing(i);
    setTimeout(() => showAndFlash(document.getElementById(`track-${i}`)), 0);   // once it's open
  };
  const showCleanup = () => showAndFlash(document.getElementById("cleanup"));

  // --- clicks marked by hand ---

  /** Mark a click at t (s, recording), looked for in search: undoable; looked for straight away, its flag dashed
   * and its stretch shaded until it's found. `listen`: then play it (a right-click, with playback stopped). */
  const markClick = (t: number, search: [number, number], listen = false) => {
    const at = round3(t);
    if (!plan.tracks.some((tr) => at >= tr.starts_at && at < tr.ends_at)) return;     // clicks are cleaned in tracks
    const pending: HandMark = { at, search, found: null, track: null, pending: true };
    setMarking((m) => [...m, pending]);
    if (listen) listenAfter.current = at;
    edit({ mark: { at, search: [round3(search[0]), round3(search[1])] } }, { unmark: [at] })
      .finally(() => setMarking((m) => m.filter((x) => x !== pending)));
  };
  /** C: the click just heard, while playing; at the playhead, while stopped. */
  const markHeard = () => {
    if (playerState.playing) {
      const heard = (player.position() ?? player.lastPosition) - player.outputLatency();
      markClick(heard, [heard - HEARD[0], heard + HEARD[1]]);
    } else if (player.state.end) {
      const at = player.lastPosition;
      markClick(at, [at - AT_PLAYHEAD, at + AT_PLAYHEAD]);
    }
  };
  const unmarkClick = (m: PlanMark) =>
    edit({ unmark: [m.at] }, { mark: { at: m.at, search: m.search } });
  /** Hear a marked click: 4 s around it in view, and from 1.5 s before it to 1 s after, cleaned (where it can be).
   * `stay`: the view as it is (a right-click's mark, made where the person is looking). */
  const listenTo = (m: PlanMark, stay = false) => {
    const t = m.found ?? m.at;
    if (!stay) setView(around(t, 4, plan.duration));
    const as: Variant = variant === "original" && (cleaning || eq) ? "cleaned" : variant;
    if (as !== variant) {
      lastKey.current = `${as}|${versionOf(as)}`;    // (so switching doesn't play it twice)
      setVariant(as);
    }
    playRange(t - 1.5, t + 1, t - 1.5, as);
  };
  useEffect(() => {
    const at = listenAfter.current;
    if (at === null) return;
    const m = plan.marks.find((x) => Math.abs(x.at - at) < 5e-4);
    if (!m) return;
    listenAfter.current = null;
    if (m.found !== null) listenTo(m, true);
  }, [plan.marks]); // eslint-disable-line react-hooks/exhaustive-deps
  const handMarks: HandMark[] = [...plan.marks, ...marking];

  /** ⌘Z, or Edit › Undo in the Mac app. */
  const undoHere = () => {
    if (nudge.current) {
      // A nudge not yet sent to be saved: undoing it is not sending it.
      clearTimeout(nudge.current);
      nudge.current = null;
      setDraft(null);
    } else {
      undo();
    }
  };
  // Edit › Undo, from the Mac app's menu: a text field's is the field's own (main.tsx); in a modal, nothing here.
  useHostEvent("undo", () => {
    if (!(document.activeElement as HTMLElement | null)?.closest("input, textarea, select, [contenteditable], dialog")) undoHere();
  });
  // Help › Keyboard Shortcuts, from the Mac app's menu: the shortcuts, as `?` shows them.
  useHostEvent("shortcuts", () => setShortcuts(true));

  // Keyboard: space plays, J/K go to the previous or next start or end (track 1's start, its end, track 2's
  // start…), arrows nudge the selected one, ⌘Z undoes.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      // Typing, choosing from an open list, or in a modal (a report over the page): its keys are its own. On a
      // closed list, Space opens it.
      if (el.closest("input, textarea, select, [contenteditable], dialog, [role=listbox]")) return;
      if (e.key === " " && el.closest("[role=combobox]")) return;
      if (e.key === "?") {
        setShortcuts((h) => !h);
      } else if (e.key === "Escape") {
        setShortcuts(false);
      } else if ((e.metaKey || e.ctrlKey) && e.key === "z") {
        e.preventDefault();          // (so in the Mac app, Edit › Undo doesn't do it again)
        undoHere();
      } else if (e.key === " ") {
        e.preventDefault();
        playOrPause();
      } else if ((e.key === "j" || e.key === "k") && !e.metaKey && !e.ctrlKey) {
        if (!plan.tracks.length) return;
        // Starts and ends in order, two a track; with none selected, K goes to the first and J stays there.
        const at = selected ? selected.track * 2 + (selected.edge === "end" ? 1 : 0) : -1;
        const to = Math.min(plan.tracks.length * 2 - 1, Math.max(0, at + (e.key === "k" ? 1 : -1)));
        const track = Math.floor(to / 2), edge = to % 2 ? "end" : "start";
        const t = plan.tracks[track];
        setSelected({ track, edge });
        setView(around(edge === "end" ? t.ends_at : t.starts_at, view ? view.t1 - view.t0 : SPAN, plan.duration));
      } else if ((e.key === "i" || e.key === "o") && !e.metaKey && !e.ctrlKey) {
        trimAtPlayhead(e.key === "i" ? "start" : "end");
      } else if (e.key === "c" && !e.metaKey && !e.ctrlKey && !e.altKey) {
        markHeard();
      } else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && selected !== null) {
        e.preventDefault();
        nudgeEdge((e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 0.1 : 0.01));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  /** A check about a release: the release it names (by its album; else the first), its details open on its
   * heading in the tracks, outlined for a moment. */
  const showRelease = (c: PlanCheck) =>
    onShowRelease(Math.max(0, plan.releases.findIndex((r) => r.album && c.text.includes(r.album))));

  // The track change the selected start or end is beside, when it's one to check. Shown, it takes the place
  // of the things to check when it's the only one.
  const near = selected && splits.find((sp) => sp.flagged && sp.index === (selected.edge === "end" ? selected.track : selected.track - 1));
  const nearCheck = near && plan.checks.find((c) => c.kind === "split" && c.track === near.index);
  const dismissNear = () => nearCheck && edit({ dismiss: [nearCheck.id] });
  const onlyNear = nearCheck && plan.checks.length === 1;
  // The track the review is on: the one open in the table, else the one whose start or end is selected.
  const current = editing ?? selected?.track ?? null;
  const cleaning = !!plan.settings.clean;
  const noCleanup = cleaning ? undefined : "Turn on a cleanup step to hear what it takes out";
  const nothingToHear = cleaning || eq || plan.settings.wow.on ? undefined : "Turn on a cleanup step or the EQ to hear the difference";
  // In view: declick's, and the clicks marked by hand that are found (once, if declick has one there too).
  const byHand = !view || !plan.settings.clean?.declick ? [] : plan.marks.flatMap((m) =>
    m.found !== null && m.track !== null && m.found >= view.t0 && m.found <= view.t1
      && !(marks ?? []).some((t) => Math.abs(t - m.found!) < 0.002) ? [m.found] : []);
  const inView = marks === null && !byHand.length ? null : (marks?.length ?? 0) + byHand.length;
  const r = plan.releases.length, n = plan.tracks.length;
  const counts = `${r} release${r === 1 ? "" : "s"} · ${n} track${n === 1 ? "" : "s"}`;
  // The recording: its file, when the rip was started, and what's on it.
  const about = [job.recording && fileName(job.recording), `started ${started(job.created)}`, counts].filter(Boolean).join(" · ");
  return (
    <div>
      <section ref={waveformBox} className="@container scroll-mt-4 scroll-mb-4 border border-ink bg-panel">
        <TitleBar title={<span {...help(about)}>Recording</span>} squeeze aside={
          <>
            {inView !== null && cleaning && (
              <span className="tabular shrink-0" {...help("Clicks the cleanup would repair in view, marked in orange", true)}>
                <span className={cx(inView > 0 && "text-accent-ink")}>
                  {inView} click{inView === 1 ? "" : "s"}<span className="hidden @2xl:inline"> in view</span>
                </span>
                <span className="text-faint"> //</span>
              </span>
            )}
            <span className="min-w-0 truncate" {...help(about)}>
              {saving ? <>Saving<Spinner /></> : editor.canUndo ? "Saved · Undo with ⌘Z"
                : <span className="tabular">{duration(plan.duration)} <span className="text-faint">//</span> {khz(plan.sample_rate)}</span>}
            </span>
            <button type="button" onClick={() => setShortcuts((h) => !h)} aria-expanded={shortcuts} aria-label="Keyboard shortcuts"
              {...help("Keyboard shortcuts (?)")}
              className={cx("flex size-5 shrink-0 items-center justify-center border border-ink",
                shortcuts ? "bg-ink text-paper" : "text-ink hover:bg-ink hover:text-paper")}>?</button>
          </>
        } />
        <div className="relative">
          {shortcuts && <Shortcuts onClose={() => setShortcuts(false)} />}
          {peaks && view ? (
            <Waveform peaks={peaks} duration={plan.duration} tracks={plan.tracks} view={view} selected={selected}
              draft={draft} toCheck={toCheck} onView={setView} onSelect={setSelected} current={current}
              onSeek={playFrom} marks={marks ?? undefined} handMarks={handMarks}
              onMark={(t, half) => markClick(t, [t - half, t + half], !playerState.playing)}
              onListenMark={listenTo} onRemoveMark={unmarkClick}
              onTrim={(i, edge, t) => setTrim(i, edge, t)}
              busy={playerState.loading ? loadingText(variant) : null} />
          ) : (
            // Made again if the cache was emptied, which for a long recording takes a while.
            <div className="flex h-[267px] items-center justify-center gap-2 text-sm text-mute">
              {noPeaks ?? <><Spinner /> Drawing the waveform</>}
            </div>
          )}
        </div>
        {/* Playing it, under the waveform: play, where the playhead is and what to hear; the zoom at the right. */}
        <div className="flex flex-wrap items-center gap-2 border-t border-ink px-3 py-2.5">
          <button type="button" aria-label={playerState.playing ? "Pause" : "Play"} {...help(`${playerState.playing ? "Pause" : "Play"} (Space)`)}
            onClick={playOrPause}
            className={cx("grid size-8 shrink-0 place-items-center border border-ink transition-colors",
              playerState.playing ? "bg-ink text-paper" : "bg-panel hover:bg-ink hover:text-paper")}>
            <Icon name={playerState.playing ? "pause" : "play"} className="size-3.5" />
          </button>
          <Timecode tracks={plan.tracks} />
          <Segmented label="What to hear" value={variant} onChange={setVariant}
            options={[{ value: "original", label: "Original", hint: variantHint("original", cleaning) },
              { value: "cleaned", label: "Cleaned", hint: variantHint("cleaned", cleaning, plan.settings.wow.on), disabled: nothingToHear },
              { value: "removed", label: "Removed", hint: variantHint("removed", cleaning), disabled: noCleanup }]} />
          {view && (
            <div className="ml-auto flex h-8 items-stretch border border-ink text-sm">
              <Tag>Zoom</Tag>
              <button type="button" aria-label="Zoom out" {...help("Zoom out (⌘ scroll)")} className="w-8 hover:bg-ink hover:text-paper"
                onClick={() => zoom(2)}>−</button>
              <span className="tabular grid min-w-12 place-items-center border-x border-ink px-2 text-mute" {...help("Seconds in view", true)}>
                {Math.round(view.t1 - view.t0)}s
              </span>
              <button type="button" aria-label="Zoom in" {...help("Zoom in (⌘ scroll)")} className="w-8 hover:bg-ink hover:text-paper"
                onClick={() => zoom(0.5)}>+</button>
            </div>
          )}
        </div>
      </section>
      {error && <p role="alert" className="mt-2 text-sm text-accent-ink">{error}</p>}

      {near && <ChangeToCheck split={near} tracks={plan.tracks} onDismiss={dismissNear} />}
      {!onlyNear && (
        <ToCheck plan={plan} splits={splits} onShow={showSplit} onShowEnd={showEnding} onShowAt={showMoment} onTrack={openTrack}
          onCleanup={showCleanup} onRelease={showRelease} onDismiss={(ids) => edit({ dismiss: ids })} />
      )}

      {/* As tall as what's in it, closed by its own bottom edge. */}
      <section className="@container mt-4 border border-ink bg-panel">
        <TitleBar title="Tracks" squeeze aside={
          <span className="tabular min-w-0 truncate">{counts}</span>
        } />
        <TrackList plan={plan} editing={editing} current={current} onEdit={setEditing} onSave={editor.saveTags}
          editingRelease={editingRelease} onEditRelease={onEditRelease} jobId={job.id} onCover={editor.saveCover}
          onPlay={(a, b) => {
            // Zoom to what's playing (and a little either side, to see the cut) so the playhead can be followed.
            setView({ t0: Math.max(0, a - 2), t1: Math.min(plan.duration, b + 2) });
            showWaveform();
            playRange(a, b);
          }}
          onClean={(i) => {
            const body = toggleCleaned(plan, i);
            if (body) edit(body);
            else setError("At least one track has to be cleaned. To clean none, turn the cleanup steps off.");
          }}
          selected={selected} onSelectEdge={selectEdge} onRevert={revertTrims}
          onAuto={(i, edge) => setTrim(i, edge, null)}
          loading={playerState.loading ? loadingText(variant) : null}
          onTrim={(i, edge, t) => (t === "playhead" ? trimAtPlayhead(edge, i) : setTrim(i, edge, t))} />
        <Notes plan={plan} className="m-3 mt-6" />
      </section>

      <Inspector>
        <div className="space-y-7 px-3.5 pt-6 pb-6">
          <CleanupPanel plan={plan} onEdit={(body) => edit(body)} marking={marking.length > 0}
            onShowMark={(m) => setView(around(m.found ?? m.at, view ? Math.min(view.t1 - view.t0, 20) : 4, plan.duration))}
            onListenMark={listenTo} onRemoveMark={unmarkClick} />
          <EqPanel jobId={job.id} eq={eq} live={variant === "cleaned"} onChange={(next) => edit({ eq: next }, { eq })}
            onListen={() => setVariant("cleaned")} />
          <OutputGroup plan={plan} onChange={(next) => edit({ output: next }, { output: plan.settings.output })} />
        </div>
      </Inspector>

      <ActionBar>
        <Button variant="danger" className="mr-auto" busy={bar.deleting} onClick={bar.onDelete}
          {...help("The rip and its recording go to the Trash; any files made stay where they are.")}>
          Delete rip
        </Button>
        {bar.onBack && (
          <Button variant="ghost" onClick={bar.onBack}>
            <Icon name="back" className="size-3.5" /> Back to where it got to
          </Button>
        )}
        {bar.next && <Button variant="primary" onClick={bar.next.run} busy={bar.next.busy}>{bar.next.label}</Button>}
      </ActionBar>
    </div>
  );
}

/** When the rip was started, in full: "Dec 4, 2026, 11:08 AM". */
export function started(iso: string) {
  const d = new Date(iso);
  return `${d.toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" })}, ${d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
}

/** Where the playhead is: in the whole recording, and in the track there, from its in point (as in its
 * file). Before a track's in point it counts down to it; past its out point it runs on, greyed. */
function Timecode({ tracks }: { tracks: PlanTrack[] }) {
  const [at, setAt] = useState<number | null>(null);
  useEffect(() => {
    let raf = 0, last = "";
    const tick = () => {
      const t = player.state.end ? player.lastPosition : null;      // null until something has played
      const key = t === null ? "" : t.toFixed(2);
      if (key !== last) {
        last = key;
        setAt(t);
      }
      raf = requestAnimationFrame(tick);
    };
    tick();
    return () => cancelAnimationFrame(raf);
  }, []);
  const t = at ?? 0;
  const track = tracks.find((x) => t >= x.starts_at && t < x.ends_at)
    ?? tracks.find((x) => t < x.starts_at) ?? tracks[tracks.length - 1];
  const inTrack = track ? t - track.starts_at : 0;
  const outside = !track || t < track.starts_at || t >= track.ends_at;
  return (
    <div className={cx("tabular flex h-8 items-stretch border border-ink text-sm", at === null && "text-faint")}>
      <Tag>Pos</Tag>
      <span {...help("Where the playhead is in the whole recording", true)} className="grid w-[5.5rem] place-items-center">{clock(t, 2)}</span>
      {track && at !== null && (
        <span {...help(`Where the playhead is in track ${trackNumber(track)}, “${track.title}”, from its start, as in its file`
          + (outside ? ". It's outside the track now: before its start or after its end." : ""), true)}
          className={cx("flex items-stretch border-l border-ink", outside && "text-faint")}>
          <Tag>{trackNumber(track)}</Tag>
          <span className="grid w-[5.5rem] place-items-center">{inTrack < 0 ? "−" : ""}{clock(Math.abs(inTrack), 2)}</span>
        </span>
      )}
    </div>
  );
}

/** What's being waited for before a stretch plays: the cleaned and removed versions are made on the spot. */
function loadingText(variant: Variant) {
  return variant === "original" ? "Loading the audio…" : variant === "cleaned" ? "Cleaning this stretch…" : "Working out what's been removed…";
}

function variantHint(variant: Variant, cleaning: boolean, wow = false) {
  if (variant === "removed") return "Only what the cleanup takes out: you should hear clicks and hiss, not drums.";
  if (variant === "cleaned") return wow ? "As the files will sound, with the cleanup, the EQ and the off-centre wow corrected."
    : "As the files will sound, with the cleanup and the EQ.";
  return cleaning ? "The recording as it is, without the cleanup or the EQ, at the files' level."
    : "The recording, without the EQ, at the files' level.";
}

function round3(t: number) {
  return Math.round(t * 1000) / 1000;
}

function around(t: number, span: number, duration: number): View {
  span = Math.min(span, duration);
  const t0 = Math.min(Math.max(0, t - span / 2), duration - span);
  return { t0, t1: t0 + span };
}

// --- things to check --------------------------------------------------------------------------------

/** How each kind of check is shown: its heading (one, several) and what it means. */
// Each kind's name in the left column (short: the tip says what it means), with a count where there are several.
const KINDS: Record<CheckKind, [string, string?]> = {
  speed: ["Speed", "The turntable's speed. A record played at the wrong speed (a 45 at 33⅓) gets its track changes wrong too: record it again at the right speed. A turntable a little fast or slow, measured from the locked groove, makes every file a little sharp or flat: set its pitch control right, or turn on Turntable speed in Cleanup."],
  split: ["Track change", "Leadertape isn't sure where one track ends and the next starts. Listen across it and move the end or start if it's wrong."],
  cut_off: ["Cut off?", "The track's length is far off the release's, or it stops without fading out: it may be cut off or run into the next. Listen to its ending and move its start or end if needed."],
  not_found: ["No match", "The track's preview wasn't found where it was placed: it may be the wrong track, or elsewhere in the recording. Listen, and move its start or end if needed."],
  clipping: ["Clipping", "The recording level was too high here: the waveform is cut flat where it hit the top of the recording's range. Listen to the recording, and if it crackles or distorts, record the side again aiming between −16 and −6 dBFS."],
  dropout: ["Dropout", "The music cuts to digital silence for a moment, which a record can't do. The computer or audio interface missed some audio while recording. Record it again with a larger buffer size."],
  quiet: ["Too quiet", "The recording level was too low. If this app turns up the volume, the noise of what was recorded will come up too. Record the side again aiming between −16 and −6 dBFS."],
  hum: ["Hum", "A mains hum (50 or 60 Hz and its harmonics) between the tracks, most often from the turntable's ground wire. Fix this and re-record."],
  wow: ["Off-centre", "The record's hole isn't at the centre of its grooves, so held notes rise and fall in pitch once a turn, more towards the label. Re-centre the record and record the side again, or turn on Wow in Cleanup."],
  channels: ["Channels", "Something's wrong with the left and right channels: one silent, one quieter on every track, or one wired the wrong way round. Fix this and re-record."],
  preview: ["No preview", "Other tracks on the release had preview audio to find in the recording, but this one didn't, so it was placed by its length and the gaps around it. Listen to check it's the right track."],
  tracklist: ["Tracklist", "A track that may or may not be on the recording, or isn't on the release found (so it gets no track number)."],
  screenshot: ["Screenshot", "The screenshot cut off some text, so a title or album may be incomplete. Check the tags."],
  limit_cap: ["Limit cap", "Reaching the target loudness needed more limiting than the cap allows, so these are a little quieter than the target. Fine to leave, or raise the cap under Loudness to make them louder."],
  loudness: ["Volume", "The MP3 still peaks higher than it should after limiting, or a track was turned down as the EQ or cleanup took it over 0 dB."],
  cleanup: ["Cleanup", "The cleanup did something unusual here: listen to it."],
  release: ["Release"],
  art: ["Cover art"],
  other: ["Other"],
};

/** The sentences every one of several checks ends with, such as the same advice for each clipped track, to say
 * once under them rather than on every row. Each check keeps at least its first sentence. */
function sharedAdvice(texts: string[]): string {
  if (texts.length < 2) return "";
  const split = texts.map((t) => t.split(/(?<=[.!?])\s+(?=[A-Z“"])/));
  const shortest = Math.min(...split.map((x) => x.length));
  let n = 0;
  while (n < shortest - 1 && split.every((x) => x[x.length - 1 - n] === split[0][split[0].length - 1 - n])) n++;
  return n ? split[0].slice(-n).join(" ") : "";
}

/** Where a thing to check takes you, to look at it or put it right. */
interface Destination {
  label: string;
  go: () => void;
}

function ToCheck({ plan, splits, onShow, onShowEnd, onShowAt, onTrack, onCleanup, onRelease, onDismiss }: {
  plan: Plan; splits: Split[]; onShow: (s: Split) => void; onShowEnd: (t: PlanTrack) => void; onShowAt: (t: number) => void;
  onTrack: (i: number) => void; onCleanup: () => void; onRelease: (c: PlanCheck) => void; onDismiss: (ids: string[]) => void;
}) {
  const [closed, setClosed] = useState<CheckKind[]>([]);     // kinds whose explanations are folded away
  const groups = (Object.keys(KINDS) as CheckKind[])
    .map((kind) => ({ kind, checks: plan.checks.filter((c) => c.kind === kind) }))
    .filter((g) => g.checks.length);
  if (!groups.length) {
    return (
      <p className="mt-4 flex items-center gap-2.5 border border-dashed border-line-strong bg-panel px-3 py-2 text-sm text-mute">
        <Icon name="check" className="size-4 shrink-0 text-ink" />
        <span><span className="font-medium text-ink">Nothing left to check.</span> Listen through, or make the files.</span>
      </p>
    );
  }
  const n = plan.checks.length;
  const trackOf = (c: PlanCheck) => (c.track !== null ? plan.tracks[c.track] : undefined);
  const splitOf = (c: PlanCheck) => (c.kind === "split" ? splits.find((x) => x.index === c.track) : undefined);

  /** Splits and endings are on the waveform; loudness is set under Cleanup; a track's own things are in its
   * row; the release's in its details. */
  const destination = (c: PlanCheck): Destination | null => {
    const t = trackOf(c), sp = splitOf(c);
    if (sp) return { label: "Show", go: () => onShow(sp) };
    if (c.kind === "cut_off" && t) return { label: "Show", go: () => onShowEnd(t) };
    if (c.at !== null) return { label: "Show", go: () => onShowAt(c.at!) };
    if (c.kind === "loudness" || c.kind === "limit_cap") return { label: "Volume", go: onCleanup };
    if (c.kind === "release" || c.kind === "art") return { label: "Edit info", go: () => onRelease(c) };
    if (t) return { label: `Open ${trackNumber(t)}`, go: () => onTrack(t.index) };
    const toCleanup = c.kind === "cleanup" || c.kind === "wow" || (c.kind === "speed" && plan.settings.speed.by);
    if (toCleanup) return { label: "Cleanup", go: onCleanup };
    return null;
  };

  /** A check's text without the track's title it starts with, where its tag already shows the title:
   * "“Gaze”: 57% of …" reads "57% of …", "“Gaze” reached the cap …" reads "Reached the cap …". */
  const said = (c: PlanCheck, shared = "") => {
    const t = trackOf(c);
    let text = c.text.replace("(listen to the removed file)", "(listen with Removed, under the waveform)");   // the CLI's words
    if (shared && text.endsWith(shared)) text = text.slice(0, -shared.length).trimEnd();
    const quoted = t && `“${t.title}”`;
    if (!t || splitOf(c) || !quoted || !text.startsWith(quoted)) return text;
    const rest = text.slice(quoted.length).replace(/^:?\s+/, "");
    return rest ? rest[0].toUpperCase() + rest.slice(1) : text;
  };

  /** Which track (or which split, between two tracks) a check is about. */
  const tag = (c: PlanCheck) => {
    const t = trackOf(c);
    if (!t) return null;
    const next = splitOf(c) && plan.tracks[t.index + 1];
    return (
      <span className="tabular inline-flex max-w-56 shrink-0 items-center gap-1.5 justify-self-start border border-accent px-1.5 text-xs leading-5 text-accent-ink" {...help(c.text, true)}>
        {next ? `${trackNumber(t)} → ${trackNumber(next)}` : <><span className="font-medium">{trackNumber(t)}</span><span className="truncate">{t.title}</span></>}
      </span>
    );
  };

  // One: a line, with where it takes you and "Looks right".
  if (n === 1) {
    const c = plan.checks[0], d = destination(c), t = trackOf(c);
    return (
      <div className="mt-4 flex items-start gap-2.5 border border-accent bg-panel px-3 py-2 text-sm text-accent-ink">
        <Icon name="alert" className="mt-0.5 size-4 shrink-0" />
        {/* Short of room, the buttons go under the words, at the right. */}
        <div className="flex min-w-0 flex-1 flex-wrap items-start justify-end gap-x-3 gap-y-1">
          <p className="min-w-0 flex-[1_1_18rem]">
            <Tip tip={KINDS[c.kind][1]} className="font-medium">1 thing to check.</Tip>{" "}
            {t && !splitOf(c) && <span className="font-medium">{trackNumber(t)}: </span>}{said(c)}
          </p>
          <span className="flex shrink-0 gap-3">
            {d && (
              <button type="button" onClick={d.go} className={cx(BRACKETED, "leading-5")} {...help(c.text)}>
                <Brackets>{d.label}</Brackets>
              </button>
            )}
            <button type="button" className={cx(BRACKETED, "leading-5")} onClick={() => onDismiss([c.id])}
              {...help("Take this off the list")}>
              <Brackets>{c.kind === "split" ? "Looks right" : "Dismiss"}</Brackets>
            </button>
          </span>
        </div>
      </div>
    );
  }
  return (
    // Laid out by the room the callout has (a container query), not the window's: the sidebar and the inspector
    // take much of it.
    <div className="@container mt-4">
      <Callout title={`${n} things to check`}>
        <ul className="divide-y divide-dotted divide-line-strong">
          {groups.map(({ kind, checks }) => {
            const [name, tip] = KINDS[kind];
            const tracked = checks.filter((c) => c.track !== null).length;
            // With several tracks the explanations take room (each says much the same), so they can be folded.
            const details = !closed.includes(kind) || tracked <= 1;
            const shared = sharedAdvice(checks.map((c) => c.text));
            return (
              <li key={kind} className="grid gap-x-3 gap-y-1.5 py-2 first:pt-0 last:pb-0 @2xl:grid-cols-[8rem_1fr_auto]">
                <div className="flex flex-wrap items-baseline gap-x-2 @2xl:block">
                  <Tip tip={tip} className="font-medium">{name}{checks.length > 1 && <span className="tabular font-normal text-mute"> ({checks.length})</span>}</Tip>
                  {tracked > 1 && (
                    <button type="button" className="text-xs text-mute underline decoration-dotted underline-offset-4 hover:text-accent-ink @2xl:mt-1 @2xl:block"
                      onClick={() => setClosed(details ? [...closed, kind] : closed.filter((k) => k !== kind))}>{details ? "Less" : "Details"}</button>
                  )}
                </div>
                <div className="min-w-0">
                  {/* One grid for the group, so the texts start at one place however wide the tracks' tags are,
                      and the buttons line up after them. */}
                  <ul className="space-y-1.5 @2xl:grid @2xl:grid-cols-[auto_minmax(0,1fr)_auto] @2xl:gap-x-3 @2xl:gap-y-1.5 @2xl:space-y-0">
                    {checks.map((c) => {
                      const d = destination(c);
                      const t = tag(c);
                      return (
                        <li key={c.id} className="flex flex-wrap items-start gap-x-3 gap-y-1 @2xl:col-span-3 @2xl:grid @2xl:grid-cols-subgrid">
                          {t}
                          {details || !t
                            ? <p className={cx("min-w-0 flex-1 basis-60 text-ink-2", !t && "@2xl:col-span-2")}>{said(c, shared)}</p>
                            : <span className="flex-1" />}
                          {d && (
                            <button type="button" onClick={d.go} className={cx(BRACKETED, "shrink-0 text-sm leading-5 @2xl:col-start-3")}
                              {...help(c.text)}>
                              <Brackets>{d.label}</Brackets>
                            </button>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                  {details && shared && <p className="mt-2 text-ink-2">{shared}</p>}
                </div>
                <button type="button" className={cx(BRACKETED, "self-start justify-self-start text-sm @2xl:justify-self-end")}
                  onClick={() => onDismiss(checks.map((c) => c.id))}
                  {...help(checks.length > 1 ? "Take all of these off the list" : "Take this off the list")}>
                  <Brackets>{kind === "split" ? "Looks right" : "Dismiss"}</Brackets>
                </button>
              </li>
            );
          })}
        </ul>
      </Callout>
    </div>
  );
}

// --- the selected split -----------------------------------------------------------------------------

/** Why the track change beside the selected start or end is one to check. Setting the end before it or the start
 * after it takes it off the list, as does Looks right. */
function ChangeToCheck({ split, tracks, onDismiss }: { split: Split; tracks: PlanTrack[]; onDismiss: () => void }) {
  const [a, b] = [tracks[split.index], tracks[split.index + 1]];
  return (
    <div className="mt-4 flex items-start gap-2.5 border border-accent bg-accent-soft px-3 py-2 text-sm text-accent-ink">
      <Icon name="alert" className="mt-0.5 size-4 shrink-0" />
      <p className="min-w-0 flex-1">
        <span className="font-medium">{trackNumber(a)} to {trackNumber(b)}:</span>{" "}
        {split.reasons.length ? split.reasons.join("; ") : split.doubt?.replace(/\.$/, "")}. Listen across it, and move the end or start if it's wrong.
      </p>
      <button type="button" className={cx(BRACKETED, "shrink-0 leading-5")} onClick={onDismiss} {...help("Take this off the list")}>
        <Brackets>Looks right</Brackets>
      </button>
    </div>
  );
}

// --- tracks and tags ----------------------------------------------------------------------------------

/** A column of the tracks: its heading, what it means, and its width in the tracks' box as it narrows: wide (from
 * 720 px), middling (630 px) and narrow, where null leaves it out. */
interface Column {
  name: string;
  help: string;
  wide: string;
  middling: string | null;
  narrow: string | null;
  right?: boolean;
}

// Shown from the middling width, or only wide; the rest always.
const MIDDLING = "hidden @2xl:block";
const WIDE = "hidden @3xl:block";

function columns(unrecorded: boolean): Column[] {
  return [
    { name: "", help: "", wide: "2.5rem", middling: "2.5rem", narrow: "2.5rem" },
    { name: "Title", help: "", wide: "minmax(0,1.5fr)", middling: "minmax(0,1.5fr)", narrow: "minmax(0,1.5fr)" },
    { name: "Artist", help: "", wide: "minmax(0,1fr)", middling: "minmax(0,1fr)", narrow: "minmax(0,1fr)" },
    { name: "Length", help: "The track's length as it will be cut", wide: "3.75rem", middling: "3.75rem", narrow: "3.75rem", right: true },
    { name: "Release", help: "The track's length on the release. Orange: the track as cut is more than 6 s longer or shorter, so a start or end may be in the wrong place.",
      wide: "4rem", middling: "4rem", narrow: null, right: true },
    // Only when some of a release's tracks aren't on the recording: they're listed too, greyed.
    ...(unrecorded ? [{ name: "Rec'd", help: "Whether the track is on the recording. Those that aren't get no file.",
      wide: "3rem", middling: "3rem", narrow: "3rem" }] : []),
  ];
}

/** The class that shows a column's cells at the widths it has room. */
function shownAt(c: Column) {
  return c.narrow ? undefined : c.middling ? MIDDLING : WIDE;
}

type TrimTo = number | null | "playhead";
/** What a change sends back: whether the rip took it (false: refused, and the page says why), or nothing. */
type Saved = Promise<boolean> | void;

/** After a field sends a change: `putBack` what the rip has in the field, if the change was refused. */
function putBackIfRefused(saved: Saved, putBack: () => void) {
  void saved?.then((ok) => { if (!ok) putBack(); });
}

function TrackList({ plan, editing, current, onEdit, editingRelease, onEditRelease, jobId, onCover, onSave, onPlay, onClean,
  loading, onTrim, onRevert, onAuto, selected, onSelectEdge }: {
  plan: Plan; editing: number | null; current: number | null; onEdit: (i: number | null) => void;
  editingRelease: string | null; onEditRelease: (id: string | null) => void; jobId: string; onCover: OnCover;
  onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => Saved;
  onPlay: (a: number, b: number) => void; onClean: (i: number) => void; loading: string | null;
  onTrim: (i: number, edge: Edge, t: TrimTo) => Saved; onRevert: (i: number) => void; onAuto: (i: number, edge: Edge) => void;
  selected: EdgeRef | null; onSelectEdge: (track: number, edge: Edge) => void;
}) {
  const unrecorded = plan.releases.some((r) => r.missing.length > 0);
  const cols = columns(unrecorded);
  const widths = (w: (c: Column) => string | null) => cols.flatMap((c) => (w(c) ? [w(c)] : [])).join(" ");
  // The columns as the box has room for them (a container query on the box: the page's width says little,
  // with the sidebar and the inspector either side).
  const grid = {
    className: "grid grid-cols-(--narrow) items-center gap-x-3 px-3 @2xl:grid-cols-(--middling) @3xl:grid-cols-(--wide)",
    style: { "--wide": widths((c) => c.wide), "--middling": widths((c) => c.middling), "--narrow": widths((c) => c.narrow) } as React.CSSProperties,
  };
  const col = (name: string) => shownAt(cols.find((c) => c.name === name)!);
  return (
    <>
      <div {...grid} className={cx(grid.className, "border-b border-ink py-2 text-[0.68rem] tracking-[0.12em] text-mute uppercase")}>
        {cols.map((c) => (
          <span key={c.name} className={cx("truncate", c.right && "text-right", shownAt(c))}><Tip tip={c.help}>{c.name}</Tip></span>
        ))}
      </div>
      {/* Rows ruled dashed, as every list of tracks is, the last one closed under it too. */}
      <ul className="border-b border-dashed border-line-strong">
        {plan.tracks.map((t, i) => {
          const rel = plan.releases.find((r) => r.id === t.release);
          const open = editing === t.index;
          const inverted = open || (editing === null && current === t.index);
          const toggle = () => onEdit(open ? null : t.index);
          // Each release's tracks come under its heading, where its details are edited: in recording order, so
          // a release whose tracks aren't together (rare) has a heading at each run of them.
          const heading = rel && (i === 0 || plan.tracks[i - 1].release !== t.release);
          const off = t.vs_release !== null && Math.abs(t.vs_release) > 6;
          return (
            <Fragment key={t.index}>
            {heading && (
              <ReleaseHeading plan={plan} release={rel} first={i === 0} open={editingRelease === rel.id}
                onToggle={() => onEditRelease(editingRelease === rel.id ? null : rel.id)} onOpen={() => onEditRelease(rel.id)}
                onSave={onSave} jobId={jobId} onCover={onCover} />
            )}
            <li id={`track-${t.index}`} className={cx("scroll-mt-14 scroll-mb-20", !heading && "border-t border-dashed border-line-strong")}>
              <div role="button" tabIndex={0} onClick={toggle} aria-expanded={open} aria-label={`Track ${trackNumber(t)}: ${t.title}`}
                onKeyDown={(e) => { if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggle(); } }}
                {...help(t.checks.length ? t.checks.join("\n") : undefined)}
                {...grid}
                className={cx(grid.className, "py-2 text-left text-sm focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-accent",
                  inverted ? "bg-ink text-paper" : "hover:bg-ink/[0.04]")}>
                <span className={cx("tabular", t.checks.length ? cx("font-medium", inverted ? "text-accent-on-ink" : "text-accent-ink")
                  : inverted ? undefined : "text-mute")} aria-label={t.checks.length ? `${trackNumber(t)}, something to check` : undefined}>
                  {trackNumber(t)}
                </span>
                <span className="flex min-w-0 items-center gap-2">
                  <span className={cx("truncate", inverted && "font-bold")}>{t.title}</span>
                  {t.edited.length > 0 && <span className="shrink-0 border border-dashed border-line-strong px-1 text-[0.65rem] text-mute">edited</span>}
                </span>
                <span className="truncate">{t.artist}</span>
                <span className="tabular text-right">{t.length_text}</span>
                <span className={cx("tabular text-right", col("Release"), off ? cx("font-medium", inverted ? "text-accent-on-ink" : "text-accent-ink")
                  : inverted ? "text-faint" : "text-mute")}
                  {...help(t.vs_release === null ? "The release doesn't say how long it is" : `${signed(t.vs_release)} s against the release`, true)}>
                  {t.vs_release === null ? "–" : clock(t.length - t.vs_release)}
                </span>
                {unrecorded && <span>Yes</span>}
              </div>
              {open && <TrackEditor plan={plan} track={t} onSave={onSave} onPlay={onPlay} loading={loading} onTrim={onTrim}
                onRevert={onRevert} onAuto={onAuto} onClean={onClean} selected={selected} onSelectEdge={onSelectEdge}
                onClose={() => onEdit(null)} />}
            </li>
            {/* After the release's last track on the recording, those it has that aren't. */}
            {rel && !plan.tracks.slice(i + 1).some((u) => u.release === t.release) && rel.missing.map((m) => (
              <li key={`${rel.id}-${m.position}-${m.number}-${m.title}`} {...grid} {...help("Not on the recording")}
                className={cx(grid.className, "border-t border-dashed border-line-strong py-2 text-sm text-faint")}>
                <span className="tabular">{m.position || m.number || ""}</span>
                <span className="truncate">{m.title}</span>
                <span className="truncate">{rel.artist}</span>
                <span className="tabular text-right">–</span>
                <span className={cx("tabular text-right", col("Release"))}>{m.length === null ? "–" : clock(m.length)}</span>
                <span>No</span>
              </li>
            ))}
            </Fragment>
          );
        })}
      </ul>
    </>
  );
}

const INPUT = "mt-1 h-8 w-full border border-ink bg-panel px-2.5 text-sm focus:bg-paper focus:outline-1 focus:outline-offset-0 focus:outline-ink";

export function Field({ label, value, onCommit, className }: {
  label: string; value: string; onCommit: (v: string) => Saved; className?: string;
}) {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  return (
    <label className={cx("block", className)}>
      <Label>{label}</Label>
      <input value={v} onChange={(e) => setV(e.target.value)}
        onBlur={() => v.trim() !== value && putBackIfRefused(onCommit(v.trim()), () => setV(value))}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          if (e.key === "Escape") { setV(value); (e.target as HTMLInputElement).blur(); }
        }}
        className={INPUT} />
    </label>
  );
}

/** A track's start or end, typed as m:ss.mmm (or seconds), set when the field is left. Focused, it's the one
 * selected on the waveform, which "Set … to playhead" and the arrow keys move. Under it, whether it was set by
 * hand or auto-detected; set by hand, "Auto" puts it back where Leadertape had it. */
function TimeField({ label, at, set, onFocus, onCommit, onAuto }: {
  label: string; at: number; set: boolean; onFocus: () => void; onCommit: (t: number) => Saved; onAuto: () => void;
}) {
  const shown = clock(at, 3);
  const [v, setV] = useState(shown);
  useEffect(() => setV(shown), [shown]);
  const id = useId();
  const commit = () => {
    const m = v.trim().match(/^(?:(\d+):)?(\d+(?:\.\d*)?)$/);
    const t = m ? Number(m[1] ?? 0) * 60 + Number(m[2]) : NaN;
    if (Number.isFinite(t) && Math.abs(t - at) >= 0.0005) putBackIfRefused(onCommit(t), () => setV(shown));
    else setV(shown);
  };
  return (
    <div>
      <div className="flex items-baseline justify-between gap-2">
        <label htmlFor={id}><Label>{label}</Label></label>
        {set && (
          <button type="button" className={cx(BRACKETED, "text-xs")} onClick={onAuto}
            aria-label={`${label}: back to auto-detected`} {...help(`Back to where Leadertape put the ${label.toLowerCase()}`)}>
            <Brackets>Auto</Brackets>
          </button>
        )}
      </div>
      <input id={id} value={v} onChange={(e) => setV(e.target.value)} onFocus={onFocus} onBlur={commit} spellCheck={false}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          if (e.key === "Escape") { setV(shown); (e.target as HTMLInputElement).blur(); }
        }}
        className={cx(INPUT, "tabular", !set && "text-ink-2")} />
      <p className="mt-0.5 text-xs text-mute">{set ? "Set by hand" : "Auto-detected"}</p>
    </div>
  );
}

/** How the track's length compares with the release's. */
function againstRelease(t: PlanTrack) {
  if (t.vs_release === null) return "the release doesn't say how long it is";
  const release = clock(t.length - t.vs_release);
  const d = Math.round(Math.abs(t.vs_release));
  if (!d) return `as long as the release's ${release}`;
  return `${d} s ${t.vs_release < 0 ? "shorter" : "longer"} than the release's ${release}`;
}

function TrackEditor({ plan, track, onSave, onPlay, loading, onTrim, onRevert, onAuto, onClean, selected, onSelectEdge, onClose }: {
  plan: Plan; track: PlanTrack; onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => Saved;
  onPlay: (a: number, b: number) => void; loading: string | null;
  onTrim: (i: number, edge: Edge, t: TrimTo) => Saved; onRevert: (i: number) => void; onAuto: (i: number, edge: Edge) => void;
  onClean: (i: number) => void;
  selected: EdgeRef | null; onSelectEdge: (track: number, edge: Edge) => void; onClose: () => void;
}) {
  const s = track.clean_stats;
  const i = track.index;
  // "Set … to playhead" sets the start or the end, whichever is selected on the waveform (the start if neither).
  const edge: Edge = selected?.track === i ? selected.edge : "start";
  const off = track.vs_release !== null && Math.abs(track.vs_release) > 6;
  const cleaning = !!plan.settings.clean;
  const typed = (e: Edge) => (t: number) => {
    const [lo, hi] = edgeRange(plan.tracks, i, e);
    return onTrim(i, e, Math.min(Math.max(t, lo), hi));
  };
  return (
    <div className="border-t border-ink bg-accent-soft px-3 pt-3 pb-3 pl-[3.25rem] text-sm">
      {track.checks.length > 0 && (
        <ul className="mb-3 space-y-1 text-accent-ink">
          {track.checks.map((c) => (
            <li key={c} className="flex gap-2"><Icon name="alert" className="mt-0.5 size-3.5 shrink-0" />{c}</li>
          ))}
        </ul>
      )}
      {/* Short of room (in the tracks' box), the start and end go on a line of their own. */}
      <div className="grid grid-cols-2 items-start gap-3 @xl:grid-cols-[minmax(0,1fr)_minmax(0,1fr)_8.5rem_8.5rem]">
        <Field label="Title" value={track.title} onCommit={(v) => onSave(i, { title: v }, { title: track.edited.includes("title") ? track.title : "" })} />
        <Field label="Artist" value={track.artist} onCommit={(v) => onSave(i, { artist: v }, { artist: track.edited.includes("artist") ? track.artist : "" })} />
        <TimeField label="Start" at={track.starts_at} set={track.start_set} onFocus={() => onSelectEdge(i, "start")} onCommit={typed("start")}
          onAuto={() => onAuto(i, "start")} />
        <TimeField label="End" at={track.ends_at} set={track.end_set} onFocus={() => onSelectEdge(i, "end")} onCommit={typed("end")}
          onAuto={() => onAuto(i, "end")} />
      </div>
      <div className="mt-2.5 flex flex-wrap items-center gap-x-3 gap-y-1">
        <p className="mr-auto min-w-0">
          Length {track.length_text} <span className="text-faint">//</span>{" "}
          <span className={off ? "text-accent-ink" : "text-mute"}>{againstRelease(track)}</span>
        </p>
        {loading && <span className="inline-flex items-center gap-2 text-accent-ink" role="status"><Spinner /> {loading}</span>}
        <button type="button" className={BRACKETED} onClick={() => onPlay(track.starts_at, track.starts_at + 8)}
          {...help("Play the first 8 seconds")}><Brackets><Icon name="play" className="size-3" /> Start</Brackets></button>
        <button type="button" className={BRACKETED} onClick={() => onPlay(track.ends_at - 8, track.ends_at)}
          {...help("Play the last 8 seconds")}><Brackets><Icon name="play" className="size-3" /> End</Brackets></button>
        <button type="button" className={BRACKETED} onClick={() => onTrim(i, edge, "playhead")}
          {...help(`Set the track's ${edge} where the playhead is (${edge === "start" ? "I" : "O"}). Focus the Start or End field, or click its flag on the waveform, to choose which.`)}>
          <Brackets>Set {edge} to playhead</Brackets>
        </button>
        {(track.start_set || track.end_set) && (
          <button type="button" className={BRACKETED} onClick={() => onRevert(i)} {...help("Back to where Leadertape put the start and end (both auto-detected)")}>
            <Brackets>Revert</Brackets>
          </button>
        )}
      </div>
      {s && (
        <dl className="mt-2 grid grid-cols-[5rem_1fr] gap-x-3 gap-y-1 text-xs">
          <dt className="tracking-[0.12em] text-mute uppercase">Cleanup</dt>
          <dd className="tabular">
            {Math.round(s.repairs_per_min)} repairs a minute · {Math.round(s.on_hits_pct)}% on drum hits · 8–16 kHz {signed(s.hf_change_db)} dB
          </dd>
        </dl>
      )}
      <div className="mt-3 flex items-center gap-3 border-t border-dotted border-line-strong pt-3">
        <label className="flex items-center gap-2.5" {...help(cleaning ? "Untick tracks that sound better as they are" : "Turn on a cleanup step first")}>
          <Switch label={`Clean “${track.title}”`} checked={cleaning && cleansTrack(plan, i)} disabled={!cleaning} onChange={() => onClean(i)} />
          <span className={cleaning ? undefined : "text-faint"}>Clean this track</span>
        </label>
        <button type="button" className={cx(BRACKETED, "ml-auto")} onClick={onClose}><Brackets>Done</Brackets></button>
      </div>
    </div>
  );
}

/** A release's cover in the table, as a button that opens its details: "Edit" shows over it on hover. */
function EditCover({ label, onClick, className, children }: {
  label: string; onClick: () => void; className?: string; children: React.ReactNode;
}) {
  return (
    <button type="button" onClick={onClick} aria-label={label} {...help(label)}
      className={cx("group relative block shrink-0 focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-accent", className)}>
      {children}
      <span aria-hidden className="pointer-events-none absolute inset-x-0 bottom-0 bg-ink/80 text-center text-[0.5rem] tracking-[0.12em] text-paper uppercase opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
        Edit
      </span>
    </button>
  );
}

function releaseName(r: PlanRelease) {
  return [r.artist, r.album].filter(Boolean).join(" – ") || "this release";
}

/** A release's heading over its tracks: its cover and what it is (label, catalogue number, year, genre).
 * "Edit release info" (or the cover) opens its cover, album, album artist, year and genre under it, on a tinted
 * ground, as a track opens under its row (the only place they're edited). */
function ReleaseHeading({ plan, release, first, open, onToggle, onOpen, onSave, jobId, onCover }: {
  plan: Plan; release: PlanRelease; first: boolean; open: boolean; onToggle: () => void; onOpen: () => void;
  onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => Saved;
  jobId: string; onCover: OnCover;
}) {
  const n = plan.releases.indexOf(release);
  const facts = [labelName(release.label), release.catno, release.year, release.genre].filter(Boolean);
  return (
    <li id={`release-${n}`} className={cx("scroll-mt-14 scroll-mb-20 border-b border-dashed border-line-strong",
      !first && "border-t border-t-ink", open && "bg-accent-soft")}>
      <div className="flex items-center gap-3 px-3 py-2.5">
        <EditCover label={`Edit the cover of ${releaseName(release)}`} onClick={onOpen} className="size-9">
          <Cover url={release.art_url} className="size-full" />
        </EditCover>
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{release.artist} – {release.album}</div>
          <div className="text-xs text-mute">
            {facts.map((f, i) => <Fragment key={i}>{i > 0 && <span className="text-faint"> // </span>}{f}</Fragment>)}
            {/* As Discogs' API terms ask, by what came from it: a link to the release there. */}
            {release.source === "discogs" && release.source_url && (
              <>{facts.length > 0 && <span className="text-faint"> // </span>}
                <a href={release.source_url} target="_blank" rel="noreferrer noopener" className="underline decoration-dotted underline-offset-2 hover:text-ink">Data provided by Discogs</a>.</>
            )}
          </div>
        </div>
        <button type="button" className={cx(BRACKETED, "shrink-0 px-1.5 text-sm")} aria-expanded={open} onClick={onToggle}>
          <Brackets>{open ? "Done" : "Edit release info"}</Brackets>
        </button>
      </div>
      {open && <div className="border-t border-dotted border-line-strong px-3 pt-3 pb-4"><ReleaseFields plan={plan} release={release} onSave={onSave} jobId={jobId} onCover={onCover} /></div>}
    </li>
  );
}

/** The label's name without the copyright line it can come with (an older rip's release from Apple Music has
 * "℗ 2025 Neptune Discs"). */
function labelName(label: string | null) {
  const name = label?.replace(/^\s*(?:[℗©]|\([PC]\))\s*(?:\d{4}(?:\s*[-–]\s*\d{4})?\s+)?/i, "").trim();
  return name && !/^\d{4}$/.test(name) ? name : null;   // only a year: nothing to show
}

/** A release's cover, album, album artist, year and genre: the tags saved through its first track. */
export function ReleaseFields({ plan, release, onSave, jobId, onCover }: {
  plan: Plan; release: PlanRelease; onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => Saved;
  jobId: string; onCover: OnCover;
}) {
  const first = plan.tracks.find((t) => t.release === release.id);
  if (!first) return null;
  const save = (key: string, before: string) => (v: string) => onSave(first.index, { [key]: v }, { [key]: before });
  return (
    <div className="flex gap-5">
      <ReleaseCover jobId={jobId} release={release} onCover={onCover} />
      <div className="grid flex-1 content-start gap-x-3 gap-y-3 grid-cols-2">
        <Field label="Artist" value={release.artist} onCommit={save("album_artist", release.artist)} />
        <Field label="Album" value={release.album} onCommit={save("album", release.album)} />
        <Field label="Year" value={release.year} onCommit={save("year", release.year)} />
        <Field label="Genre" value={release.genre} onCommit={save("genre", release.genre)} />
      </div>
    </div>
  );
}

export function Notes({ plan, className }: { plan: Plan; className?: string }) {
  if (!plan.notes.length) return null;
  return (
    <details className={cx("group border border-dashed border-line-strong bg-panel", className)}>
      {/* (The whole bar opens it: it's tinted under the pointer, so it looks it.) */}
      <summary className="flex list-none items-center gap-2 px-3 py-2 text-xs tracking-[0.2em] text-mute uppercase transition-colors hover:bg-ink/[0.04] hover:text-ink">
        <span aria-hidden className="inline-block w-2 tracking-normal">
          <span className="group-open:hidden">▸</span><span className="hidden group-open:inline">▾</span>
        </span>
        Notes <span className="tabular text-faint">({plan.notes.length})</span>
      </summary>
      <ol className="space-y-1.5 border-t border-dotted border-line-strong px-3 py-3 text-sm text-ink-2">
        {plan.notes.map((n, i) => (
          <li key={i} className="flex gap-3">
            <span className="tabular shrink-0 text-xs leading-5 text-faint">{String(i + 1).padStart(2, "0")}</span>
            <span>{n}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}

const SHORTCUTS: [string, string][] = [
  ["Space", "Play or pause"],
  ["J / K", "Previous or next start or end"],
  ["← / →", "Nudge the selected start or end 10 ms (⇧ 100 ms)"],
  ["I / O", "Set the track's start or end at the playhead"],
  ["C", "Clean a click you just heard"],
  ["⌘Z", "Undo the last change"],
  ["⌘ scroll", "Zoom the waveform"],
  ["?", "Show or hide these"],
];

/** The keyboard shortcuts, over the top of the waveforms, just under the ? that shows them. */
function Shortcuts({ onClose }: { onClose: () => void }) {
  return (
    <div className="absolute inset-x-4 top-3 z-20 border border-ink bg-panel sm:inset-x-5 sm:top-4" role="dialog" aria-label="Keyboard shortcuts">
      <div className="flex h-7 items-center justify-between border-b border-dashed border-line-strong pl-3">
        <span className="text-[0.65rem] tracking-[0.15em] text-mute uppercase">Keyboard shortcuts</span>
        <button type="button" onClick={onClose} aria-label="Close the shortcuts" {...help("Close (Esc)")}
          className="grid h-full w-8 place-items-center text-mute transition-colors hover:text-accent-ink">
          <Icon name="close" className="size-3" />
        </button>
      </div>
      <dl className="grid grid-cols-[auto_1fr] items-center gap-x-4 gap-y-1.5 p-3 text-xs sm:grid-cols-[auto_1fr_auto_1fr]">
        {SHORTCUTS.map(([k, what]) => (
          <div key={k} className="contents">
            <dt><kbd className="inline-block min-w-8 border border-ink bg-panel px-1.5 py-0.5 text-center font-sans">{k}</kbd></dt>
            <dd className="text-ink-2">{what}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
