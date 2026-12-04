// Review: the recording as a waveform with the splits on it, the things to check, the cleanup and EQ, and
// the tracks, all editable before (and after) the MP3s are made. Every change is saved straight away and
// can be undone with ⌘Z.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, problem, type CheckKind, type Job, type Peaks, type Plan, type PlanCheck, type PlanEdit, type PlanRelease, type PlanTrack, type Split, type Variant } from "./api";
import { CleanupPanel, cleanupKey, cleansTrack, toggleCleaned } from "./Cleanup";
import { EqPanel } from "./Eq";
import { player, usePlayer } from "./player";
import { Button, Callout, Cover, Icon, Section, Segmented, Spinner, Tip, cx, num, signed } from "./ui";
import { Waveform, clock, type Edge, type View } from "./Waveform";

const SPAN = 20;   // seconds shown around a split

/** Saving edits to the plan, with ⌘Z to undo them. The rip page holds it, so the header's release fields
 * share the undo history with the rest. */
export function usePlanEdits(jobId: string, onPlan: (p: Plan) => void) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const history = useRef<PlanEdit[]>([]);

  const edit = useCallback(async (body: PlanEdit, undo?: PlanEdit) => {
    setSaving(true);
    setError(null);
    try {
      onPlan(await api.edit(jobId, body));
      if (undo) history.current.push(undo);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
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

  /** After the plan is replaced wholesale (going back to what the MP3s were made with): nothing to undo. */
  const forget = useCallback(() => { history.current = []; }, []);

  return { edit, undo, saveTags, forget, saving, error, setError, canUndo: history.current.length > 0 };
}
export type PlanEditor = ReturnType<typeof usePlanEdits>;

export function Review({ job, plan, editor }: { job: Job; plan: Plan; editor: PlanEditor }) {
  const { edit, undo, saving, error, setError } = editor;
  const [peaks, setPeaks] = useState<Peaks | null>(null);
  const [view, setView] = useState<View | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [dragTimes, setDragTimes] = useState<Record<number, number>>({});
  const [editing, setEditing] = useState<number | null>(null);
  const nudge = useRef<{ split: number; from: number; timer: number } | null>(null);
  const playerState = usePlayer();
  const [help, setHelp] = useState(false);
  const [variant, setVariant] = useState<Variant>("original");
  const [marks, setMarks] = useState<number[] | null>(null);
  const mp3 = useMp3(job.id);
  const version = cleanupKey(plan);

  const splits = useMemo(() => plan.tracks.flatMap((t) => (t.split_after ? [t.split_after] : [])), [plan]);
  const split = (i: number | null) => splits.find((s) => s.index === i) ?? null;
  const timeOf = (s: Split) => dragTimes[s.index] ?? s.time;

  useEffect(() => {
    api.peaks(job.id).then(setPeaks).catch((e) => setError(problem(e)));
    return () => player.stop();
  }, [job.id, setError]);

  // One thing plays at a time: the recording (with the cleanup and EQ as set) or an MP3 as made.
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
  }, [job.id, view?.t0, view?.t1, version]); // eslint-disable-line react-hooks/exhaustive-deps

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

  // Start on the first split that needs checking (or the first split).
  useEffect(() => {
    if (view) return;
    const first = splits.find((s) => s.flagged) ?? splits[0];
    if (first) {
      setSelected(first.index);
      setView(around(first.time, SPAN, plan.duration));
    } else if (plan.tracks[0]) {
      setView({ t0: Math.max(0, plan.tracks[0].starts_at - 2), t1: Math.min(plan.duration, plan.tracks[0].starts_at + 60) });
    }
  }, [splits, plan, view]);

  const moveSplit = useCallback(async (i: number, t: number, from?: number) => {
    const s = split(i);
    if (!s) return;
    setDragTimes((d) => ({ ...d, [i]: t }));
    await edit({ splits: { [i]: round3(t) } }, { splits: { [i]: round3(from ?? s.time) } });
    setDragTimes((d) => {
      const n = { ...d };
      delete n[i];
      return n;
    });
  }, [edit, splits]); // eslint-disable-line react-hooks/exhaustive-deps

  /** Set where track i starts or ends (recording time), or null for the automatic point. Undoable. */
  const setTrim = (i: number, edge: Edge, t: number | null) => {
    const tr = plan.tracks[i];
    const before = edge === "start" ? (tr.start_set ? tr.starts_at : null) : (tr.end_set ? tr.ends_at : null);
    edit({ trims: { [i]: { [edge]: t === null ? null : round3(t) } } }, { trims: { [i]: { [edge]: before } } });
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

  const select = (i: number) => {
    setSelected(i);
    const s = split(i);
    if (s && view) {
      const t = timeOf(s);
      if (t < view.t0 + 1 || t > view.t1 - 1) setView(around(t, view.t1 - view.t0, plan.duration));
    }
  };

  const nudgeSplit = (delta: number) => {
    const s = split(selected);
    if (!s) return;
    const t = timeOf(s) + delta;
    const n = nudge.current;
    if (n) clearTimeout(n.timer);
    const from = n && n.split === s.index ? n.from : s.time;
    setDragTimes((d) => ({ ...d, [s.index]: t }));
    nudge.current = {
      split: s.index, from,
      timer: window.setTimeout(() => { nudge.current = null; moveSplit(s.index, t, from); }, 500),
    };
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

  const showSplit = (sp: Split) => {
    select(sp.index);
    setView(around(sp.time, SPAN, plan.duration));
    showWaveform();
  };
  const showEnding = (t: PlanTrack) => {
    // The last 15 s of the track and the start of the next, with the split after it selected to move.
    if (t.split_after) setSelected(t.split_after.index);
    setView({ t0: Math.max(0, t.ends_at - 15), t1: Math.min(plan.duration, t.ends_at + 5) });
    showWaveform();
  };
  const openTrack = (i: number) => {
    setEditing(i);
    setTimeout(() => document.getElementById(`track-${i}`)?.scrollIntoView({ behavior: "smooth", block: "nearest" }), 0);
  };

  // Keyboard: space plays, J/K go between splits, arrows nudge the selected split, ⌘Z undoes.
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
        if (!splits.length) return;
        const at = splits.findIndex((s) => s.index === selected);
        const next = splits[Math.min(splits.length - 1, Math.max(0, at + (e.key === "k" ? 1 : -1)))];
        select(next.index);
        setView(around(next.time, view ? view.t1 - view.t0 : SPAN, plan.duration));
      } else if ((e.key === "i" || e.key === "o") && !e.metaKey && !e.ctrlKey) {
        trimAtPlayhead(e.key === "i" ? "start" : "end");
      } else if ((e.key === "ArrowLeft" || e.key === "ArrowRight") && selected !== null) {
        e.preventDefault();
        nudgeSplit((e.key === "ArrowLeft" ? -1 : 1) * (e.shiftKey ? 0.1 : 0.01));
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  const s = split(selected);
  const cleaning = !!plan.settings.clean;
  const noCleanup = cleaning ? undefined : "Turn on a cleanup step to hear what it takes out";
  const nothingToHear = cleaning || eq ? undefined : "Turn on a cleanup step or the EQ to hear the difference";
  return (
    <>
      <ToCheck plan={plan} splits={splits} onShow={showSplit} onShowEnd={showEnding} onTrack={openTrack}
        onDismiss={(texts) => edit({ dismiss: texts })} />

      <section ref={waveformBox} className="mt-6 scroll-mt-6 rounded-2xl p-4 ring-1 ring-zinc-200 sm:p-5 dark:ring-zinc-800">
        {peaks && view ? (
          <Waveform peaks={peaks} duration={plan.duration} tracks={plan.tracks} view={view} selected={selected}
            dragTimes={dragTimes} onView={setView} onSelect={select}
            onDrag={(i, t) => setDragTimes((d) => {
              const n = { ...d };
              if (t === null) delete n[i]; else n[i] = t;
              return n;
            })}
            onMove={(i, t) => moveSplit(i, t)} onSeek={playFrom} marks={marks ?? undefined}
            onTrim={(i, edge, t) => setTrim(i, edge, t)}
            busy={playerState.loading ? loadingText(variant) : null} />
        ) : (
          <div className="flex h-[322px] items-center justify-center text-zinc-400">{error ? <span className="text-sm">{error}</span> : <Spinner />}</div>
        )}

        {/* Transport: play and zoom, what to hear, and the selected split. */}
        <div className="mt-3 flex flex-wrap items-center gap-x-3 gap-y-2">
          <Button variant="secondary" className="w-24" aria-label={playerState.playing ? "Pause" : "Play"} onClick={playOrPause}>
            <Icon name={playerState.playing ? "pause" : "play"} className="size-3.5" />
            {playerState.playing ? "Pause" : "Play"}
          </Button>
          <Timecode tracks={plan.tracks} />
          {view && (
            <div className="flex">
              <Button variant="ghost" aria-label="Zoom out" className="px-2.5"
                onClick={() => setView(around((view.t0 + view.t1) / 2, Math.min(plan.duration, (view.t1 - view.t0) * 2), plan.duration))}>−</Button>
              <Button variant="ghost" aria-label="Zoom in" className="px-2.5"
                onClick={() => setView(around((view.t0 + view.t1) / 2, Math.max(2, (view.t1 - view.t0) / 2), plan.duration))}>+</Button>
            </div>
          )}
          <Segmented small label="What to hear" value={variant} onChange={setVariant}
            options={[{ value: "original", label: "Original", hint: variantHint("original", cleaning) },
              { value: "cleaned", label: "Cleaned", hint: variantHint("cleaned", cleaning), disabled: nothingToHear },
              { value: "removed", label: "Removed", hint: variantHint("removed", cleaning), disabled: noCleanup }]} />
          {marks !== null && cleaning && (
            <span className={cx("tabular text-xs", marks.length ? "text-red-600 dark:text-red-400" : "text-zinc-500")}
              title="Clicks the cleanup would repair in view, marked in red">
              {marks.length} click{marks.length === 1 ? "" : "s"}
            </span>
          )}
          <span className="ml-auto text-xs text-zinc-500">
            {saving ? "Saving…" : editor.canUndo ? "Saved · ⌘Z undoes" : "Drag a split to move it · click to listen"}
          </span>
          <button type="button" onClick={() => setHelp((h) => !h)} aria-expanded={help} aria-label="Keyboard shortcuts"
            className="hidden size-6 items-center justify-center rounded-md text-xs text-zinc-500 ring-1 ring-zinc-200 hover:text-zinc-900 sm:flex dark:ring-zinc-800 dark:hover:text-zinc-100">?</button>
        </div>
        {help && <Shortcuts />}
        {error && peaks && <p className="mt-3 text-sm text-red-600 dark:text-red-400">{error}</p>}
        {s?.flagged && <FlaggedSplit split={s} onMove={(t) => moveSplit(s.index, t)}
          onDismiss={() => s.doubt && edit({ dismiss: [s.doubt] })} />}

        <div className="mt-4 grid gap-x-10 gap-y-6 border-t border-zinc-100 pt-4 lg:grid-cols-2 dark:border-zinc-800/70">
          <CleanupPanel plan={plan} onEdit={(body) => edit(body)} />
          <EqPanel eq={eq} live={variant === "cleaned"} onChange={(next) => edit({ eq: next }, { eq })}
            onListen={() => setVariant("cleaned")} />
        </div>
      </section>

      <Section title="Tracks" aside={
        <span className="flex items-center gap-4 text-xs text-zinc-500">
          <span className="hidden sm:inline">Click a track to correct it, or set where it starts and ends</span>
          {plan.tracks.some((t) => t.file) && (
            <Button variant="ghost" className="h-7 gap-1.5 text-xs" title={`Open ${plan.out_dir}`}
              onClick={() => api.reveal(job.id).catch((e) => setError(problem(e)))}>
              <Icon name="folder" className="size-3.5" />Show in Finder
            </Button>
          )}
        </span>
      }>
        <TrackList plan={plan} editing={editing} onEdit={setEditing} onSave={editor.saveTags} mp3={mp3}
          onPlay={(a, b) => {
            // Zoom to what's playing (and a little either side, to see the cut) so the playhead can be followed.
            setView({ t0: Math.max(0, a - 2), t1: Math.min(plan.duration, b + 2) });
            const near = splits.find((sp) => timeOf(sp) >= a - 2 && timeOf(sp) <= b + 2);   // the cut in view
            if (near) setSelected(near.index);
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
      {plan.releases.length > 1 && <Releases plan={plan} onSave={editor.saveTags} />}
      <Notes plan={plan} />
    </>
  );
}

/** Where the playhead is: in the whole recording, and in the track there, from its in point (as in its
 * MP3). Before a track's in point it counts down to it; past its out point it runs on, greyed. */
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
    <div className={cx("tabular flex items-baseline gap-3 text-sm", at === null && "text-zinc-400")}>
      <span title="Where the playhead is in the whole recording" className="w-[4.5rem]">{clock(t, 2)}</span>
      {track && at !== null && (
        <span title={`Where the playhead is in track ${trackNumber(track)}, “${track.title}”, from its in point, as in its MP3`
          + (outside ? ". It's outside the track now: before its in point or after its out point." : "")}
          className={cx("flex items-baseline gap-1.5", outside && at !== null && "text-zinc-400")}>
          <span className="text-xs text-zinc-500">{trackNumber(track)}</span>
          <span className="w-[4.5rem]">{inTrack < 0 ? "−" : ""}{clock(Math.abs(inTrack), 2)}</span>
        </span>
      )}
    </div>
  );
}

/** What's being waited for before a stretch plays: the cleaned and removed versions are made on the spot. */
function loadingText(variant: Variant) {
  return variant === "original" ? "Loading the audio…" : variant === "cleaned" ? "Cleaning this stretch…" : "Working out what's removed…";
}

function variantHint(variant: Variant, cleaning: boolean) {
  if (variant === "removed") return "Only what the cleanup takes out: you should hear clicks and hiss, not drums.";
  if (variant === "cleaned") return "As the MP3 will sound, with the cleanup and the EQ.";
  return cleaning ? "The recording as it is, without the cleanup or the EQ, at the MP3's level."
    : "The recording, without the EQ, at the MP3's level.";
}

function round3(t: number) {
  return Math.round(t * 1000) / 1000;
}

function around(t: number, span: number, duration: number): View {
  span = Math.min(span, duration);
  const t0 = Math.min(Math.max(0, t - span / 2), duration - span);
  return { t0, t1: t0 + span };
}

// --- MP3s as made -----------------------------------------------------------------------------------

/** Playing the MP3s as made, from the track list. */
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
const KINDS: Record<CheckKind, [string, string, string?]> = {
  split: ["Uncertain split", "Uncertain splits", "There was no clear silence between these tracks, so the split may be in the wrong place. Show it, listen across it, and move it if it's wrong."],
  cut_off: ["May be cut off", "May be cut off", "The track runs right up to the split without fading out: it may be cut off, or run into the next one. Show its ending to check."],
  not_found: ["Not found by its preview", "Not found by their previews", "The release's 30-second preview wasn't found in this part of the recording: it may be the wrong track, or somewhere else."],
  preview: ["No preview to check", "No previews to check", "The release has no preview audio for these, so it isn't confirmed they're the right tracks in the right order."],
  tracklist: ["Not on the release", "Not on the release", "Not in the tracklist found for the release, so it gets no track number. Check the release, or the title."],
  screenshot: ["Cut off in the screenshot", "Cut off in the screenshot", "The screenshot cuts off some text, so a title or album may be incomplete. Check the tags."],
  limit_cap: ["Hit the limiting cap", "Hit the limiting cap", "Reaching the target loudness needed more limiting than the cap allows, so these are a little quieter than the target. Fine to leave; raise the cap under Loudness to make them louder."],
  loudness: ["Loudness", "Loudness"],
  cleanup: ["Cleanup", "Cleanup", "The cleanup did something unusual here: listen to it."],
  release: ["Release", "Release"],
  art: ["Cover art", "Cover art"],
  other: ["Other", "Other"],
};

function ToCheck({ plan, splits, onShow, onShowEnd, onTrack, onDismiss }: {
  plan: Plan; splits: Split[]; onShow: (s: Split) => void; onShowEnd: (t: PlanTrack) => void;
  onTrack: (i: number) => void; onDismiss: (texts: string[]) => void;
}) {
  const [open, setOpen] = useState<CheckKind | null>(null);
  const groups = (Object.keys(KINDS) as CheckKind[])
    .map((kind) => ({ kind, checks: plan.checks.filter((c) => c.kind === kind) }))
    .filter((g) => g.checks.length);
  if (!groups.length) {
    return (
      <p className="mt-6 flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-400">
        <Icon name="check" className="size-4 text-emerald-600" />
        Every track was found, every split had a clear gap, and nothing looks cut off.
      </p>
    );
  }
  const n = plan.checks.length;
  const chip = (c: PlanCheck) => {
    const t = c.track !== null ? plan.tracks[c.track] : undefined;
    if (!t) return null;
    const sp = c.kind === "split" ? splits.find((x) => x.index === c.track) : undefined;
    const next = plan.tracks[t.index + 1];
    const go = sp ? () => onShow(sp) : c.kind === "cut_off" ? () => onShowEnd(t) : () => onTrack(t.index);
    return (
      <button key={c.text} type="button" onClick={go} title={`${c.text}\n\n${sp ? "Show it on the waveform" : c.kind === "cut_off" ? "Show its ending" : "Open the track"}`}
        className="tabular inline-flex max-w-56 items-center gap-1 rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium hover:bg-amber-200 dark:bg-amber-900/60 dark:hover:bg-amber-900">
        {sp && next ? `${trackNumber(t)} → ${trackNumber(next)}` : <><span>{trackNumber(t)}</span><span className="truncate font-normal">{t.title}</span></>}
      </button>
    );
  };
  return (
    <div className="mt-6">
      <Callout title={`${n} thing${n === 1 ? "" : "s"} to check`}>
        <ul className="space-y-2">
          {groups.map(({ kind, checks }) => {
            const [one, many, tip] = KINDS[kind];
            const tracked = checks.filter((c) => c.track !== null);
            const loose = checks.filter((c) => c.track === null);
            const details = open === kind || (checks.length === 1 && tracked.length === 1);
            return (
              <li key={kind} className="grid gap-x-3 gap-y-1 sm:grid-cols-[13rem_1fr_auto]">
                <Tip tip={tip} className="font-medium">{checks.length > 1 ? `${many} (${checks.length})` : one}</Tip>
                <div className="min-w-0">
                  {tracked.length > 0 && (
                    <div className="flex flex-wrap items-center gap-1.5">
                      {tracked.map(chip)}
                      {tracked.length > 1 && (
                        <button type="button" className="text-xs underline underline-offset-2 opacity-70 hover:opacity-100"
                          onClick={() => setOpen(open === kind ? null : kind)}>{open === kind ? "Less" : "Details"}</button>
                      )}
                    </div>
                  )}
                  {details && tracked.map((c) => <p key={c.text} className="mt-1 opacity-80">{c.text}</p>)}
                  {loose.map((c) => <p key={c.text} className={cx(tracked.length > 0 && "mt-1")}>{c.text}</p>)}
                </div>
                <button type="button" className="self-start justify-self-start text-sm opacity-70 hover:opacity-100 sm:justify-self-end"
                  onClick={() => onDismiss(checks.map((c) => c.text))}
                  title={checks.length > 1 ? "Take all of these off the list" : "Take this off the list"}>
                  {kind === "split" ? "Looks right" : "Checked"}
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

function FlaggedSplit({ split, onMove, onDismiss }: { split: Split; onMove: (t: number) => void; onDismiss: () => void }) {
  return (
    <div className="mt-3 rounded-lg bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-100">
      <div className="flex flex-wrap items-center gap-2">
        <p className="mr-auto">{split.reasons.length ? split.reasons.join("; ") : split.doubt}.</p>
        {split.candidates.length > 0 && <span className="text-xs opacity-80">Other quiet points:</span>}
        {split.candidates.map((c) => (
          <button key={c} type="button" onClick={() => onMove(c)}
            className="tabular rounded-md bg-white px-2 py-1 text-xs ring-1 ring-amber-200 hover:ring-amber-400 dark:bg-amber-950 dark:ring-amber-800">
            {clock(c, 2)}
          </button>
        ))}
        <Button variant="ghost" className="h-7 text-xs" onClick={onDismiss}>Looks right</Button>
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
  if (diff === null) return <span className="text-zinc-400">unknown</span>;
  const off = Math.abs(diff) > 6;
  return <span className={cx("tabular", off ? "font-medium text-amber-700 dark:text-amber-400" : "text-zinc-500")}>{signed(diff)} s</span>;
}

function checked(t: PlanTrack) {
  if (t.found_by_preview) return <span className="inline-flex items-center gap-1"><Icon name="check" className="size-3.5 text-emerald-600" />By preview</span>;
  if (t.has_preview) return <span className="text-amber-700 dark:text-amber-400">Preview not found</span>;
  return "No preview";
}

type Column = [name: string, width: string, help: string, align?: "right" | "center"];

function columns(mp3s: boolean, cleaning: boolean): Column[] {
  return [
    ["#", "2.25rem", "The track's position on the release, such as A1 or B2"],
    ["Track", "minmax(0,1fr)", ""],
    ["Starts", "4rem", "Where the track starts in the recording", "right"],
    ["Length", "4rem", "The track's length as it will be cut", "right"],
    ["vs release", "5rem", "How much longer (+) or shorter (−) the track as cut is than the release says. Amber means more than 6 s off: a split may be in the wrong place.", "right"],
    ["Checked", "9rem", "Whether the release's 30-second preview was found in this part of the recording, which confirms it's the right track in the right place."],
    ...(mp3s ? [["MP3", "7rem", "Play the MP3 as it was made, and its loudness (LUFS)."] as Column] : []),
    ...(cleaning ? [["Clean", "3rem", "Whether the cleanup is applied to this track. Untick tracks that sound better as they are.", "center"] as Column] : []),
    ["", "1rem", ""],
  ];
}

type TrimTo = number | null | "playhead";

function TrackList({ plan, editing, onEdit, onSave, onPlay, onClean, loading, onTrim, mp3 }: {
  plan: Plan; editing: number | null; onEdit: (i: number | null) => void;
  onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => void;
  onPlay: (a: number, b: number) => void; onClean: (i: number) => void; loading: string | null;
  onTrim: (i: number, edge: Edge, t: TrimTo) => void; mp3: Mp3;
}) {
  const multi = plan.releases.length > 1;
  const mp3s = plan.tracks.some((t) => t.file);
  const cleaning = !!plan.settings.clean;
  const cols = columns(mp3s, cleaning);
  const grid = {
    className: "grid grid-cols-[2.25rem_minmax(0,1fr)_1rem] items-center gap-x-3 sm:grid-cols-(--cols)",
    style: { "--cols": cols.map((c) => c[1]).join(" ") } as React.CSSProperties,
  };
  const cell = (c: Column) => cx("hidden sm:block", c[3] === "right" && "text-right", c[3] === "center" && "text-center");
  return (
    <>
      {mp3.element}
      <div {...grid} className={cx(grid.className, "hidden border-b border-zinc-200 pb-2 text-xs text-zinc-500 sm:grid dark:border-zinc-800")}>
        {cols.map(([name, , help, align]) => (
          <span key={name} className={cx(align === "right" && "text-right", align === "center" && "text-center", name === "Checked" && "pl-3")}>
            <Tip tip={help}>{name}</Tip>
          </span>
        ))}
      </div>
      <ul className="divide-y divide-zinc-100 dark:divide-zinc-800/70">
        {plan.tracks.map((t) => {
          const rel = plan.releases.find((r) => r.id === t.release);
          const sub = [t.artist !== rel?.artist ? t.artist : "", multi ? rel?.album : ""].filter(Boolean).join(" · ");
          const open = editing === t.index;
          const toggle = () => onEdit(open ? null : t.index);
          return (
            <li key={t.index} id={`track-${t.index}`} className="scroll-mt-6">
              <div role="button" tabIndex={0} onClick={toggle} aria-expanded={open} aria-label={`Track ${trackNumber(t)}: ${t.title}`}
                onKeyDown={(e) => { if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); toggle(); } }}
                title={open ? "Close" : "Correct the title or artist, or set where it starts and ends"}
                {...grid}
                className={cx(grid.className, "-mx-3 w-[calc(100%+1.5rem)] cursor-pointer rounded-lg px-3 py-2 text-left text-sm hover:bg-zinc-50 focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none dark:hover:bg-zinc-900/60")}>
                <span className="text-zinc-500">{trackNumber(t)}</span>
                <span className="min-w-0">
                  <span className="flex min-w-0 items-center gap-2">
                    <span className="truncate font-medium">{t.title}</span>
                    {sub && <span className="truncate text-zinc-500">{sub}</span>}
                    {t.edited.length > 0 && <span className="shrink-0 text-xs text-zinc-400">edited</span>}
                    {(t.start_set || t.end_set) && <span className="shrink-0 text-xs text-emerald-700 dark:text-emerald-400">trimmed</span>}
                    {t.checks.length > 0 && (
                      <span className="shrink-0 text-amber-600 dark:text-amber-400" title={t.checks.join("\n")} aria-label="Something to check">
                        <Icon name="alert" className="size-3.5" />
                      </span>
                    )}
                  </span>
                  <span className="mt-0.5 block text-xs text-zinc-500 sm:hidden">{t.length_text} · <VsRelease diff={t.vs_release} /> · {checked(t)}</span>
                </span>
                <span className={cx(cell(cols[2]), "tabular text-zinc-500")}>{clock(t.starts_at)}</span>
                <span className={cx(cell(cols[3]), "tabular")}>{t.length_text}</span>
                <span className={cell(cols[4])}><VsRelease diff={t.vs_release} /></span>
                <span className="hidden min-w-0 truncate pl-3 whitespace-nowrap text-zinc-500 sm:block"
                  title={t.found_by_preview ? "Found by its preview" : t.has_preview ? "Preview not found" : "No preview"}>{checked(t)}</span>
                {mp3s && (
                  <span className="hidden min-w-0 items-center gap-2 sm:flex">
                    {t.file && (
                      <>
                        <button type="button" aria-label={mp3.playing === t.file ? "Pause MP3" : "Play MP3"}
                          onClick={(e) => { e.stopPropagation(); mp3.toggle(t.file!); }}
                          className="grid size-6 shrink-0 place-items-center rounded-full ring-1 ring-zinc-200 hover:bg-white dark:ring-zinc-700 dark:hover:bg-zinc-800">
                          <Icon name={mp3.playing === t.file ? "pause" : "play"} className="size-3" />
                        </button>
                        <span className="tabular min-w-0 truncate text-xs text-zinc-500"
                          title={t.lufs !== null ? `${num(t.lufs)} LUFS · ${num(t.true_peak ?? 0)} dBTP true peak` : undefined}>
                          {mp3.playing === t.file ? clock(mp3.at) : t.lufs !== null ? `${num(t.lufs)} LUFS` : ""}
                        </span>
                      </>
                    )}
                  </span>
                )}
                {cleaning && (
                  <span className="hidden justify-center sm:flex">
                    <input type="checkbox" className="accent-accent" checked={cleansTrack(plan, t.index)}
                      aria-label={`Clean “${t.title}”`}
                      onClick={(e) => e.stopPropagation()} onChange={() => onClean(t.index)} />
                  </span>
                )}
                <Icon name="back" className={cx("size-3.5 justify-self-end text-zinc-400 transition-transform", open ? "rotate-90" : "-rotate-90")} />
              </div>
              {open && <TrackEditor track={t} onSave={onSave} onPlay={onPlay} loading={loading} onTrim={onTrim} onClose={() => onEdit(null)} />}
            </li>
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
      <span className="text-xs text-zinc-500">{label}</span>
      <input value={v} onChange={(e) => setV(e.target.value)}
        onBlur={() => v.trim() !== value && onCommit(v.trim())}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          if (e.key === "Escape") { setV(value); (e.target as HTMLInputElement).blur(); }
        }}
        className="mt-1 h-9 w-full rounded-md bg-white px-2.5 text-sm ring-1 ring-zinc-200 focus:ring-2 focus:ring-accent focus:outline-none dark:bg-zinc-900 dark:ring-zinc-700" />
    </label>
  );
}

function EdgeControl({ label, at, set, onPlayhead, onAuto }: {
  label: string; at: number; set: boolean; onPlayhead: () => void; onAuto: () => void;
}) {
  return (
    <div className="flex flex-wrap items-center gap-2">
      <span className="w-8 text-xs text-zinc-500">{label}</span>
      <span className="tabular w-20 text-sm font-medium">{clock(at, 2)}</span>
      <span className={cx("w-24 text-xs", set ? "text-emerald-700 dark:text-emerald-400" : "text-zinc-400")}>{set ? "set by hand" : "automatic"}</span>
      <Button variant="secondary" className="h-7 text-xs" onClick={onPlayhead}>Set to playhead</Button>
      {set && <Button variant="ghost" className="h-7 text-xs" onClick={onAuto}>Automatic</Button>}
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
    <div className="mb-3 rounded-xl bg-zinc-50 p-4 dark:bg-zinc-900/60">
      {track.checks.length > 0 && (
        <ul className="mb-4 space-y-1 text-sm text-amber-800 dark:text-amber-300">
          {track.checks.map((c) => (
            <li key={c} className="flex gap-2"><Icon name="alert" className="mt-0.5 size-3.5 shrink-0" />{c}</li>
          ))}
        </ul>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Title" value={track.title} onCommit={(v) => onSave(track.index, { title: v }, { title: track.edited.includes("title") ? track.title : "" })} />
        <Field label="Artist" value={track.artist} onCommit={(v) => onSave(track.index, { artist: v }, { artist: track.edited.includes("artist") ? track.artist : "" })} />
      </div>
      <div className="mt-4 space-y-2 border-t border-zinc-200/70 pt-4 dark:border-zinc-800">
        <EdgeControl label="In" at={track.starts_at} set={track.start_set}
          onPlayhead={() => onTrim(track.index, "start", "playhead")} onAuto={() => onTrim(track.index, "start", null)} />
        <EdgeControl label="Out" at={track.ends_at} set={track.end_set}
          onPlayhead={() => onTrim(track.index, "end", "playhead")} onAuto={() => onTrim(track.index, "end", null)} />
        <p className="text-xs text-zinc-500">
          Or drag the green brackets on the waveform, or press I or O to set the in or out point at the playhead.
          Anything outside them is left out of the MP3.
        </p>
      </div>
      {(track.file || s) && (
        <dl className="mt-4 grid grid-cols-[5rem_1fr] gap-x-3 gap-y-1 border-t border-zinc-200/70 pt-4 text-xs dark:border-zinc-800">
          {track.file && track.lufs !== null && (
            <>
              <dt className="text-zinc-500">MP3</dt>
              <dd className="tabular">
                {num(track.lufs)} LUFS · {num(track.true_peak ?? 0)} dBTP true peak{track.gain !== null && ` · gain ${signed(track.gain)} dB`}
                {track.cap_hit && <span className="text-amber-700 dark:text-amber-400"> · reached the limiting cap</span>}
              </dd>
            </>
          )}
          {s && (
            <>
              <dt className="text-zinc-500">Cleanup</dt>
              <dd className="tabular">
                {Math.round(s.repairs_per_min)} repairs a minute · {Math.round(s.on_hits_pct)}% on drum hits · highs {signed(s.hf_change_db)} dB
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
        <span className="tabular text-xs text-zinc-500">{clock(track.starts_at, 2)} – {clock(track.ends_at, 2)}</span>
        {loading && (
          <span className="ml-2 inline-flex items-center gap-2 text-sm font-medium" role="status">
            <Spinner className="size-4 text-accent" /> {loading}
          </span>
        )}
        <Button variant="ghost" className="ml-auto h-8 text-xs" onClick={onClose}>Done</Button>
      </div>
    </div>
  );
}

/** A release's album, album artist, year and genre, saved through its first track. */
export function ReleaseFields({ plan, release, onSave }: {
  plan: Plan; release: PlanRelease; onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => void;
}) {
  const first = plan.tracks.find((t) => t.release === release.id);
  if (!first) return null;
  const save = (key: string, before: string) => (v: string) => onSave(first.index, { [key]: v }, { [key]: before });
  return (
    <div className="grid gap-3 rounded-xl bg-zinc-50 p-4 sm:grid-cols-4 dark:bg-zinc-900/60">
      <Field label="Album" value={release.album} onCommit={save("album", release.album)} />
      <Field label="Album artist" value={release.artist} onCommit={save("album_artist", release.artist)} />
      <Field label="Year" value={release.year} onCommit={save("year", release.year)} />
      <Field label="Genre" value={release.genre} onCommit={save("genre", release.genre)} />
    </div>
  );
}

export function SourceLink({ release, className }: { release: PlanRelease; className?: string }) {
  if (!release.source_url) return null;
  return (
    <a href={release.source_url} target="_blank" rel="noreferrer noopener"
      className={cx("inline-flex items-center gap-1 text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100", className)}>
      {sourceName(release.source, release.source_url)} <Icon name="external" className="size-3.5" />
    </a>
  );
}

/** For rips of several releases: each one, with its tags to edit. A single release is edited in the header. */
function Releases({ plan, onSave }: {
  plan: Plan; onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section title="Releases">
      <div className="space-y-4">
        {plan.releases.map((r) => (
          <div key={r.id}>
            <div className="flex items-center gap-4">
              <Cover url={r.art_url} className="size-12" />
              <div className="min-w-0 flex-1 text-sm">
                <div className="truncate font-medium">{r.artist} – {r.album}</div>
                <div className="truncate text-zinc-500">{[r.label, r.year, r.genre, r.total ? `${r.total} tracks` : ""].filter(Boolean).join(" · ")}</div>
              </div>
              <SourceLink release={r} className="hidden sm:inline-flex" />
              <Button variant="ghost" className="h-8 text-xs" onClick={() => setOpen(open === r.id ? null : r.id)}>
                {open === r.id ? "Done" : "Edit"}
              </Button>
            </div>
            {open === r.id && <div className="mt-3"><ReleaseFields plan={plan} release={r} onSave={onSave} /></div>}
          </div>
        ))}
      </div>
    </Section>
  );
}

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
    <details className="group mt-8">
      <summary className="inline-flex cursor-pointer list-none items-center gap-1.5 text-sm font-medium text-zinc-500 hover:text-zinc-900 dark:text-zinc-400 dark:hover:text-zinc-100">
        <Icon name="back" className="size-3.5 -rotate-180 transition-transform group-open:-rotate-90" />
        Notes ({plan.notes.length})
      </summary>
      <ul className="mt-3 space-y-1.5 text-sm text-zinc-600 dark:text-zinc-400">
        {plan.notes.map((n, i) => <li key={i}>{n}</li>)}
      </ul>
    </details>
  );
}


const SHORTCUTS: [string, string][] = [
  ["Space", "Play or pause"],
  ["J / K", "Previous or next split"],
  ["← / →", "Move the split 10 ms (⇧ for 100 ms)"],
  ["I / O", "Set the track's in or out point at the playhead"],
  ["⌘Z", "Undo the last change"],
  ["⌘ scroll", "Zoom the waveform"],
  ["?", "Show or hide these"],
];

function Shortcuts() {
  return (
    <dl className="mt-3 grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5 rounded-lg bg-zinc-50 p-3 text-xs sm:grid-cols-[auto_1fr_auto_1fr] dark:bg-zinc-900">
      {SHORTCUTS.map(([k, what]) => (
        <div key={k} className="contents">
          <dt><kbd className="rounded bg-white px-1.5 py-0.5 font-sans ring-1 ring-zinc-200 dark:bg-zinc-800 dark:ring-zinc-700">{k}</kbd></dt>
          <dd className="text-zinc-600 dark:text-zinc-400">{what}</dd>
        </div>
      ))}
    </dl>
  );
}
