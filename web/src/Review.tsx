// Review: the recording as a waveform with each track's start and end on it, a close-up of every one of them, and the
// tracks (ReviewTracks.tsx), each with anything to check about it on its row; in the inspector at the right, what applies
// to the whole rip: the cleanup, the EQ and the output. All editable before (and after) the files are made. Every
// change is saved straight away and can be undone with ⌘Z.

import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { api, problem, type Job, type Peaks, type Plan, type PlanCheck, type PlanEdit, type PlanMark, type PlanTrack, type Variant } from "./api";
import { clock, duration } from "./format";
import type { PlanEditor } from "./planEdits";
import { RecordingChecks, destination } from "./ReviewChecks";
import { ChangeRelease, CountAgain, IddAgain, RecordingsAgain, type AgainActions } from "./ChangeRelease";
import { CleanupPanel, cleanupKey, toggleCleaned } from "./Cleanup";
import { asItWas, cleanupNow, differs, fixing } from "./levels";
import { CloseUps, useCloseUpsOpen } from "./CloseUps";
import { EqPanel } from "./Eq";
import { edgeOf, placeChecks, toCheckText } from "./checks";
import { follow, type TrackCommand } from "./arranging";
import { extraMarks } from "./clicks";
import {
  edgeAt, edgeRange, endingView, hearing, pushed, step, theEdge, type Edge, type EdgeAt, type EdgeRef, type View,
} from "./edges";
import { whatGoes } from "./DeleteRip";
import { useHostEvent } from "./host";
import { ActionBar, Inspector } from "./frame";
import { khz } from "./interfaces";
import { Key } from "./keys";
import { OutputFoot } from "./Output";
import { player, usePlayer } from "./player";
import { usePlayhead } from "./playhead";
import { AddRecording, RecordingList, type RecordingActions } from "./Recordings";
import { joins, recordingsSaid } from "./joined";
import { Notes, TrackList, type TrackActions } from "./ReviewTracks";
import { countsText, releaseEnd, trackNumber, wellOff } from "./tracks";
import {
  BRACKETED, Brackets, Button, cx, help, Icon, Segmented, showAndFlash, Spinner, Tag, TitleBar, Warn,
} from "./ui";
import { Waveform, waveformHeight, type HandMark } from "./Waveform";

const SPAN = 20;   // seconds shown around a track change
// C while playing looks for the click just heard from this long before it was heard to this long after (a person
// presses some 0.2 to 0.3 s after hearing a click); C while stopped, this far either side of the playhead.
const HEARD = [0.6, 0.1] as const, AT_PLAYHEAD = 0.05;

/** The review's action bar: Delete rip, and what's next. */
export interface ReviewBar {
  deleting: boolean;
  onDelete: () => void;
  onBack?: () => void;                                          // a make that stopped: back to where it got to
  next?: { label: ReactNode; busy: boolean; run: () => void };  // make the files, or carry on
}

/** `recordings`: what adds to them, or changes them. `recordNext`: the box to record the next side in, while it's open. */
export function Review({ job, plan, editor, bar, again, recordings, recordNext }: {
  job: Job; plan: Plan; editor: PlanEditor; bar: ReviewBar; again: AgainActions; recordings: RecordingActions; recordNext: ReactNode;
}) {
  const { edit, undo, saving, error, setError } = editor;
  const [peaks, setPeaks] = useState<Peaks | null>(null);
  // The waveform's own trouble, kept apart from a change's: a change saved after it doesn't take it away.
  const [noPeaks, setNoPeaks] = useState<string | null>(null);
  const [view, setView] = useState<View | null>(null);
  const [chosen, setSelected] = useState<EdgeRef | null>(null);
  const selected = chosen && theEdge(plan.tracks, chosen);           // the start or end the arrow keys nudge
  const [draft, setDraft] = useState<EdgeAt | null>(null);           // where it's been nudged to, not saved yet
  const [editing, setEditing] = useState<number | null>(null);         // the track that's open
  const [editingRelease, setEditingRelease] = useState<string | null>(null);   // whose info is open under its heading
  const [changing, setChanging] = useState<string | null>(null);       // the release another is being picked for
  const [count, setCount] = useState<number | null>();                 // another count of tracks to ID (undefined: the one there is)
  const [heard, setHeard] = useState<EdgeRef | null>(null);            // the start or end last asked to be heard
  const [closeUps, setCloseUps] = useCloseUpsOpen();
  const nudge = useRef<{ at: EdgeAt; cancel?: () => void; firstTry?: () => void } | null>(null);
  const playerState = usePlayer();
  const [shortcuts, setShortcuts] = useState(false);
  const [variant, setVariant] = useState<Variant>("original");
  const [marks, setMarks] = useState<number[] | null>(null);
  const [marking, setMarking] = useState<HandMark[]>([]);              // clicks marked, being looked for
  const listenAfter = useRef<number | null>(null);                    // a mark to listen to once it's found
  const versionOf = (v: Variant) => cleanupKey(plan, v);

  const dropNudge = () => {
    nudge.current?.cancel?.();
    nudge.current = null;
    setDraft(null);
  };
  // Leaving Review sends a nudge still waiting for the keys to rest. Only this Review can retry a
  // refused one, even if the refusal comes after it's closed.
  useEffect(() => () => {
    const last = nudge.current;
    last?.cancel?.();
    last?.firstTry?.();
    nudge.current = null;
  }, []);

  // The page goes by a track's place in the list, which a split or a join changes: what was open, selected or heard is
  // still so. (Before anything's drawn of the new list.)
  const [listed, setListed] = useState(plan.tracks);
  if (listed !== plan.tracks) {
    setListed(plan.tracks);
    if (listed.map((t) => t.id).join("\n") !== plan.tracks.map((t) => t.id).join("\n")) {
      const now = (e: EdgeRef | null) => { const track = e && follow(listed, plan.tracks, e.track); return track === null ? null : { ...e!, track }; };
      setEditing((i) => (i === null ? null : follow(listed, plan.tracks, i)));
      setSelected(now);
      setHeard(now);
      dropNudge();
    }
  }

  const splits = useMemo(() => plan.tracks.flatMap((t) => (t.split_after ? [t.split_after] : [])), [plan]);
  // Where one track ends and the next starts, after track i; those Leadertape is unsure of are to check.
  const toCheck = useMemo(() => splits.filter((s) => s.flagged).map((s) => s.index), [splits]);

  useEffect(() => {
    setNoPeaks(null);
    api.peaks(job.id).then(setPeaks).catch((e) => setNoPeaks(problem(e)));
    return () => player.stop();
  }, [job.id]);

  // With nothing changed, there's only the original to hear: that's what plays, and the row says why.
  const cleaning = !!plan.settings.clean;
  const nothing = variant !== "original" && !differs(plan, variant);
  const playing: Variant = nothing ? "original" : variant;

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
  const keyNow = `${playing}|${versionOf(playing)}`;
  const lastKey = useRef(keyNow);
  useEffect(() => {
    const key = keyNow;
    if (key === lastKey.current) return;
    lastKey.current = key;
    if (player.state.playing || player.state.loading) {
      const { start, end } = player.state;
      player.play(api.audioUrl(job.id, start, end, playing, versionOf(playing)), start, end, player.lastPosition);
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
  const setTrim = (track: number, which: Edge, t: number | null): Promise<boolean> => {
    const { track: i, edge } = theEdge(plan.tracks, { track, edge: which });
    // Typing or dragging the same point supersedes a nudge still waiting to be saved.
    if (nudge.current?.at.track === i && nudge.current.at.edge === edge) dropNudge();
    return saveTrim(i, edge, t);
  };
  const saveTrim = (i: number, edge: Edge, t: number | null): Promise<boolean> => {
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

  /** Split a track, join it with the next, separate one again, or say whether it's made, or runs straight into the next. What
   * undoes all but whether it's made is the list of tracks as it is now. */
  const command = (c: TrackCommand, findStart = false) => {
    if (c.does === "make") return void edit({ make: { [c.track]: c.make } }, { make: { [c.track]: !c.make } });
    const body: PlanEdit = c.does === "split" ? { split: { track: c.track, at: round3(c.at), find_start: findStart } }
      : c.does === "join" ? { join: c.track } : c.does === "run on" ? { runs_on: { [c.track]: c.on } } : { separate: c.id };
    void edit(body, { arrangement: plan.arrangement }).then((done) => {
      if (done && c.does === "split") setSelected({ track: c.track + 1, edge: "start" });      // (to hear it, and move it)
    });
  };

  const waveformBox = useRef<HTMLElement>(null);
  // A recording added, moved or taken out: what ID tracks will do about it is kept in sight, as the list grows.
  const recordingsBox = useRef<HTMLElement>(null);
  const order = job.recordings.map((r) => r.path).join("\n"), was = useRef(order);
  useEffect(() => {
    if (was.current !== order && job.recordings_changed) recordingsBox.current?.scrollIntoView({ block: "nearest" });
    was.current = order;
  }, [order, job.recordings_changed]);

  /** Select a track's start or end, in the middle of the view. */
  const goTo = (e: EdgeRef) => {
    setSelected(e);
    setView(around(edgeAt(plan.tracks[e.track], e.edge), view ? view.t1 - view.t0 : SPAN, plan.duration));
  };
  /** Go to a start or end and hear it: a close-up, Play it, and J and K. */
  const hear = (e: EdgeRef) => {
    goTo(e);
    setHeard(e);
    const [a, b] = hearing(edgeAt(plan.tracks[e.track], e.edge), plan.duration);
    playRange(a, b);
  };
  /** Select a track's start or end, and bring it into view if it isn't. */
  const selectEdge = (e: EdgeRef) => {
    setSelected(e);
    const t = edgeAt(plan.tracks[e.track], e.edge);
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
    nudge.current?.cancel?.();
    const save = () => {
      nudge.current = { at: next };
      void saveTrim(next.track, next.edge, next.t).then((ok) => {
        if (nudge.current?.at !== next) return;     // already moved again or left Review
        if (ok) dropNudge();
        else nudge.current.cancel = editor.saves.later(save);
      });
    };
    nudge.current = { at: next, cancel: editor.saves.later(save, 500), firstTry: save };
  };

  const playRange = (a: number, b: number, from = a, as: Variant = playing) => {
    a = Math.max(0, a);
    b = Math.min(plan.duration, b);
    player.play(api.audioUrl(job.id, a, b, as, versionOf(as)), a, b, from);
  };
  const playFrom = (t: number) => {
    setHeard(null);
    playRange(t, t + 30);
  };
  const playOrPause = () => {
    if (playerState.playing) return player.pause();
    const last = player.lastPosition;
    playFrom(view && last > view.t0 && last < view.t1 ? last : view?.t0 ?? 0);
  };
  const zoom = (factor: number) => view && setView(around((view.t0 + view.t1) / 2,
    Math.min(plan.duration, Math.max(2, (view.t1 - view.t0) * factor)), plan.duration));

  // Where the things to check take you, outlined for a moment when you get there.
  const showMoment = (t: number) => {
    // Four seconds either side: Play plays from the start of the view, just before it.
    setSelected(null);
    setView(around(t, 8, plan.duration));
    showAndFlash(waveformBox.current, "nearest");
  };
  const showCleanup = () => showAndFlash(document.getElementById("cleanup"));

  /** Open a track, or none. One with something to check opens with the place it's about in view: for one that's too
   * long or too short, both where it ends and where the release has it end. */
  const openTrack = (i: number | null) => {
    setEditing(i);
    if (i === null) return;
    setTimeout(() => document.getElementById(`track-${i}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" }), 0);   // once it's open
    const t = plan.tracks[i], first = (placed.tracks[i] ?? [])[0];
    const edge = first && edgeOf(first, t);
    if (!edge) return;
    if (first.kind === "cut_off" && wellOff(t.vs_release)) {
      setSelected({ track: i, edge });
      setView(endingView(t.ends_at, releaseEnd(t)!, plan.duration));
    } else goTo({ track: i, edge });
  };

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
    const as: Variant = playing === "original" && (cleaning || eq) ? "cleaned" : playing;
    if (as !== variant) {
      lastKey.current = `${as}|${versionOf(as)}`;    // (so switching doesn't play it twice)
      setVariant(as);
    }
    setHeard(null);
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
    if (nudge.current?.cancel) {
      // A nudge not yet sent to be saved: undoing it is not sending it.
      dropNudge();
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
  // start…) and play it, arrows nudge the selected one, ⌘Z undoes.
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
        const next = step(selected, plan.tracks, e.key === "k" ? 1 : -1);
        if (next) hear(next);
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

  // What's to check, where each is written: above the recording, on its release's heading or on its track's row.
  const placed = useMemo(() => placeChecks(plan), [plan]);
  const problems = plan.tracks.flatMap((tr) => (placed.tracks[tr.index] ?? [])
    .flatMap((c) => { const edge = edgeOf(c, tr); return edge ? [theEdge(plan.tracks, { track: tr.index, edge })] : []; }));
  const dismiss = (id: string) => edit({ dismiss: [id] });
  const fix = (kind: string) => edit({ fix: { [kind]: true } }, { fix: { [kind]: false } });
  const to = (c: PlanCheck) => destination(c, plan, showMoment, showCleanup);
  /** "Cancel": the box closes, and what was picked in it goes. */
  const cancelChange = () => { setChanging(null); again.onDismiss(); };
  const actions: TrackActions = {
    onOpen: openTrack,
    onMake: (track, make) => command({ does: "make", track, make }),
    onCommand: command, onSplitAtGap: (track, at) => command({ does: "split", track, at }, true),
    onHear: hear, onSelect: selectEdge,
    onTrim: setTrim, onRevert: job.again?.state === "done" ? undefined : revertTrims,      // (one way back at a time)
    onClean: (i) => {
      const body = toggleCleaned(plan, i);
      if (body) edit(body, asItWas(plan, body));
      else setError("At least one track has to be cleaned. To clean none, turn the cleanup steps off.");
    },
    onSave: editor.saveTags, onCover: editor.saveCover,
    onWhich: (i, which) => {
      const t = plan.tracks[i];
      edit({ which: { [i]: which } }, { which: { [i]: t.release_track },
        tags: { [i]: { title: t.edited.includes("title") ? t.title : "", artist: t.edited.includes("artist") ? t.artist : "" } } });
    },
    onDismiss: dismiss, to,
    onEditRelease: (id) => { setEditingRelease(id); if (id && changing) cancelChange(); },
    onChangeRelease: (id) => { if (id) { setChanging(id); setEditingRelease(null); setCount(undefined); } else cancelChange(); },
    onCount: (n) => { setCount(n === plan.tracks.length ? undefined : n); if (changing) cancelChange(); },
  };
  const changed = plan.releases.find((r) => r.id === changing);
  const opened = editing === null ? null : plan.tracks[editing];
  // In view: declick's, and the clicks marked by hand that are found (once, if declick has one there too).
  const byHand = !view || !plan.settings.clean?.declick ? []
    : extraMarks(marks ?? [], plan.marks.filter((m) => m.track !== null)).filter((t) => t >= view.t0 && t <= view.t1);
  const inView = marks === null && !byHand.length ? null : (marks?.length ?? 0) + byHand.length;
  const counts = countsText(plan);
  // The recording: its file, when the rip was started, and what's on it.
  const about = [plan.recordings.map((r) => r.name).join(", "), `started ${started(job.created)}`, counts].filter(Boolean).join(" · ");
  const none = !plan.tracks.some((tr) => tr.make);
  const joined = useMemo(() => joins(plan.recordings), [plan.recordings]);
  const listRecordings = job.recordings.length > 1 || job.recordings_changed;
  // (One ID tracks at a time: another release's, or another count's, takes in the recordings there are too.)
  const toId = job.recordings_changed && !changed && count === undefined;
  return (
    <div>
      <RecordingChecks checks={placed.whole} plan={plan} onShowAt={showMoment} onCleanup={showCleanup} onFix={fix} onDismiss={dismiss} />
      <section ref={waveformBox} className="@container scroll-mt-4 scroll-mb-4 border border-ink bg-panel">
        <TitleBar title={<span {...help(about)}>Recording</span>} squeeze aside={
          <>
            {inView !== null && cleaning && (
              <span className="tabular shrink-0" {...help("Clicks the cleanup would repair in view, marked in orange", true)}>
                <span className={cx(inView > 0 && "font-medium text-ink")}>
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
            <Waveform peaks={peaks} duration={plan.duration} tracks={plan.tracks} recordings={plan.recordings} view={view} selected={selected}
              draft={draft} toCheck={toCheck} onView={setView} onSelect={setSelected} current={editing}
              note={opened && wellOff(opened.vs_release) ? { t: releaseEnd(opened)!, text: `the release ends ${trackNumber(opened)} about here` } : null}
              onSeek={playFrom} marks={marks ?? undefined} handMarks={handMarks}
              onMark={(t, half) => markClick(t, [t - half, t + half], !playerState.playing)}
              onListenMark={listenTo} onRemoveMark={unmarkClick} onCommand={command}
              onTrim={(i, edge, t) => setTrim(i, edge, t)}
              busy={playerState.loading ? loadingText(playing) : null} />
          ) : (
            // Made again if the cache was emptied, which for a long recording takes a while.
            <div className="flex items-center justify-center gap-2 text-sm text-mute"
              style={{ height: waveformHeight(plan.recordings.length) }}>
              {noPeaks ?? <><Spinner /> Drawing the waveform</>}
            </div>
          )}
        </div>
        {/* Playing it, under the waveform: play, where the playhead is and what to hear; the zoom and the close-ups at
            the right, on a line of their own where there isn't room. */}
        <div className="flex flex-wrap items-center gap-2 border-t border-ink px-3 py-2">
          <span className="relative">
            <button type="button" aria-label={playerState.playing ? "Pause" : "Play"} {...help(`${playerState.playing ? "Pause" : "Play"} (Space)`)}
              onClick={playOrPause}
              className={cx("grid size-control shrink-0 place-items-center border border-ink transition-colors",
                playerState.playing ? "bg-ink text-paper" : "bg-panel hover:bg-ink hover:text-paper")}>
              <Icon name={playerState.playing ? "pause" : "play"} className="size-3.5" />
            </button>
            <Key k="Space" className="-top-3 -left-1" />
          </span>
          <Timecode tracks={plan.tracks} />
          <Segmented label="What to hear" value={variant} onChange={setVariant}
            options={[{ value: "original", label: "Original", hint: variantHint(plan, "original") },
              { value: "cleaned", label: "Cleaned", hint: variantHint(plan, "cleaned") },
              { value: "removed", label: "Removed", hint: variantHint(plan, "removed") }]} />
          {nothing && (
            <span className="flex items-center gap-2 text-sm" role="status">
              It's off.
              <button type="button" className={BRACKETED} {...help("Turn on the rumble filter and click repair, at Normal")}
                onClick={() => edit({ cleanup: { ...cleanupNow(plan), derumble: true, declick: "normal" } }, { cleanup: plan.settings.clean })}>
                <Brackets>Try Normal</Brackets>
              </button>
            </span>
          )}
          {view && (
            <div className="ml-auto flex items-center gap-2">
              <div className="flex h-control items-stretch border border-ink bg-panel text-sm">
                <button type="button" aria-label="Zoom out" {...help("Zoom out (⌘ scroll)")} className="w-7 hover:bg-ink hover:text-paper"
                  onClick={() => zoom(2)}>−</button>
                <span className="tabular grid min-w-10 place-items-center border-x border-ink px-1.5" {...help("Seconds in view", true)}>
                  {Math.round(view.t1 - view.t0)}s
                </span>
                <button type="button" aria-label="Zoom in" {...help("Zoom in (⌘ scroll)")} className="w-7 hover:bg-ink hover:text-paper"
                  onClick={() => zoom(0.5)}>+</button>
              </div>
              <Button className="px-2.5!" aria-expanded={closeUps} onClick={() => setCloseUps(!closeUps)}
                {...help("Every track's start and end, close up")}>
                <span aria-hidden>{closeUps ? "−" : "+"}</span> Close-ups
              </Button>
            </div>
          )}
        </div>
        {closeUps && (
          <CloseUps peaks={peaks} duration={plan.duration} tracks={plan.tracks} joins={joined} selected={selected} draft={draft}
            problems={problems} onPick={hear} />
        )}
      </section>
      {error && <Warn alert className="mt-2">{error}</Warn>}
      {job.again?.state === "done" && <div className="mt-4"><IddAgain again={job.again} actions={again} /></div>}

      <section className="@container mt-4 border border-ink bg-panel">
        <TitleBar title="Tracks" squeeze aside={
          <span className="tabular min-w-0 truncate">{counts}</span>
        } />
        <TrackList plan={plan} checks={placed.tracks} releaseChecks={placed.releases} open={editing} editingRelease={editingRelease}
          changing={changed ? { release: changed.id, box: <ChangeRelease job={job} plan={plan} release={changed} actions={again} /> } : null}
          counting={count === undefined ? null : {
            count, box: <CountAgain job={job} plan={plan} count={count} onCancel={() => setCount(undefined)} actions={again} />,
          }}
          jobId={job.id} playing={heard && { edge: heard, loading: playerState.loading }} actions={actions} />
        <Notes notes={job.recording_note ? [job.recording_note, ...plan.notes] : plan.notes} />
      </section>

      {/* The recordings, when there's more than one; and the row that adds the next side, however many there are. */}
      <section ref={recordingsBox} aria-label="Recordings" className="mt-4 scroll-mb-4 border border-ink bg-panel">
        {listRecordings && (
          <>
            <TitleBar title={job.recordings.length > 1 ? "Recordings" : "Recording"} aside={job.recordings.length > 1 ? recordingsSaid(job) : undefined} />
            <RecordingList job={job} onJob={recordings.onJob} />
            {toId && <RecordingsAgain job={job} plan={plan} actions={again} />}
          </>
        )}
        <div className={cx(listRecordings && "border-t border-line")}><AddRecording job={job} actions={recordings} /></div>
      </section>
      {recordNext && <div className="mt-4 [&>section]:mt-0">{recordNext}</div>}

      <Inspector foot={<OutputFoot plan={plan} onError={setError} onChange={(next) => edit({ output: next }, { output: plan.settings.output })} />}>
        {/* (Its line at the foot is the output's own when there's no room between them.) */}
        <div className="-mb-px border-b border-ink">
          <CleanupPanel plan={plan} onEdit={(body) => edit(body, asItWas(plan, body))} marking={marking.length > 0}
            onShowMark={(m) => setView(around(m.found ?? m.at, view ? Math.min(view.t1 - view.t0, 20) : 4, plan.duration))}
            onListenMark={listenTo} onRemoveMark={unmarkClick} />
          <EqPanel jobId={job.id} eq={eq} live={variant === "cleaned"} playing={playerState.playing} onChange={(next) => edit({ eq: next }, { eq })}
            onListen={() => setVariant("cleaned")} />
        </div>
      </Inspector>

      <ActionBar
        left={(
          <Button variant="away" busy={bar.deleting} onClick={bar.onDelete}
            {...help(`${whatGoes(job)} Any files made stay where they are.`)}>
            Delete rip
          </Button>
        )}
        right={<>
          {bar.onBack && (
            <Button variant="quiet" onClick={bar.onBack}>
              <Icon name="back" className="size-3.5" /> Back to where it got to
            </Button>
          )}
          <p className="flex items-center gap-2 text-sm whitespace-nowrap">
            <Icon name={plan.checks.length ? "alert" : "check"} className={cx("size-4", plan.checks.length > 0 && "text-accent-ink")} />
            {toCheckText(plan.checks.length)}
          </p>
          {bar.next && (
            <span {...help(none ? "Every track is left out. Tick Make on one to make it." : undefined)}>
              {/* (While another release is being picked, ID tracks is what the page is for.) */}
              <Button variant={changed || toId ? "secondary" : "primary"} onClick={bar.next.run} busy={bar.next.busy}
                disabled={none || bar.next.busy}>{bar.next.label}</Button>
            </span>
          )}
        </>} />
    </div>
  );
}

/** When the rip was started, in full: "Dec 4, 2026, 11:08 AM". */
export function started(iso: string) {
  const d = new Date(iso);
  return `${d.toLocaleDateString([], { day: "numeric", month: "short", year: "numeric" })}, ${d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" })}`;
}

/** Where the playhead is: in the whole recording, after which track it's in and how far into it (as in its file).
 * Before a track's start it counts down to it; past its end it runs on, greyed. */
function Timecode({ tracks }: { tracks: PlanTrack[] }) {
  const at = usePlayhead(1);
  const t = at ?? 0;
  const track = at === null ? undefined : tracks.find((x) => t >= x.starts_at && t < x.ends_at)
    ?? tracks.find((x) => t < x.starts_at) ?? tracks[tracks.length - 1];
  const inTrack = track ? t - track.starts_at : 0;
  const outside = !track || t < track.starts_at || t >= track.ends_at;
  return (
    <div className={cx("tabular flex h-control items-stretch border border-ink bg-panel text-sm", at === null && "text-mute")}>
      {track ? (
        <span {...help(`Where the playhead is in track ${trackNumber(track)}, “${track.title}”, from its start, as in its file`
          + (outside ? ". It's outside the track now: before its start or after its end." : ""), true)}
          className={cx("grid place-items-center border-r border-ink px-1.5 text-xs", outside && "text-mute")}>
          {trackNumber(track)} {inTrack < 0 ? "−" : ""}{clock(Math.abs(inTrack))}
        </span>
      ) : <Tag>Pos</Tag>}
      <span {...help("Where the playhead is in the whole recording", true)} className="grid min-w-16 place-items-center px-1.5">{clock(t, 1)}</span>
    </div>
  );
}

/** What's being waited for before a stretch plays: the cleaned and removed versions are made on the spot. */
function loadingText(variant: Variant) {
  return variant === "original" ? "Loading the audio…" : variant === "cleaned" ? "Cleaning this stretch…" : "Working out what's been removed…";
}

function variantHint(plan: Plan, variant: Variant) {
  const { clean, wow, fixes } = plan.settings;
  if (variant === "removed") {
    if (fixes.some((f) => f.on && f.kind !== "hum")) {
      return "What the cleanup and the fixes change: with a channel turned up or over, some of the music too.";
    }
    return fixing(plan) ? "Only what's taken out: you should hear clicks, hiss and the hum, not drums."
      : "Only what the cleanup takes out: you should hear clicks and hiss, not drums.";
  }
  const cleanup = fixing(plan) ? "the fixes, the cleanup" : "the cleanup";
  if (variant === "cleaned") return `As the files will sound, with ${cleanup}${wow.on ? ", the EQ and the off-centre wow corrected" : " and the EQ"}.`;
  return clean || fixing(plan) ? `The recording as it is, without ${cleanup} or the EQ, at the files' level.`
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

// --- the keys -----------------------------------------------------------------------------------------

const SHORTCUTS: [string, string][] = [
  ["Space", "Play or pause"],
  ["J / K", "Hear the previous or next start or end"],
  ["← / →", "Nudge the selected start or end 10 ms (⇧ 100 ms)"],
  ["I / O", "Set the track's start or end at the playhead"],
  ["C", "Clean a click you just heard"],
  ["⌘Z", "Undo the last change"],
  ["⌘ scroll", "Zoom the waveform"],
  ["?", "Show or hide these"],
];

/** The keyboard shortcuts, over the waveforms, just under the ? that shows them. */
function Shortcuts({ onClose }: { onClose: () => void }) {
  return (
    <div className="absolute top-1.5 right-2 left-2 z-20 border border-ink bg-panel p-4 text-xs shadow-menu @xl:left-auto @xl:w-[460px]"
      role="dialog" aria-label="Keyboard shortcuts">
      <div className="mb-3 flex items-center justify-between">
        <span className="caps text-mute">Keyboard shortcuts</span>
        <button type="button" onClick={onClose} aria-label="Close the shortcuts" {...help("Close (Esc)")}
          className="-m-1 grid size-small place-items-center text-ink">
          <Icon name="close" className="size-3.5" />
        </button>
      </div>
      <dl className="grid grid-cols-[96px_1fr] gap-x-3 gap-y-1.5">
        {SHORTCUTS.map(([k, what]) => (
          <div key={k} className="contents">
            <dt className="font-bold"><kbd className="font-sans">{k}</kbd></dt>
            <dd>{what}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
