// Review: the recording as a waveform with each track's in and out points on it, the things to check, the
// cleanup and EQ, what's made, and the tracks, all editable before (and after) the files are made. Every change is saved straight away and
// can be undone with ⌘Z.

import { Fragment, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, problem, type CheckKind, type Job, type Peaks, type Plan, type PlanCheck, type PlanEdit, type PlanRelease, type PlanTrack, type Split, type Variant } from "./api";
import { CleanupPanel, cleanupKey, cleansTrack, toggleCleaned } from "./Cleanup";
import { EqPanel } from "./Eq";
import { OutputBox, formatName } from "./Output";
import { player, usePlayer } from "./player";
import { BRACKETED, Brackets, Button, Callout, Cover, Disc, Icon, Section, Segmented, Spinner, Tag, TitleBar, Tip, showAndFlash, cx, num, signed } from "./ui";
import { Waveform, changeAt, clock, edgeRange, pushed, type Edge, type EdgeAt, type EdgeRef, type View } from "./Waveform";

const SPAN = 20;   // seconds shown around a track change
const SAVING_AFTER_MS = 400;   // a save quicker than this isn't announced, so the title bar doesn't blink

/** Saving edits to the plan, with ⌘Z to undo them. The rip page holds it, so the header's release fields
 * share the undo history with the rest. */
export function usePlanEdits(jobId: string, onPlan: (p: Plan) => void) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const history = useRef<PlanEdit[]>([]);

  const edit = useCallback(async (body: PlanEdit, undo?: PlanEdit) => {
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

  const undo = useCallback(async () => {
    const last = history.current.pop();
    if (last) await edit(last);   // with no inverse, so undoing doesn't add to the history
  }, [edit]);

  /** Change a release's tags, through its first track. */
  const saveTags = useCallback((i: number, tags: Record<string, string>, before: Record<string, string>) =>
    edit({ tags: { [i]: tags } }, { tags: { [i]: before } }), [edit]);

  /** Choose a release's cover: one kept with `api.keepCover` (its name), or null for the release's own. */
  const saveCover = useCallback((release: string, cover: string | null, before: string | null) =>
    edit({ covers: { [release]: cover } }, { covers: { [release]: before } }), [edit]);

  /** After the plan is replaced wholesale (going back to what the files were made with): nothing to undo. */
  const forget = useCallback(() => { history.current = []; }, []);

  return { edit, undo, saveTags, saveCover, forget, saving, error, setError, canUndo: history.current.length > 0 };
}
export type PlanEditor = ReturnType<typeof usePlanEdits>;

/** `editingRelease` is whose details are open under its heading in the tracks; the rip page holds it, so its
 * header's cover can open them too (`onShowRelease`, by the release's index). */
export function Review({ job, plan, editor, editingRelease, onEditRelease, onShowRelease }: {
  job: Job; plan: Plan; editor: PlanEditor;
  editingRelease: string | null; onEditRelease: (id: string | null) => void; onShowRelease: (n: number) => void;
}) {
  const { edit, undo, saving, error, setError } = editor;
  const [peaks, setPeaks] = useState<Peaks | null>(null);
  const [view, setView] = useState<View | null>(null);
  const [selected, setSelected] = useState<EdgeRef | null>(null);   // the in or out point the arrow keys nudge
  const [draft, setDraft] = useState<EdgeAt | null>(null);           // where it's been nudged to, not saved yet
  const [editing, setEditing] = useState<number | null>(null);
  const nudge = useRef<number | null>(null);
  const playerState = usePlayer();
  const [help, setHelp] = useState(false);
  const [variant, setVariant] = useState<Variant>("original");
  const [marks, setMarks] = useState<number[] | null>(null);
  const mp3 = useMp3(job.id);
  const version = cleanupKey(plan);

  const splits = useMemo(() => plan.tracks.flatMap((t) => (t.split_after ? [t.split_after] : [])), [plan]);
  // Where one track ends and the next starts, after track i; those vinylrip is unsure of are to check.
  const changes = useMemo(() => plan.tracks.slice(0, -1).map((t) => t.index), [plan]);
  const toCheck = useMemo(() => splits.filter((s) => s.flagged).map((s) => s.index), [splits]);

  useEffect(() => {
    api.peaks(job.id).then(setPeaks).catch((e) => setError(problem(e)));
    return () => player.stop();
  }, [job.id, setError]);

  // One thing plays at a time: the recording (with the cleanup and EQ as set) or a file as made.
  useEffect(() => {
    if (playerState.playing) mp3.stop();
  }, [playerState.playing]); // eslint-disable-line react-hooks/exhaustive-deps

  // With nothing to clean there's nothing removed, and with no EQ either, nothing but the original to hear.
  useEffect(() => {
    if (variant === "removed" && !plan.settings.clean) setVariant("original");
    if (variant === "cleaned" && !plan.settings.clean && !plan.settings.eq) setVariant("original");
  }, [plan.settings.clean, plan.settings.eq, variant]);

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
  // is still loading (else the one asked for before would start once ready, under the wrong button).
  const lastKey = useRef(`${variant}|${version}`);
  useEffect(() => {
    const key = `${variant}|${version}`;
    if (key === lastKey.current) return;
    lastKey.current = key;
    if (player.state.playing || player.state.loading) {
      const { start, end } = player.state;
      player.play(api.audioUrl(job.id, start, end, variant, version), start, end, player.lastPosition);
    }
  }, [variant, version, job.id]);

  // Start on the out point before the first track change to check, if any (it's what gets set, not the split,
  // which in a long gap such as a side change can be far from it); otherwise on the first track's in point,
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

  const waveformBox = useRef<HTMLElement>(null);
  const showWaveform = () => waveformBox.current?.scrollIntoView({ behavior: "smooth", block: "nearest" });

  /** Select the out point before track change i, and bring the change into view. */
  const selectChange = (i: number, span = view ? view.t1 - view.t0 : SPAN) => {
    setSelected({ track: i, edge: "end" });
    setView(around(changeAt(plan.tracks, i), span, plan.duration));
  };

  /** Move the selected in or out point by delta seconds, saved once the keys rest for a moment (so a run of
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

  const playRange = (a: number, b: number, from = a) => {
    a = Math.max(0, a);
    b = Math.min(plan.duration, b);
    player.play(api.audioUrl(job.id, a, b, variant, version), a, b, from);
  };
  const playFrom = (t: number) => playRange(t, t + 30);
  const playOrPause = () => {
    if (playerState.playing) return player.pause();
    const last = player.lastPosition;
    playFrom(view && last > view.t0 && last < view.t1 ? last : view?.t0 ?? 0);
  };

  // Where the things to check take you, outlined for a moment when you get there.
  const flashWaveform = () => showAndFlash(waveformBox.current, "nearest");
  const showSplit = (sp: Split) => {
    selectChange(sp.index, SPAN);
    flashWaveform();
  };
  const showEnding = (t: PlanTrack) => {
    // The last 15 s of the track and the start of the next, with its out point selected to nudge.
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

  // Keyboard: space plays, J/K go between track changes, arrows nudge the selected in or out point, ⌘Z undoes.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      const el = e.target as HTMLElement;
      if (el.closest("input, textarea, select, [contenteditable]")) return;
      if (e.key === "?") {
        setHelp((h) => !h);
      } else if (e.key === "Escape") {
        setHelp(false);
      } else if ((e.metaKey || e.ctrlKey) && e.key === "z") {
        e.preventDefault();
        undo();
      } else if (e.key === " ") {
        e.preventDefault();
        playOrPause();
      } else if (e.key === "j" || e.key === "k") {
        if (!changes.length) return;
        // The change the selection is beside (an in point's is the one before it), then the next or previous.
        const at = selected ? (selected.edge === "end" ? selected.track : selected.track - 1) : -1;
        const to = at + (e.key === "k" ? 1 : selected?.edge === "start" ? 0 : -1);
        selectChange(Math.min(changes.length - 1, Math.max(0, to)));
      } else if ((e.key === "i" || e.key === "o") && !e.metaKey && !e.ctrlKey) {
        trimAtPlayhead(e.key === "i" ? "start" : "end");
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

  // The track change the selected in or out point is beside, when it's one to check.
  const near = selected && splits.find((sp) => sp.flagged && sp.index === (selected.edge === "end" ? selected.track : selected.track - 1));
  const cleaning = !!plan.settings.clean;
  const noCleanup = cleaning ? undefined : "Turn on a cleanup step to hear what it takes out";
  const nothingToHear = cleaning || eq ? undefined : "Turn on a cleanup step or the EQ to hear the difference";
  return (
    <>
      <ToCheck plan={plan} splits={splits} onShow={showSplit} onShowEnd={showEnding} onShowAt={showMoment} onTrack={openTrack}
        onCleanup={showCleanup} onRelease={showRelease} onDismiss={(texts) => edit({ dismiss: texts })} />

      <section ref={waveformBox} className="mt-6 scroll-mt-14 scroll-mb-20 border border-ink bg-panel">
        <TitleBar title="Recording" aside={
          <>
            <span className="truncate">{saving ? <>Saving<Spinner /></> : editor.canUndo ? "Saved · ⌘Z undoes" : <><span className="hidden sm:inline">Drag in/out points to adjust · click waveform to preview audio</span></>}</span>
            <button type="button" onClick={() => setHelp((h) => !h)} aria-expanded={help} aria-label="Keyboard shortcuts"
              className={cx("hidden size-5 items-center justify-center border text-xs sm:flex",
                help ? "border-ink bg-ink text-paper" : "border-ink text-ink hover:bg-ink hover:text-paper")}>?</button>
          </>
        } />
        <div className="relative p-4 sm:p-5">
        {help && <Shortcuts onClose={() => setHelp(false)} />}
        {peaks && view ? (
          <Waveform peaks={peaks} duration={plan.duration} tracks={plan.tracks} view={view} selected={selected}
            draft={draft} toCheck={toCheck} onView={setView} onSelect={setSelected}
            onSeek={playFrom} marks={marks ?? undefined}
            onTrim={(i, edge, t) => setTrim(i, edge, t)}
            busy={playerState.loading ? loadingText(variant) : null} />
        ) : (
          <div className="flex h-[335px] items-center justify-center text-mute">{error ? <span className="text-sm">{error}</span> : <Spinner />}</div>
        )}

        {/* Transport: play and zoom, what to hear, and the track change to check beside the selection. */}
        <div className="mt-4 flex flex-wrap items-center gap-x-3 gap-y-2">
          <Button variant={playerState.playing ? "primary" : "secondary"} className="w-24" aria-label={playerState.playing ? "Pause" : "Play"} onClick={playOrPause}>
            <Icon name={playerState.playing ? "pause" : "play"} className="size-3.5" />
            {playerState.playing ? "Pause" : "Play"}
          </Button>
          <Timecode tracks={plan.tracks} />
          {view && (
            <div className="flex border border-ink">
              <Tag>Zoom</Tag>
              <button type="button" aria-label="Zoom out" title="Zoom out" className="grid h-[calc(2rem-2px)] w-8 place-items-center hover:bg-ink hover:text-paper"
                onClick={() => setView(around((view.t0 + view.t1) / 2, Math.min(plan.duration, (view.t1 - view.t0) * 2), plan.duration))}>−</button>
              <span className="tabular grid place-items-center border-x border-ink px-2 text-xs text-mute" title="Seconds in view">
                {Math.round(view.t1 - view.t0)}s
              </span>
              <button type="button" aria-label="Zoom in" title="Zoom in" className="grid h-[calc(2rem-2px)] w-8 place-items-center hover:bg-ink hover:text-paper"
                onClick={() => setView(around((view.t0 + view.t1) / 2, Math.max(2, (view.t1 - view.t0) / 2), plan.duration))}>+</button>
            </div>
          )}
          <Segmented label="What to hear" tag="Audio" value={variant} onChange={setVariant}
            options={[{ value: "original", label: "Original", hint: variantHint("original", cleaning) },
              { value: "cleaned", label: "Cleaned", hint: variantHint("cleaned", cleaning), disabled: nothingToHear },
              { value: "removed", label: "Removed", hint: variantHint("removed", cleaning), disabled: noCleanup }]} />
          {marks !== null && cleaning && (
            <span className={cx("tabular text-xs", marks.length ? "text-accent-ink" : "text-mute")}
              title="Clicks the cleanup would repair in view, marked in orange">
              {marks.length} click{marks.length === 1 ? "" : "s"} in view
            </span>
          )}
        </div>
        {error && peaks && <p className="mt-3 text-sm text-accent-ink">{error}</p>}
        {near && <ChangeToCheck split={near} tracks={plan.tracks}
          onDismiss={() => near.doubt && edit({ dismiss: [near.doubt] })} />}

        <div className="mt-8 grid gap-x-5 gap-y-8 lg:grid-cols-2">
          <CleanupPanel plan={plan} onEdit={(body) => edit(body)} />
          <EqPanel eq={eq} live={variant === "cleaned"} onChange={(next) => edit({ eq: next }, { eq })}
            onListen={() => setVariant("cleaned")} />
          <OutputBox plan={plan} onChange={(next) => edit({ output: next }, { output: plan.settings.output })} />
        </div>
        </div>
      </section>

      <Section title="Tracks" aside={
        <span className="hidden text-xs md:inline">Click a track to correct its metadata</span>
      }>
        <TrackList plan={plan} editing={editing} onEdit={setEditing} onSave={editor.saveTags} mp3={mp3}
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
          loading={playerState.loading ? loadingText(variant) : null}
          onTrim={(i, edge, t) => (t === "playhead" ? trimAtPlayhead(edge, i) : setTrim(i, edge, t))} />
      </Section>
      <Notes plan={plan} />
    </>
  );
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
      <span title="Where the playhead is in the whole recording" className="grid w-[5.5rem] place-items-center">{clock(t, 2)}</span>
      {track && at !== null && (
        <span title={`Where the playhead is in track ${trackNumber(track)}, “${track.title}”, from its in point, as in its file`
          + (outside ? ". It's outside the track now: before its in point or after its out point." : "")}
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

function variantHint(variant: Variant, cleaning: boolean) {
  if (variant === "removed") return "Only what the cleanup takes out: you should hear clicks and hiss, not drums.";
  if (variant === "cleaned") return "As the files will sound, with the cleanup and the EQ.";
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

// --- files as made ----------------------------------------------------------------------------------

/** Playing the files as made (an MP3 or FLAC, where there is one: see the plan's `file`), from the track list. */
function useMp3(jobId: string) {
  const audio = useRef<HTMLAudioElement>(null);
  const [playing, setPlaying] = useState<string | null>(null);
  const [at, setAt] = useState(0);
  const toggle = (file: string) => {
    const a = audio.current!;
    if (playing === file) {
      a.pause();
      setPlaying(null);
      return;
    }
    player.pause();
    a.src = api.fileUrl(jobId, file);
    a.play();
    setPlaying(file);
  };
  const stop = () => {
    audio.current?.pause();
    setPlaying(null);
  };
  const element = (
    <audio ref={audio} data-mp3 onTimeUpdate={(e) => setAt(e.currentTarget.currentTime)} onEnded={() => setPlaying(null)} />
  );
  return { playing, at, toggle, stop, element };
}
type Mp3 = ReturnType<typeof useMp3>;

// --- things to check --------------------------------------------------------------------------------

/** How each kind of check is shown: its heading (one, several) and what it means. */
// Each kind's name in the left column (short: the tip says what it means), with a count where there are several.
const KINDS: Record<CheckKind, [string, string?]> = {
  speed: ["Speed", "The record looks like it was played at the wrong speed, so the track changes are likely wrong too. Record it again at the right speed."],
  split: ["Track change", "vinylrip isn't sure where one track ends and the next starts. Listen across it and move the out or in point if it's wrong."],
  cut_off: ["Cut off?", "The track's length is far off the release's, or it stops without fading out: it may be cut off or run into the next. Listen to its ending and move its in or out point if needed."],
  not_found: ["No match", "The track's preview wasn't found where it was placed: it may be the wrong track, or elsewhere in the recording. Listen, and move its in or out point if needed."],
  clipping: ["Clipping", "The recording level was too high here: the waveform is cut flat where it hit the top of the recording's range. Listen to the recording, and if it crackles or distorts, record the side again aiming between −12 and −6 dBFS."],
  dropout: ["Dropout", "The music cuts to digital silence for a moment, which a record can't do. The computer or audio interface missed some audio while recording. Record it again with a larger buffer size."],
  quiet: ["Too quiet", "The recording level was too low. If this app turns up the volume, the noise of what was recorded will come up too. Record the side again aiming between −12 and −6 dBFS."],
  hum: ["Hum", "A mains hum (50 or 60 Hz and its harmonics) between the tracks, most often from the turntable's ground wire. Fix this and re-record."],
  channels: ["Channels", "Something's wrong with the left and right channels: one silent, one quieter on every track, or one wired the wrong way round. Fix this and re-record."],
  preview: ["No preview", "No preview audio to find in the recording, so the tracks were placed by their lengths and the gaps between them. If the lengths match the release's, they're almost certainly right."],
  tracklist: ["Tracklist", "A track that may or may not be on the recording, or isn't on the release found (so it gets no track number)."],
  screenshot: ["Screenshot", "The screenshot cut off some text, so a title or album may be incomplete. Check the tags."],
  limit_cap: ["Limit cap", "Reaching the target loudness needed more limiting than the cap allows, so these are a little quieter than the target. Fine to leave, or raise the cap under Loudness to make them louder."],
  loudness: ["Level", "The MP3 still peaks higher than it should after limiting, or a track was turned down as the EQ or cleanup took it over 0 dB."],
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
  onTrack: (i: number) => void; onCleanup: () => void; onRelease: (c: PlanCheck) => void; onDismiss: (texts: string[]) => void;
}) {
  const [closed, setClosed] = useState<CheckKind[]>([]);     // kinds whose explanations are folded away
  const groups = (Object.keys(KINDS) as CheckKind[])
    .map((kind) => ({ kind, checks: plan.checks.filter((c) => c.kind === kind) }))
    .filter((g) => g.checks.length);
  if (!groups.length) {
    return (
      <p className="mt-3 flex items-center gap-2 border border-dashed border-line-strong bg-panel px-3 py-2 text-sm text-ink-2">
        <span className="grid size-5 shrink-0 place-items-center bg-ink text-paper"><Icon name="check" className="size-3.5" /></span>
        Every track change had a clear gap, and nothing looks cut off or out of place.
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
    if (sp) return { label: "Show on waveform", go: () => onShow(sp) };
    if (c.kind === "cut_off" && t) return { label: "Show its ending", go: () => onShowEnd(t) };
    if (c.at !== null) return { label: "Show on waveform", go: () => onShowAt(c.at!) };
    if (c.kind === "loudness" || c.kind === "limit_cap") return { label: "Loudness", go: onCleanup };
    if (c.kind === "release" || c.kind === "art") return { label: "Edit release info", go: () => onRelease(c) };
    if (t) return { label: `Open ${trackNumber(t)}`, go: () => onTrack(t.index) };
    if (c.kind === "cleanup") return { label: "Cleanup", go: onCleanup };
    return null;
  };

  /** A check's text without the track's title it starts with, where its tag already shows the title:
   * "“Gaze”: 57% of …" reads "57% of …", "“Gaze” reached the cap …" reads "Reached the cap …". */
  const said = (c: PlanCheck, shared = "") => {
    const t = trackOf(c);
    let text = c.text.replace("(listen to the removed file)", "(listen with Audio: Removed)");   // the CLI's words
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
      <span className="tabular inline-flex max-w-56 shrink-0 items-center gap-1.5 justify-self-start border border-accent px-1.5 text-xs leading-5 text-accent-ink" title={c.text}>
        {next ? `${trackNumber(t)} → ${trackNumber(next)}` : <><span className="font-medium">{trackNumber(t)}</span><span className="truncate">{t.title}</span></>}
      </span>
    );
  };

  return (
    <div className="mt-3">
      <Callout title={`${n} thing${n === 1 ? "" : "s"} to check`}>
        <ul className="divide-y divide-dotted divide-line-strong">
          {groups.map(({ kind, checks }) => {
            const [name, tip] = KINDS[kind];
            const tracked = checks.filter((c) => c.track !== null).length;
            // With several tracks the explanations take room (each says much the same), so they can be folded.
            const details = !closed.includes(kind) || tracked <= 1;
            const shared = sharedAdvice(checks.map((c) => c.text));
            return (
              <li key={kind} className="grid gap-x-3 gap-y-1.5 py-2 first:pt-0 last:pb-0 sm:grid-cols-[8rem_1fr_auto]">
                <div className="flex flex-wrap items-baseline gap-x-2 sm:block">
                  <Tip tip={tip} className="font-medium">{name}{checks.length > 1 && <span className="tabular font-normal text-mute"> ({checks.length})</span>}</Tip>
                  {tracked > 1 && (
                    <button type="button" className="text-xs text-mute underline decoration-dotted underline-offset-4 hover:text-accent-ink sm:mt-1 sm:block"
                      onClick={() => setClosed(details ? [...closed, kind] : closed.filter((k) => k !== kind))}>{details ? "Less" : "Details"}</button>
                  )}
                </div>
                <div className="min-w-0">
                  {/* One grid for the group, so the texts start at one place however wide the tracks' tags are,
                      and the buttons line up after them. */}
                  <ul className="space-y-1.5 sm:grid sm:grid-cols-[auto_minmax(0,1fr)_auto] sm:gap-x-3 sm:gap-y-1.5 sm:space-y-0">
                    {checks.map((c) => {
                      const d = destination(c);
                      const t = tag(c);
                      return (
                        <li key={c.text} className="flex flex-wrap items-start gap-x-3 gap-y-1 sm:col-span-3 sm:grid sm:grid-cols-subgrid">
                          {t}
                          {details || !t
                            ? <p className={cx("min-w-0 flex-1 basis-60 text-ink-2", !t && "sm:col-span-2")}>{said(c, shared)}</p>
                            : <span className="flex-1" />}
                          {d && (
                            <button type="button" onClick={d.go} className={cx(BRACKETED, "shrink-0 text-sm leading-5 sm:col-start-3")}
                              title={c.text}>
                              <Brackets>{d.label}</Brackets>
                            </button>
                          )}
                        </li>
                      );
                    })}
                  </ul>
                  {details && shared && <p className="mt-2 text-ink-2">{shared}</p>}
                </div>
                <button type="button" className={cx(BRACKETED, "self-start justify-self-start text-sm sm:justify-self-end")}
                  onClick={() => onDismiss(checks.map((c) => c.text))}
                  title={checks.length > 1 ? "Take all of these off the list" : "Take this off the list"}>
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

/** Why the track change beside the selected in or out point is one to check. Setting the out point before it
 * or the in point after it takes it off the list, as does Looks right. */
function ChangeToCheck({ split, tracks, onDismiss }: { split: Split; tracks: PlanTrack[]; onDismiss: () => void }) {
  const [a, b] = [tracks[split.index], tracks[split.index + 1]];
  return (
    <div className="mt-3 border border-dashed border-accent bg-accent-soft px-3 py-2 text-sm">
      <div className="flex items-start gap-2">
        <Icon name="alert" className="mt-0.5 size-4 shrink-0 text-accent-ink" />
        <p className="min-w-0 flex-1 text-accent-ink">
          <span className="font-medium">{trackNumber(a)} → {trackNumber(b)}:</span>{" "}
          {split.reasons.length ? split.reasons.join("; ") : split.doubt}. Listen across it, and move the out or in point if it's wrong.
        </p>
        <Button variant="ghost" className="-my-1 h-7 shrink-0 text-xs" onClick={onDismiss}>Looks right</Button>
      </div>
    </div>
  );
}

// --- tracks and tags ----------------------------------------------------------------------------------

/** As the release numbers it (A1, B2…), else its place in the recording. */
function trackNumber(t: PlanTrack) {
  return t.position || t.number || t.index + 1;
}

function VsRelease({ diff }: { diff: number | null }) {
  if (diff === null) return <span className="text-faint">unknown</span>;
  const off = Math.abs(diff) > 6;
  return <span className={cx("tabular", off ? "font-medium text-accent-ink" : "text-mute")}>{signed(diff)} s</span>;
}

/** Whether the release's preview was found where the track is. In the Preview column the word "preview" goes
 * without saying; on a phone (no columns) it's said. */
function preview(t: PlanTrack, column = true) {
  const p = column ? "" : "Preview ";
  if (t.found_by_preview) return <span className="inline-flex items-center gap-1 text-ink"><Icon name="check" className="size-3.5" />{column ? "Matched" : "Preview matched"}</span>;
  if (t.has_preview) return <span className="text-accent-ink">{p}{column ? "Not found" : "not found"}</span>;
  return column ? "None" : "No preview";
}

type Column = [name: string, width: string, help: string, align?: "right" | "center"];

function columns(made: string | null, cleaning: boolean): Column[] {
  return [
    ["#", "2.25rem", "The track's position on the release, such as A1 or B2"],
    ["Track", "minmax(0,1fr)", ""],
    ["Starts", "4rem", "Where the track starts in the recording", "right"],
    ["Length", "4rem", "The track's length as it will be cut", "right"],
    ["vs release", "5rem", "How much longer (+) or shorter (−) the track as cut is than the release says. Orange means more than 6 s off: an in or out point may be in the wrong place.", "right"],
    ["Preview", "9rem", "Whether the release's 30-second preview was found in this part of the recording, which confirms it's the right track in the right place. None: the release has no preview for it."],
    ...(made ? [[made, "7rem", `Play the ${made === "File" ? "file" : made} as it was made, and its loudness (LUFS).`] as Column] : []),
    ...(cleaning ? [["Clean", "3rem", "Whether the cleanup is applied to this track. Untick tracks that sound better as they are.", "center"] as Column] : []),
    ["", "1rem", ""],
  ];
}

type TrimTo = number | null | "playhead";

/** Whether a track's artist is already in its release's album artist, so the heading says it: the same, or
 * one of the names in it ("Joe Koshin" in "Joe Koshin & A For Alpha"). A compilation's tracks, under
 * "Various", aren't. */
function creditedIn(artist: string, albumArtist: string) {
  const norm = (a: string) => a.trim().toLowerCase();
  const names = norm(albumArtist).split(/\s*(?:&|,|\+|\/|\bx\b|\band\b|\bwith\b|\bfeat\.?|\bft\.?|\bvs\.?)\s*/);
  return norm(artist) === norm(albumArtist) || names.includes(norm(artist));
}

function TrackList({ plan, editing, onEdit, editingRelease, onEditRelease, jobId, onCover, onSave, onPlay, onClean, loading, onTrim, mp3 }: {
  plan: Plan; editing: number | null; onEdit: (i: number | null) => void;
  editingRelease: string | null; onEditRelease: (id: string | null) => void; jobId: string; onCover: OnCover;
  onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => void;
  onPlay: (a: number, b: number) => void; onClean: (i: number) => void; loading: string | null;
  onTrim: (i: number, edge: Edge, t: TrimTo) => void; mp3: Mp3;
}) {
  const mp3s = plan.tracks.some((t) => t.file);
  const kinds = [...new Set(plan.tracks.flatMap((t) => (t.format ? [formatName(t.format)] : [])))];
  const cleaning = !!plan.settings.clean;
  const cols = columns(mp3s ? (kinds.length === 1 ? kinds[0] : "File") : null, cleaning);
  const grid = {
    className: "grid grid-cols-[2.25rem_minmax(0,1fr)_1rem] items-center gap-x-3 sm:grid-cols-(--cols)",
    style: { "--cols": cols.map((c) => c[1]).join(" ") } as React.CSSProperties,
  };
  const cell = (c: Column) => cx("hidden sm:block", c[3] === "right" && "text-right", c[3] === "center" && "text-center");
  return (
    <>
      {mp3.element}
      <div {...grid} className={cx(grid.className, "-mx-3 hidden border-b border-ink px-3 pb-2 text-[0.68rem] tracking-[0.12em] text-mute uppercase sm:grid")}>
        {cols.map(([name, , help, align]) => (
          <span key={name} className={cx(align === "right" && "text-right", align === "center" && "text-center", name === "Preview" && "pl-3")}>
            <Tip tip={help}>{name}</Tip>
          </span>
        ))}
      </div>
      <ul>
        {plan.tracks.map((t, i) => {
          const rel = plan.releases.find((r) => r.id === t.release);
          const sub = rel && !creditedIn(t.artist, rel.artist) ? t.artist : "";
          const open = editing === t.index;
          const toggle = () => onEdit(open ? null : t.index);
          // Each release's tracks come under its heading, where its details are edited: in recording order, so
          // a release whose tracks aren't together (rare) has a heading at each run of them.
          const heading = rel && (i === 0 || plan.tracks[i - 1].release !== t.release);
          return (
            <Fragment key={t.index}>
            {heading && (
              <ReleaseHeading plan={plan} release={rel} first={i === 0} open={editingRelease === rel.id}
                onToggle={() => onEditRelease(editingRelease === rel.id ? null : rel.id)} onSave={onSave}
                jobId={jobId} onCover={onCover} />
            )}
            {/* Open, the row and its panel are one grey block, the full width of the table. */}
            <li id={`track-${t.index}`} className={cx("-mx-3 scroll-mt-14 scroll-mb-20", !heading && i > 0 && "border-t border-dotted border-line-strong", open && "bg-ink/[0.04]")}>
              <div role="button" tabIndex={0} onClick={toggle} aria-expanded={open} aria-label={`Track ${trackNumber(t)}: ${t.title}`}
                onKeyDown={(e) => { if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggle(); } }}
                {...grid}
                className={cx(grid.className, "cursor-pointer px-3 py-2 text-left text-sm focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-accent",
                  !open && "hover:bg-ink/[0.04]")}>
                <span className="tabular text-mute">{trackNumber(t)}</span>
                <span className="min-w-0">
                  <span className="flex min-w-0 items-center gap-2">
                    <span className="truncate font-medium">{t.title}</span>
                    {sub && <span className="truncate text-mute">{sub}</span>}
                    {t.edited.length > 0 && <span className="shrink-0 border border-dashed border-line-strong px-1 text-[0.65rem] text-mute">edited</span>}
                    {t.checks.length > 0 && (
                      <span className="shrink-0 text-accent-ink" title={t.checks.join("\n")} aria-label="Something to check">
                        <Icon name="alert" className="size-3.5" />
                      </span>
                    )}
                  </span>
                  <span className="mt-0.5 block text-xs text-mute sm:hidden">{t.length_text} · <VsRelease diff={t.vs_release} /> · {preview(t, false)}</span>
                </span>
                <span className={cx(cell(cols[2]), "tabular text-mute")}>{clock(t.starts_at)}</span>
                <span className={cx(cell(cols[3]), "tabular")}>{t.length_text}</span>
                <span className={cell(cols[4])}><VsRelease diff={t.vs_release} /></span>
                <span className="hidden min-w-0 truncate pl-3 whitespace-nowrap text-mute sm:block"
                  title={t.found_by_preview ? "The release's preview was found here" : t.has_preview ? "The release's preview wasn't found here" : "The release has no preview for this track"}>{preview(t)}</span>
                {mp3s && (
                  <span className="hidden min-w-0 items-center gap-2 sm:flex">
                    {t.file && (
                      <>
                        <button type="button" aria-label={`${mp3.playing === t.file ? "Pause" : "Play"} ${formatName(t.format!)}`}
                          onClick={(e) => { e.stopPropagation(); mp3.toggle(t.file!); }}
                          className={cx("grid size-6 shrink-0 place-items-center border border-ink",
                            mp3.playing === t.file ? "bg-ink text-paper" : "hover:bg-ink hover:text-paper")}>
                          <Icon name={mp3.playing === t.file ? "pause" : "play"} className="size-3" />
                        </button>
                        <span className="tabular min-w-0 truncate text-xs text-mute"
                          title={t.lufs !== null ? `${num(t.lufs)} LUFS · ${num(t.true_peak ?? 0)} dBTP true peak` : undefined}>
                          {mp3.playing === t.file ? clock(mp3.at) : t.lufs !== null ? `${num(t.lufs)} LUFS` : ""}
                        </span>
                      </>
                    )}
                  </span>
                )}
                {cleaning && (
                  <span className="hidden justify-center sm:flex">
                    <input type="checkbox" className="check" checked={cleansTrack(plan, t.index)}
                      aria-label={`Clean “${t.title}”`}
                      onClick={(e) => e.stopPropagation()} onChange={() => onClean(t.index)} />
                  </span>
                )}
                <Icon name="back" className={cx("size-3.5 justify-self-end text-mute transition-transform", open ? "rotate-90" : "-rotate-90")} />
              </div>
              {open && <TrackEditor track={t} onSave={onSave} onPlay={onPlay} loading={loading} onTrim={onTrim} onClose={() => onEdit(null)} />}
            </li>
            </Fragment>
          );
        })}
      </ul>
    </>
  );
}

export function Field({ label, value, onCommit, className }: {
  label: string; value: string; onCommit: (v: string) => void; className?: string;
}) {
  const [v, setV] = useState(value);
  useEffect(() => setV(value), [value]);
  return (
    <label className={cx("block", className)}>
      <span className="text-[0.68rem] tracking-[0.15em] text-mute uppercase">{label}</span>
      <input value={v} onChange={(e) => setV(e.target.value)}
        onBlur={() => v.trim() !== value && onCommit(v.trim())}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          if (e.key === "Escape") { setV(value); (e.target as HTMLInputElement).blur(); }
        }}
        className="mt-1 h-8 w-full border border-line-strong bg-panel px-2.5 text-sm hover:border-ink focus:border-ink focus:outline-1 focus:outline-offset-0 focus:outline-ink" />
    </label>
  );
}

function EdgeControl({ label, at, set, onPlayhead, onAuto }: {
  label: string; at: number; set: boolean; onPlayhead: () => void; onAuto: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="flex h-7 items-stretch border border-ink">
        <span className="grid w-9 place-items-center border-r border-ink text-[0.65rem] tracking-[0.15em] text-mute uppercase">{label}</span>
        <span className="tabular grid w-20 place-items-center text-sm font-medium">{clock(at, 2)}</span>
      </span>
      <span className={cx("w-24 text-xs", set ? "text-ink" : "text-faint")}>{set ? "set by hand" : "auto-detected"}</span>
      <Button variant="ghost" className="h-7 text-xs" onClick={onPlayhead}>Set to playhead</Button>
      {set && <Button variant="ghost" className="h-7 text-xs" onClick={onAuto}>Revert to auto-detected point</Button>}
    </div>
  );
}

function TrackEditor({ track, onSave, onPlay, loading, onTrim, onClose }: {
  track: PlanTrack; onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => void;
  onPlay: (a: number, b: number) => void; loading: string | null;
  onTrim: (i: number, edge: Edge, t: TrimTo) => void; onClose: () => void;
}) {
  const s = track.clean_stats;
  return (
    <div className="border-t border-dotted border-line-strong px-3 pt-4 pb-4">
      {track.checks.length > 0 && (
        <ul className="mb-4 space-y-1 text-sm text-accent-ink">
          {track.checks.map((c) => (
            <li key={c} className="flex gap-2"><Icon name="alert" className="mt-0.5 size-3.5 shrink-0" />{c}</li>
          ))}
        </ul>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Title" value={track.title} onCommit={(v) => onSave(track.index, { title: v }, { title: track.edited.includes("title") ? track.title : "" })} />
        <Field label="Artist" value={track.artist} onCommit={(v) => onSave(track.index, { artist: v }, { artist: track.edited.includes("artist") ? track.artist : "" })} />
      </div>
      <div className="mt-4 space-y-2 border-t border-dotted border-line-strong pt-4">
        <EdgeControl label="In" at={track.starts_at} set={track.start_set}
          onPlayhead={() => onTrim(track.index, "start", "playhead")} onAuto={() => onTrim(track.index, "start", null)} />
        <EdgeControl label="Out" at={track.ends_at} set={track.end_set}
          onPlayhead={() => onTrim(track.index, "end", "playhead")} onAuto={() => onTrim(track.index, "end", null)} />
        <p className="text-xs text-mute">
          Or drag the IN and OUT flags on the waveform, or press I or O to set the in or out point at the playhead.
          Anything outside them is left out of the file.
        </p>
      </div>
      {(track.file || s) && (
        <dl className="mt-4 grid grid-cols-[5rem_1fr] gap-x-3 gap-y-1 border-t border-dotted border-line-strong pt-4 text-xs">
          {track.file && track.lufs !== null && (
            <>
              <dt className="tracking-[0.12em] text-mute uppercase">{formatName(track.format!)}</dt>
              <dd className="tabular">
                {num(track.lufs)} LUFS · {num(track.true_peak ?? 0)} dBTP true peak{track.gain !== null && ` · gain ${signed(track.gain)} dB`}
                {track.cap_hit && <span className="text-accent-ink"> · reached the limiting cap</span>}
              </dd>
            </>
          )}
          {s && (
            <>
              <dt className="tracking-[0.12em] text-mute uppercase">Cleanup</dt>
              <dd className="tabular">
                {Math.round(s.repairs_per_min)} repairs a minute · {Math.round(s.on_hits_pct)}% on drum hits · 8–16 kHz {signed(s.hf_change_db)} dB
              </dd>
            </>
          )}
        </dl>
      )}
      <div className="mt-4 flex flex-wrap items-center gap-2">
        <Button variant="secondary" className="h-8 text-xs" onClick={() => onPlay(track.starts_at, track.starts_at + 8)}>
          <Icon name="play" className="size-3" /> Start
        </Button>
        <Button variant="secondary" className="h-8 text-xs" onClick={() => onPlay(track.ends_at - 8, track.ends_at)}>
          <Icon name="play" className="size-3" /> End
        </Button>
        <span className="tabular text-xs text-mute">{clock(track.starts_at, 2)} – {clock(track.ends_at, 2)}</span>
        {loading && (
          <span className="ml-2 inline-flex items-center gap-2 text-sm font-medium text-accent-ink" role="status">
            <Spinner /> {loading}
          </span>
        )}
        <Button variant="ghost" className="ml-auto h-8 text-xs" onClick={onClose}>Done</Button>
      </div>
    </div>
  );
}

/** A release's heading over its tracks: its cover, what it is, and how many of its tracks were recorded.
 * "Edit release info" opens its cover, album, album artist, year and genre (the only place they're edited). */
function ReleaseHeading({ plan, release, first, open, onToggle, onSave, jobId, onCover }: {
  plan: Plan; release: PlanRelease; first: boolean; open: boolean; onToggle: () => void;
  onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => void;
  jobId: string; onCover: OnCover;
}) {
  const n = plan.releases.indexOf(release);
  const recorded = plan.tracks.filter((t) => t.release === release.id).length;
  const count = release.total > recorded ? `${recorded} of ${release.total} tracks recorded` : `${recorded} track${recorded === 1 ? "" : "s"}`;
  return (
    <li id={`release-${n}`} className={cx("-mx-3 scroll-mt-14 scroll-mb-20", !first && "mt-5 border-t border-ink", open && "bg-ink/[0.04]")}>
      <div className="flex items-center gap-3 px-3 py-2.5">
        <Cover url={release.art_url} className="size-9" />
        <div className="min-w-0 flex-1">
          <div className="truncate text-sm font-medium">{release.artist} – {release.album}</div>
          <div className="truncate text-xs text-mute">{[labelName(release.label), release.year, release.genre, count].filter(Boolean).join(" · ")}</div>
        </div>
        <SourceLink release={release} className="hidden sm:inline-flex" />
        <Button variant="ghost" className="h-7 text-xs" aria-expanded={open} onClick={onToggle}>{open ? "Done" : "Edit release info"}</Button>
      </div>
      {open && <div className="border-t border-dotted border-line-strong px-3 pt-4 pb-4"><ReleaseFields plan={plan} release={release} onSave={onSave} jobId={jobId} onCover={onCover} bare /></div>}
    </li>
  );
}

/** The label's name without the copyright line it can come with (Apple Music gives "℗ 2025 Neptune Discs"). */
function labelName(label: string | null) {
  const name = label?.replace(/^\s*(?:[℗©]|\([PC]\))\s*(?:\d{4}(?:\s*[-–]\s*\d{4})?\s+)?/i, "").trim();
  return name && !/^\d{4}$/.test(name) ? name : null;   // only a year: nothing to show
}

type OnCover = (release: string, cover: string | null, before: string | null) => void;

/** A release's cover, album, album artist, year and genre: the tags saved through its first track. */
export function ReleaseFields({ plan, release, onSave, jobId, onCover, bare = false }: {
  plan: Plan; release: PlanRelease; onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => void;
  jobId: string; onCover: OnCover;
  bare?: boolean;   // without its own box: in the tracks table
}) {
  const first = plan.tracks.find((t) => t.release === release.id);
  if (!first) return null;
  const save = (key: string, before: string) => (v: string) => onSave(first.index, { [key]: v }, { [key]: before });
  return (
    <div className={cx("flex flex-col gap-4 sm:flex-row", !bare && "border border-dashed border-line-strong bg-panel p-4")}>
      <ReleaseCover jobId={jobId} release={release} onCover={onCover} />
      <div className="grid flex-1 content-start gap-3 sm:grid-cols-4">
        <Field label="Album" value={release.album} onCommit={save("album", release.album)} />
        <Field label="Album artist" value={release.artist} onCommit={save("album_artist", release.artist)} />
        <Field label="Year" value={release.year} onCommit={save("year", release.year)} />
        <Field label="Genre" value={release.genre} onCommit={save("genre", release.genre)} />
      </div>
    </div>
  );
}

/** The cover a release's files are tagged with, shown whole, with its size. Another is chosen with the file
 * dialog or by dropping an image on it: a JPEG or PNG is tagged as it is (not cropped or resized); another image
 * (an iPhone's HEIC, a WebP…) is made into one by the server. */
function ReleaseCover({ jobId, release, onCover }: { jobId: string; release: PlanRelease; onCover: OnCover }) {
  const [over, setOver] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [size, setSize] = useState<{ url: string; w: number; h: number } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const url = release.art_full_url;

  const take = async (files: FileList | null | undefined) => {
    const file = files?.[0];
    if (!file) {
      setError("Drop the image file itself, from the Finder.");
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const { name } = await api.keepCover(jobId, file);
      if (name !== release.cover) onCover(release.id, name, release.cover);
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(false);
    }
  };
  const holdsFiles = (e: React.DragEvent) => e.dataTransfer.types.includes("Files");

  return (
    <div className="w-full shrink-0 sm:w-44">
      <span className="text-[0.68rem] tracking-[0.15em] text-mute uppercase">Cover</span>
      <div data-testid="cover-drop"
        onDragOver={(e) => { if (holdsFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; setOver(true); } }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => { e.preventDefault(); setOver(false); take(e.dataTransfer.files); }}
        className={cx("relative mt-1 grid aspect-square w-44 max-w-full place-items-center border bg-panel",
          over ? "border-dashed border-accent" : "border-ink")}>
        {url
          ? <img key={url} src={url} alt={`The cover of ${release.album || release.artist}`}
              onLoad={(e) => setSize({ url, w: e.currentTarget.naturalWidth, h: e.currentTarget.naturalHeight })}
              className="max-h-full max-w-full object-contain" />
          : <Disc bare className="size-3/5" />}
        {(over || busy) && (
          <span className="absolute inset-0 grid place-items-center bg-panel/85 text-xs text-ink">
            {busy ? <span>Adding<Spinner /></span> : "Drop to use"}
          </span>
        )}
      </div>
      {/* Its size; and, for one chosen here, Revert: back to the cover the release came with (if any). */}
      <div className="mt-1 flex h-5 items-center justify-between gap-2 text-xs text-mute">
        <span className="tabular truncate">{!url ? "None yet" : size?.url === url ? `${size.w} × ${size.h}` : ""}</span>
        {release.cover && (
          <button type="button" className={cx(BRACKETED, "shrink-0")} disabled={busy}
            title="Go back to the cover the release came with (from where its tracklist came from, or none)"
            onClick={() => onCover(release.id, null, release.cover)}><Brackets>Revert</Brackets></button>
        )}
      </div>
      <div className="mt-2">
        <Button className="h-7 px-2 text-xs" disabled={busy} onClick={() => input.current?.click()}>Choose an image…</Button>
      </div>
      <input ref={input} type="file" accept="image/*,.heic,.heif,.avif,.webp" hidden aria-label="Choose a cover image"
        onChange={(e) => { take(e.target.files); e.target.value = ""; }} />
      {error && <p className="mt-2 text-xs text-accent-ink">{error}</p>}
    </div>
  );
}

/** Where the release's details came from. `className` sets its display too (such as "hidden sm:inline-flex"). */
export function SourceLink({ release, className = "inline-flex" }: { release: PlanRelease; className?: string }) {
  if (!release.source_url) return null;
  return (
    <a href={release.source_url} target="_blank" rel="noreferrer noopener"
      className={cx("items-center gap-1 text-xs text-mute underline decoration-dotted underline-offset-4 hover:text-ink", className)}>
      {sourceName(release.source, release.source_url)} <Icon name="external" className="size-3.5" />
    </a>
  );
}

/** For rips of several releases: each one, with its tags to edit. A single release is edited in the header. */
export function sourceName(source: string, url: string) {
  if (source === "apple") return "Apple Music";
  if (url.includes("discogs.com")) return "Discogs";
  if (url.includes("bandcamp.com")) return "Bandcamp";
  try {
    return new URL(url).hostname.replace(/^www\./, "");
  } catch {
    return "Source";
  }
}

export function Notes({ plan }: { plan: Plan }) {
  if (!plan.notes.length) return null;
  return (
    <details className="group mt-8 border border-dashed border-line-strong bg-panel">
      <summary className="flex cursor-pointer list-none items-center gap-2 px-3 py-2 text-xs tracking-[0.2em] text-mute uppercase hover:text-ink">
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
  ["J / K", "Previous or next track change"],
  ["← / →", "Nudge the selected in or out point 10 ms (⇧ 100 ms)"],
  ["I / O", "Set the track's in or out point at the playhead"],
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
        <button type="button" onClick={onClose} aria-label="Close the shortcuts" title="Close (Esc)"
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
