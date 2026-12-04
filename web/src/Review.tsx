// Review: the recording as a waveform with the splits on it, the things to check, and the tags, all
// editable before any MP3 is made. Every change is saved straight away and can be undone with ⌘Z.

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, problem, type Job, type Peaks, type Plan, type PlanEdit, type PlanTrack, type Split, type Variant } from "./api";
import { CleanupPanel, cleanupKey, type Spot } from "./Cleanup";
import { player, usePlayer } from "./player";
import { Button, Callout, Cover, Icon, Section, Spinner, cx, signed } from "./ui";
import { Waveform, clock, type Edge, type View } from "./Waveform";

const SPAN = 20;   // seconds shown around a split

export function Review({ job, plan, onPlan }: { job: Job; plan: Plan; onPlan: (p: Plan) => void }) {
  const [peaks, setPeaks] = useState<Peaks | null>(null);
  const [view, setView] = useState<View | null>(null);
  const [selected, setSelected] = useState<number | null>(null);
  const [dragTimes, setDragTimes] = useState<Record<number, number>>({});
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<number | null>(null);
  const history = useRef<PlanEdit[]>([]);
  const nudge = useRef<{ split: number; from: number; timer: number } | null>(null);
  const playerState = usePlayer();
  const [help, setHelp] = useState(false);
  const [variant, setVariant] = useState<Variant>("original");
  const [spots, setSpots] = useState<Spot[]>([]);
  const [marks, setMarks] = useState<number[] | null>(null);
  const version = cleanupKey(plan);

  const splits = useMemo(() => plan.tracks.flatMap((t) => (t.split_after ? [t.split_after] : [])), [plan]);
  const split = (i: number | null) => splits.find((s) => s.index === i) ?? null;
  const timeOf = (s: Split) => dragTimes[s.index] ?? s.time;

  useEffect(() => {
    api.peaks(job.id).then(setPeaks).catch((e) => setError(problem(e)));
    api.spots(job.id).then(setSpots).catch(() => {});
    return () => player.stop();
  }, [job.id]);

  // With nothing to clean there's only the original to hear.
  useEffect(() => {
    if (!plan.settings.clean && variant !== "original") setVariant("original");
  }, [plan.settings.clean, variant]);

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

  // Changing what to hear, or the settings, carries on from the same moment.
  const lastKey = useRef(`${variant}|${version}`);
  useEffect(() => {
    const key = `${variant}|${version}`;
    if (key === lastKey.current) return;
    lastKey.current = key;
    if (player.state.playing) {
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

  const edit = useCallback(async (body: PlanEdit, undo?: PlanEdit) => {
    setSaving(true);
    setError(null);
    try {
      onPlan(await api.edit(job.id, body));
      if (undo) history.current.push(undo);
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setSaving(false);
    }
  }, [job.id, onPlan]);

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
  const listenAcross = (s: Split) => playRange(timeOf(s) - 5, timeOf(s) + 5);
  const playFrom = (t: number) => playRange(t, t + 30);

  const undo = async () => {
    const last = history.current.pop();
    if (!last) return;
    await edit(last);   // with no inverse, so undoing doesn't add to the history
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
        if (playerState.playing) player.pause();
        else {
          const last = player.lastPosition;
          const inView = view && last > view.t0 && last < view.t1;
          playFrom(inView ? last : view?.t0 ?? 0);
        }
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
  return (
    <>
      <ToCheck plan={plan} splits={splits}
        onShow={(sp) => { select(sp.index); setView(around(sp.time, SPAN, plan.duration)); showWaveform(); }}
        onShowEnd={(t) => {
          // The last 15 s of the track and the start of the next, with the split after it selected to move.
          if (t.split_after) setSelected(t.split_after.index);
          setView({ t0: Math.max(0, t.ends_at - 15), t1: Math.min(plan.duration, t.ends_at + 5) });
          showWaveform();
        }}
        onDismiss={(text) => edit({ dismiss: [text] })} />

      <section ref={waveformBox} className="mt-8 scroll-mt-6 rounded-2xl p-4 ring-1 ring-zinc-200 sm:p-5 dark:ring-zinc-800">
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
          <div className="flex h-[418px] items-center justify-center text-zinc-400">{error ? <span className="text-sm">{error}</span> : <Spinner />}</div>
        )}
        <div className="mt-3 flex items-center gap-2">
          <Button variant="secondary" className="w-24" aria-label={playerState.playing ? "Pause" : "Play"}
            onClick={() => (playerState.playing ? player.pause() : playFrom(view && player.lastPosition > view.t0 && player.lastPosition < view.t1 ? player.lastPosition : view?.t0 ?? 0))}>
            <Icon name={playerState.playing ? "pause" : "play"} className="size-3.5" />
            {playerState.playing ? "Pause" : "Play"}
          </Button>
          {view && (
            <>
              <Button variant="ghost" aria-label="Zoom out" className="px-2.5"
                onClick={() => setView(around((view.t0 + view.t1) / 2, Math.min(plan.duration, (view.t1 - view.t0) * 2), plan.duration))}>−</Button>
              <Button variant="ghost" aria-label="Zoom in" className="px-2.5"
                onClick={() => setView(around((view.t0 + view.t1) / 2, Math.max(2, (view.t1 - view.t0) / 2), plan.duration))}>+</Button>
            </>
          )}
          <span className="ml-auto text-xs text-zinc-500">
            {saving ? "Saving…" : history.current.length ? "Saved · ⌘Z undoes" : "Drag a split to move it · click to listen"}
          </span>
          <button type="button" onClick={() => setHelp((h) => !h)} aria-expanded={help} aria-label="Keyboard shortcuts"
            className="hidden size-6 items-center justify-center rounded-md text-xs text-zinc-500 ring-1 ring-zinc-200 hover:text-zinc-900 sm:flex dark:ring-zinc-800 dark:hover:text-zinc-100">?</button>
        </div>
        {help && <Shortcuts />}
        {error && peaks && <p className="mt-3 text-sm text-red-600 dark:text-red-400">{error}</p>}
        {s && <SplitPanel split={s} time={timeOf(s)} plan={plan} onNudge={nudgeSplit}
          onListen={() => listenAcross(s)} onMove={(t) => moveSplit(s.index, t)}
          onDismiss={() => s.doubt && edit({ dismiss: [s.doubt] })} />}
        <CleanupPanel plan={plan} variant={variant} onVariant={setVariant} onEdit={(body) => edit(body)}
          spots={spots} clicks={marks ? marks.length : null}
          onSpot={(sp) => { setView({ t0: sp.start, t1: sp.end }); playRange(sp.start, sp.end); }} />
      </section>

      <Section title="Tracks">
        <TrackList plan={plan} editing={editing} onEdit={setEditing}
          onSave={(i, tags, before) => edit({ tags: { [i]: tags } }, { tags: { [i]: before } })}
          onPlay={(a, b) => {
            // Zoom to what's playing (and a little either side, to see the cut) so the playhead can be followed.
            setView({ t0: Math.max(0, a - 2), t1: Math.min(plan.duration, b + 2) });
            const near = splits.find((sp) => timeOf(sp) >= a - 2 && timeOf(sp) <= b + 2);   // the cut in view
            if (near) setSelected(near.index);
            showWaveform();
            playRange(a, b);
          }}
          loading={playerState.loading ? loadingText(variant) : null}
          onTrim={(i, edge, t) => (t === "playhead" ? trimAtPlayhead(edge, i) : setTrim(i, edge, t))} />
      </Section>
      <Releases plan={plan} onSave={(i, tags, before) => edit({ tags: { [i]: tags } }, { tags: { [i]: before } })} />
      <Notes plan={plan} />
    </>
  );
}

/** What's being waited for before a stretch plays: the cleaned and removed versions are made on the spot. */
function loadingText(variant: Variant) {
  return variant === "original" ? "Loading the audio…" : variant === "cleaned" ? "Cleaning this stretch…" : "Working out what's removed…";
}

function round3(t: number) {
  return Math.round(t * 1000) / 1000;
}

function around(t: number, span: number, duration: number): View {
  span = Math.min(span, duration);
  const t0 = Math.min(Math.max(0, t - span / 2), duration - span);
  return { t0, t1: t0 + span };
}

function trackName(plan: Plan, i: number) {
  return `“${plan.tracks[i]?.title ?? "?"}”`;
}

// --- things to check --------------------------------------------------------------------------------

function ToCheck({ plan, splits, onShow, onShowEnd, onDismiss }: {
  plan: Plan; splits: Split[]; onShow: (s: Split) => void; onShowEnd: (t: PlanTrack) => void; onDismiss: (text: string) => void;
}) {
  const items = [...plan.uncertain, ...plan.warnings];
  if (!items.length) {
    return (
      <p className="mt-10 flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-400">
        <Icon name="check" className="size-4 text-emerald-600" />
        Every track was found, every split had a clear gap, and nothing looks cut off.
      </p>
    );
  }
  return (
    <div className="mt-10">
      <Callout title={`${items.length} thing${items.length === 1 ? "" : "s"} to check`}>
        <ul className="space-y-2">
          {items.map((w) => {
            const sp = splits.find((s) => s.doubt === w);
            const tr = plan.tracks.find((t) => t.cut_off === w);
            return (
              <li key={w} className="flex items-start gap-3">
                <span className="min-w-0 flex-1">
                  {tr && <span className="tabular mr-2 rounded bg-amber-100 px-1.5 py-0.5 text-xs font-medium dark:bg-amber-900/60">Track {trackNumber(tr)}</span>}
                  {w}
                </span>
                {sp && <button type="button" className="shrink-0 font-medium underline underline-offset-2" onClick={() => onShow(sp)}>Show</button>}
                {tr && <button type="button" className="shrink-0 font-medium underline underline-offset-2" onClick={() => onShowEnd(tr)}>Show ending</button>}
                <button type="button" className="shrink-0 opacity-70 hover:opacity-100" onClick={() => onDismiss(w)}>
                  {sp ? "Looks right" : "Checked"}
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

function SplitPanel({ split, time, plan, onNudge, onListen, onMove, onDismiss }: {
  split: Split; time: number; plan: Plan; onNudge: (d: number) => void; onListen: () => void;
  onMove: (t: number) => void; onDismiss: () => void;
}) {
  return (
    <div className="mt-5 border-t border-zinc-100 pt-5 dark:border-zinc-800/70">
      <div className="flex flex-wrap items-center gap-x-6 gap-y-3">
        <div className="min-w-0">
          <div className="text-xs text-zinc-500">Split between {trackName(plan, split.index)} and {trackName(plan, split.index + 1)}</div>
          <div className="tabular mt-0.5 text-2xl font-medium tracking-tight">{clock(time, 2)}</div>
        </div>
        <div className="flex items-center gap-0.5" role="group" aria-label="Nudge the split, in seconds">
          {[-0.1, -0.01, 0.01, 0.1].map((d) => (
            <Button key={d} variant="ghost" className="tabular h-8 px-2 text-xs" onClick={() => onNudge(d)}
              aria-label={`${d > 0 ? "Later" : "Earlier"} by ${Math.round(Math.abs(d * 1000))} ms`}
              title={`${d > 0 ? "Later" : "Earlier"} by ${Math.round(Math.abs(d * 1000))} ms (${Math.abs(d) > 0.05 ? "⇧" : ""}${d > 0 ? "→" : "←"})`}>
              {signed(d, Math.abs(d) < 0.05 ? 2 : 1)}
            </Button>
          ))}
        </div>
        <Button variant="secondary" className="ml-auto" onClick={onListen}>
          <Icon name="play" className="size-3" /> Listen across
        </Button>
      </div>
      {split.flagged && (
        <div className="mt-4 rounded-lg bg-amber-50 p-3 text-sm text-amber-900 dark:bg-amber-950/40 dark:text-amber-100">
          <p>{split.reasons.length ? split.reasons.join("; ") : split.doubt}.</p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            {split.candidates.length > 0 && <span className="text-xs opacity-80">Other quiet points:</span>}
            {split.candidates.map((c) => (
              <button key={c} type="button" onClick={() => onMove(c)}
                className="tabular rounded-md bg-white px-2 py-1 text-xs ring-1 ring-amber-200 hover:ring-amber-400 dark:bg-amber-950 dark:ring-amber-800">
                {clock(c, 2)}
              </button>
            ))}
            <Button variant="ghost" className="ml-auto h-7 text-xs" onClick={onDismiss}>Looks right</Button>
          </div>
        </div>
      )}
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

// Number, title and artist, then (from sm up) start, length, vs release and checked, then the expand arrow.
const TRACK_GRID = "grid grid-cols-[2.25rem_1fr_auto] items-start gap-x-3 sm:grid-cols-[2.25rem_1fr_4rem_4rem_5rem_7rem_1rem]";

const TRACK_COLUMNS: [name: string, help: string, right: boolean][] = [
  ["#", "The track's position on the release, such as A1 or B2", false],
  ["Track", "", false],
  ["Starts", "Where the track starts in the recording", true],
  ["Length", "The track's length as it will be cut", true],
  ["vs release", "How much longer (+) or shorter (−) the track as cut is than the release says. Amber means more than 6 s off: a split may be in the wrong place.", true],
  ["Checked", "Whether the release's 30-second preview was found in this part of the recording, which confirms it's the right track in the right place.", false],
];

type TrimTo = number | null | "playhead";

function TrackList({ plan, editing, onEdit, onSave, onPlay, loading, onTrim }: {
  plan: Plan; editing: number | null; onEdit: (i: number | null) => void;
  onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => void;
  onPlay: (a: number, b: number) => void; loading: string | null;
  onTrim: (i: number, edge: Edge, t: TrimTo) => void;
}) {
  const multi = plan.releases.length > 1;
  return (
    <>
    <p className="mb-3 text-sm text-zinc-500">Click a track to correct its title or artist, or to hear how it starts and ends.</p>
    <div className={cx(TRACK_GRID, "hidden border-b border-zinc-200 pb-2 text-xs text-zinc-500 sm:grid dark:border-zinc-800")}>
      {TRACK_COLUMNS.map(([name, help, right]) => (
        <span key={name} title={help} className={cx(right && "text-right", name === "Checked" && "pl-3",
          help && "cursor-help underline decoration-zinc-300 decoration-dotted underline-offset-4 dark:decoration-zinc-600")}>{name}</span>
      ))}
      <span />
    </div>
    <ul className="divide-y divide-zinc-100 dark:divide-zinc-800/70">
      {plan.tracks.map((t) => (
        <li key={t.index}>
          <button type="button" onClick={() => onEdit(editing === t.index ? null : t.index)}
            className={cx(TRACK_GRID, "-mx-3 w-[calc(100%+1.5rem)] cursor-pointer rounded-lg px-3 py-3 text-left text-sm hover:bg-zinc-50 dark:hover:bg-zinc-900/60")}
            title={editing === t.index ? "Close" : "Correct the title or artist, or hear how it starts and ends"}
            aria-expanded={editing === t.index}>
            <span className="text-zinc-500">{trackNumber(t)}</span>
            <span className="min-w-0">
              <span className="block truncate font-medium">{t.title}{t.edited.length > 0 && <span className="ml-1.5 text-xs font-normal text-zinc-400">edited</span>}{(t.start_set || t.end_set) && <span className="ml-1.5 text-xs font-normal text-emerald-700 dark:text-emerald-400">trimmed</span>}</span>
              <span className="block truncate text-zinc-500">{t.artist}{multi ? ` · ${plan.releases.find((r) => r.id === t.release)?.album}` : ""}</span>
              <span className="mt-0.5 block text-xs text-zinc-500 sm:hidden">{t.length_text} · <VsRelease diff={t.vs_release} /> · {checked(t)}</span>
            </span>
            <span className="tabular hidden text-right text-zinc-500 sm:block">{clock(t.starts_at)}</span>
            <span className="tabular hidden text-right sm:block">{t.length_text}</span>
            <span className="hidden text-right sm:block"><VsRelease diff={t.vs_release} /></span>
            <span className="hidden pl-3 whitespace-nowrap text-zinc-500 sm:block">{checked(t)}</span>
            <Icon name="back" className={cx("size-3.5 self-center text-zinc-400 transition-transform", editing === t.index ? "rotate-90" : "-rotate-90")} />
          </button>
          {editing === t.index && <TrackEditor track={t} onSave={onSave} onPlay={onPlay} loading={loading} onTrim={onTrim} onClose={() => onEdit(null)} />}
        </li>
      ))}
      {plan.unrecorded.length > 0 && (
        <li className="pt-3 text-sm text-zinc-500">Not recorded: {plan.unrecorded.map((u) => u.split(": ").slice(1).join(": ")).join("; ")}</li>
      )}
    </ul>
    </>
  );
}

function Field({ label, value, onCommit, className }: {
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
  return (
    <div className="mb-3 rounded-xl bg-zinc-50 p-4 dark:bg-zinc-900/60">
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

function Releases({ plan, onSave }: {
  plan: Plan; onSave: (i: number, tags: Record<string, string>, before: Record<string, string>) => void;
}) {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Section title={plan.releases.length > 1 ? "Releases" : "Release"}>
      <div className="space-y-4">
        {plan.releases.map((r) => {
          const first = plan.tracks.find((t) => t.release === r.id);
          const save = (key: string, before: string) => (v: string) => first && onSave(first.index, { [key]: v }, { [key]: before });
          return (
            <div key={r.id}>
              <div className="flex items-center gap-4">
                <Cover url={r.art_url} className="size-12" />
                <div className="min-w-0 flex-1 text-sm">
                  <div className="truncate font-medium">{r.artist} – {r.album}</div>
                  <div className="truncate text-zinc-500">{[r.label, r.year, r.genre, r.total ? `${r.total} tracks` : ""].filter(Boolean).join(" · ")}</div>
                </div>
                {r.source_url && (
                  <a href={r.source_url} target="_blank" rel="noreferrer noopener"
                    className="hidden items-center gap-1 text-sm text-zinc-500 hover:text-zinc-900 sm:inline-flex dark:hover:text-zinc-100">
                    {sourceName(r.source, r.source_url)} <Icon name="external" className="size-3.5" />
                  </a>
                )}
                <Button variant="ghost" className="h-8 text-xs" onClick={() => setOpen(open === r.id ? null : r.id)}>
                  {open === r.id ? "Done" : "Edit"}
                </Button>
              </div>
              {open === r.id && first && (
                <div className="mt-3 grid gap-3 rounded-xl bg-zinc-50 p-4 sm:grid-cols-2 dark:bg-zinc-900/60">
                  <Field label="Album" value={r.album} onCommit={save("album", r.album)} />
                  <Field label="Album artist" value={r.artist} onCommit={save("album_artist", r.artist)} />
                  <Field label="Year" value={r.year} onCommit={save("year", r.year)} />
                  <Field label="Genre" value={r.genre} onCommit={save("genre", r.genre)} />
                </div>
              )}
            </div>
          );
        })}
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
  if (!plan.notes.length && !plan.cleanup.length) return null;
  return (
    <Section title="Notes">
      <ul className="space-y-1.5 text-sm text-zinc-600 dark:text-zinc-400">
        {plan.cleanup.length > 0 && <li>Cleanup: {plan.cleanup.join(" · ")}</li>}
        {plan.notes.map((n, i) => <li key={i}>{n}</li>)}
      </ul>
    </Section>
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
