// The review's tracks: a row for each, under its release's heading. The tick says whether it gets a file, and
// anything to check about it is written at its row's end. A row opens on what can be done about that, the track's
// tags, and its start and end; a heading, on the release's tags and cover.

import { Fragment, useContext, useEffect, useId, useState, type CSSProperties, type ReactNode } from "react";
import { api, type Plan, type PlanCheck, type PlanRelease, type PlanTrack } from "./api";
import { Cover } from "./Cover";
import { clock, duration, signed } from "./format";
import { CheckActions, KINDS, type Destination } from "./ReviewChecks";
import { Saves } from "./reviewSaves";
import { cleansTrack } from "./Cleanup";
import { joining, partNumber, splitsAt, type TrackCommand } from "./arranging";
import { edgeAt, edgeRange, runsInto, theEdge, type Edge, type EdgeRef } from "./edges";
import { inShort, said } from "./checks";
import { Key } from "./keys";
import { player } from "./player";
import { foundFrom } from "./splits";
import { usePlayhead } from "./playhead";
import { ReleaseCover, type OnCover } from "./ReleaseCover";
import { useMenu } from "./Menu";
import { artistsDiffer, headingOver, trackNumber, whichItems } from "./tracks";
import { BRACKETED, Brackets, Button, Checkbox, cx, help, Icon, RemoveButton, Spinner, Stepper, Switch, Tip } from "./ui";
import { clickCount, stretches } from "./clicks";
import { MOST_TRACKS } from "./unreleased";

/** What a change sends back: whether the rip took it (false: refused, and the page says why), or nothing. */
type Saved = Promise<boolean> | void;
type OnSave = (i: number, tags: Record<string, string>, before: Record<string, string>) => Saved;

/** What the page does for the tracks. */
export interface TrackActions {
  onOpen: (i: number | null) => void;
  onMake: (i: number, make: boolean) => void;
  onHear: (e: EdgeRef) => void;                               // go to a start or end, and play it
  onSelect: (e: EdgeRef) => void;                             // go to it
  onTrim: (i: number, edge: Edge, t: number | null) => Saved; // null: back where Leadertape had it
  onRevert?: (i: number) => void;                             // both of them (not while "Revert ID changes" is there)
  onClean: (i: number) => void;
  onSave: OnSave;
  onWhich: (i: number, track: number | null) => void;         // which of its release's tracks it is; null: none of them
  onCover: OnCover;
  onDismiss: (id: string) => void;
  onCommand: (c: TrackCommand) => void;                       // split it, join it with the next, or separate one again
  onSplitAtGap: (i: number, t: number) => void;               // split it where the page found a gap
  onEditRelease: (id: string | null) => void;
  onChangeRelease: (id: string | null) => void;               // null: "Cancel"
  onCount: (n: number | null) => void;                        // of a record that isn't released: another count of tracks to ID
  to: (c: PlanCheck) => Destination | null;                   // where a check takes you
}

/** After a field sends a change: `putBack` what the rip has in the field, if the change was refused. */
function putBackIfRefused(saved: Saved, putBack: () => void) {
  void saved?.then((ok) => { if (!ok) putBack(); });
}

/** A column of the tracks: its heading, what it means, and its width in the tracks' box: wide (from 630 px) and
 * narrow, where null leaves it out. */
interface Column {
  name: string;
  help?: string;
  wide: string;
  narrow: string | null;
  right?: boolean;
}
const WIDE = "hidden @2xl:block";
const MAKE_TIP = "Whether the track gets a file. Untick one to leave it out: it stays in the list, and the others keep their numbers.";
const MAKE_CELL = "flex w-16 shrink-0 items-center pl-4";       // the tick is beside the row's button, not in it

function columns(artists: boolean): Column[] {
  return [
    { name: "", wide: "28px", narrow: "28px" },
    { name: "Title", wide: "minmax(0,1.2fr)", narrow: "minmax(0,1.2fr)" },
    ...(artists ? [{ name: "Artist", wide: "minmax(0,1fr)", narrow: "minmax(0,1fr)" }] : []),
    { name: "Length", help: "The track's length as it will be cut", wide: "52px", narrow: "52px", right: true },
    { name: "Release", help: "The track's length on the release", wide: "56px", narrow: null, right: true },
    // The problem: whole where there's room, and without "than the release" beside an Artist column.
    { name: " ", wide: artists ? "136px" : "244px", narrow: "116px" },
    { name: "  ", wide: "16px", narrow: "16px" },
  ];
}

/** Another count of tracks, picked for a record that isn't released, and what ID tracks will do with it. */
interface Counting { count: number | null; box: ReactNode }

export function TrackList({ plan, checks, releaseChecks, open, editingRelease, changing, counting, jobId, playing, actions }: {
  plan: Plan; checks: Record<number, PlanCheck[]>; releaseChecks: Record<string, PlanCheck[]>;
  open: number | null; editingRelease: string | null; jobId: string;
  changing: { release: string; box: ReactNode } | null;       // the release another is being picked for, and picking it
  counting: Counting | null;
  playing: { edge: EdgeRef; loading: boolean } | null;        // the start or end last asked to be heard
  actions: TrackActions;
}) {
  const artists = artistsDiffer(plan);
  const cols = columns(artists);
  const widths = (w: (c: Column) => string | null) => cols.flatMap((c) => (w(c) ? [w(c)] : [])).join(" ");
  // The columns as the box has room for them (a container query on the box: the page's width says little, with the
  // sidebar and the inspector either side).
  const grid = {
    className: "grid min-w-0 flex-1 grid-cols-(--narrow) items-center gap-x-2 pr-4 @2xl:grid-cols-(--wide) @2xl:gap-x-3",
    style: { "--wide": widths((c) => c.wide), "--narrow": widths((c) => c.narrow) } as CSSProperties,
  };
  return (
    <>
      <div className="caps flex border-b border-ink py-1 text-mute">
        <span className={MAKE_CELL}><Tip tip={MAKE_TIP}>Make</Tip></span>
        <div {...grid}>
          {cols.map((c) => (
            <span key={c.name} className={cx("truncate", c.right && "text-right", !c.narrow && WIDE)}><Tip tip={c.help}>{c.name.trim()}</Tip></span>
          ))}
        </div>
      </div>
      <ul>
        {plan.tracks.map((t, i) => {
          const rel = plan.releases.find((r) => r.id === t.release);
          const isOpen = open === t.index;
          const mine = checks[t.index] ?? [];
          const toggle = () => actions.onOpen(isOpen ? null : t.index);
          // Each release's tracks come under its heading, where its details are edited: in recording order, so one whose
          // tracks aren't together is named again over each run of them.
          const heading = headingOver(plan.tracks, i);
          const problem = mine.length ? said(mine[0], plan.tracks) : "";
          return (
            <Fragment key={t.index}>
              {rel && heading === "again" && <ReleaseAgain release={rel} />}
              {rel && heading === "heading" && (
                <ReleaseHeading plan={plan} release={rel} first={i === 0} open={editingRelease === rel.id} jobId={jobId}
                  change={changing?.release === rel.id ? changing.box : null}
                  counting={counting} checks={releaseChecks[rel.id] ?? []} actions={actions} />
              )}
              <li id={`track-${t.index}`} className={cx("scroll-mt-4 scroll-mb-4", !heading && "border-t border-line")}>
                <div className={cx("flex text-sm", isOpen ? "bg-ink text-paper" : "hover:bg-hover", !isOpen && !t.make && "text-mute")}>
                  <span className={MAKE_CELL}>
                    <Checkbox label={`Make “${t.title}”`} checked={t.make} onInk={isOpen} onChange={(v) => actions.onMake(t.index, v)}
                      {...help(t.make ? "Untick to leave this track out: it gets no file" : "Left out, so it gets no file. Tick to make it")} />
                  </span>
                  <div role="button" tabIndex={0} onClick={toggle} aria-expanded={isOpen}
                    aria-label={`Track ${trackNumber(t)}: ${t.title}${problem && `. To check: ${problem}`}`}
                    onKeyDown={(e) => { if (e.target === e.currentTarget && (e.key === "Enter" || e.key === " ")) { e.preventDefault(); e.stopPropagation(); toggle(); } }}
                    {...grid}
                    className={cx(grid.className, "min-h-[31px] text-left focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-accent")}>
                    <span className={cx("tabular", isOpen ? "text-mute-on-ink" : "text-mute")}>{trackNumber(t)}</span>
                    <span className="flex min-w-0 items-center gap-2">
                      <span className={cx("truncate", isOpen ? "font-bold" : t.make && "font-medium")}>{t.title}</span>
                      {t.extra && <RowTag onInk={isOpen}>not on the release</RowTag>}
                      {t.edited.length > 0 && <RowTag onInk={isOpen}>edited</RowTag>}
                      {!t.make && <RowTag onInk={isOpen} dashed>left out</RowTag>}
                    </span>
                    {artists && <span className="truncate">{t.artist}</span>}
                    <span className="tabular text-right">{t.length_text}</span>
                    <span className={cx("tabular text-right", WIDE, isOpen ? "text-mute-on-ink" : "text-mute")}
                      {...help(t.vs_release === null && rel?.source !== "none" ? "The release doesn't say how long it is" : undefined, true)}>
                      {t.vs_release !== null ? clock(t.length - t.vs_release) : rel?.source !== "none" && "–"}
                    </span>
                    <Problem checks={mine} text={problem} short={artists} onInk={isOpen} />
                    <Icon name="chevron" className={cx("size-4", isOpen && "rotate-180")} />
                  </div>
                </div>
                {isOpen && <TrackEditor plan={plan} track={t} checks={mine} jobId={jobId} playing={playing} actions={actions} />}
              </li>
              {/* Those joined to it, whose sound its file has: still listed, so the release reads whole. */}
              {t.joined.map((p) => (
                <li key={p.id} {...help(`Part of ${trackNumber(t)}'s file. Open ${trackNumber(t)} to separate it again`)}
                  className="flex border-t border-line text-sm text-mute">
                  <span className={MAKE_CELL}><span className="grid w-4 place-items-center">–</span></span>
                  <div {...grid} className={cx(grid.className, "min-h-[31px]")}>
                    <span className="tabular">{partNumber(p)}</span>
                    <span className="flex min-w-0 items-center gap-2">
                      <span className="truncate">{p.title}</span>
                      <RowTag onInk={false}>{`in ${trackNumber(t)}`}</RowTag>
                    </span>
                    {artists && <span />}
                    <span className="tabular text-right">–</span>
                    <span className={cx("tabular text-right", WIDE)}>{p.length === null ? "–" : clock(p.length)}</span>
                  </div>
                </li>
              ))}
              {/* After the release's last track on the recording, those it has that aren't. */}
              {rel && !plan.tracks.slice(i + 1).some((u) => u.release === t.release) && rel.missing.map((m) => (
                <li key={`${rel.id}-${m.position}-${m.number}-${m.title}`} {...help("Not on the recording, so there's nothing to make")}
                  className="flex border-t border-line text-sm text-mute">
                  <span className={MAKE_CELL}><span className="grid w-4 place-items-center">–</span></span>
                  <div {...grid} className={cx(grid.className, "min-h-[31px]")}>
                    <span className="tabular">{m.position || m.number || ""}</span>
                    <span className="truncate">{m.title}</span>
                    {artists && <span className="truncate">{rel.artist}</span>}
                    <span className="tabular text-right">–</span>
                    <span className={cx("tabular text-right", WIDE)}>{m.length === null ? "–" : clock(m.length)}</span>
                    <span className="col-span-2 truncate">not on the recording</span>
                  </div>
                </li>
              ))}
            </Fragment>
          );
        })}
      </ul>
    </>
  );
}

function RowTag({ children, onInk, dashed = false }: { children: string; onInk: boolean; dashed?: boolean }) {
  return (
    <span className={cx("shrink-0 border border-faint px-1 text-scale", dashed && "border-dashed", onInk ? "text-mute-on-ink" : "text-mute")}>
      {children}
    </span>
  );
}

/** What there is to check about a track, at its row's end: the first thing, and how many more. */
function Problem({ checks, text, short, onInk }: { checks: PlanCheck[]; text: string; short: boolean; onInk: boolean }) {
  if (!checks.length) return <span />;
  const [first, than] = inShort(text);
  const more = checks.length - 1;
  return (
    <span className="flex min-w-0 items-center gap-2" {...help(checks.map((c) => c.text).join("\n"))}>
      <Icon name="alert" className={cx("size-4 shrink-0", onInk ? "text-accent-on-ink" : "text-accent-ink")} />
      <span className="truncate">{first}{!short && !more && <span className="hidden @2xl:inline">{than}</span>}</span>
      {more > 0 && <span className="shrink-0">+ {more} more</span>}
    </span>
  );
}

const INPUT = "h-control border border-ink bg-panel text-sm focus:bg-paper focus:outline-1 focus:outline-offset-0 focus:outline-ink";

function Field({ label, value, onCommit, className, inset }: {
  label: string; value: string; onCommit: (v: string) => Saved; className?: string;
  inset?: boolean;                                            // room at its end for a button
}) {
  const [v, setV] = useState(value);
  const saves = useContext(Saves);
  const [refused, setRefused] = useState(false);
  useEffect(() => setV(value), [value]);
  const commit = () => {
    setRefused(false);
    if (v.trim() !== value) void onCommit(v.trim())?.then((ok) => setRefused(!ok));
  };
  // Keep a refused title in the field to correct. Make can try it again without another keystroke.
  useEffect(() => {
    if (refused) return saves?.later(commit);
  }, [refused, saves, v, value, onCommit]);
  return (
    <label className={cx("block min-w-0", className)}>
      <span className="text-xs text-mute">{label}</span>
      <input value={v} onChange={(e) => setV(e.target.value)} onBlur={commit}
        onKeyDown={(e) => {
          if (e.key === "Enter") (e.target as HTMLInputElement).blur();
          if (e.key === "Escape") { setV(value); (e.target as HTMLInputElement).blur(); }
        }}
        className={cx(INPUT, "mt-1 w-full pl-2.5", inset ? "pr-9" : "pr-2.5")} />
    </label>
  );
}

/** A track's title: typed, or, for one that has another track's name, picked from its release's tracks with the arrow at the
 * field's end. That's the whole of which track it is: its title, artist and number, and the length it's checked against. */
function TitleField({ plan, track, onCommit, onWhich }: {
  plan: Plan; track: PlanTrack; onCommit: (title: string) => Saved; onWhich: (track: number | null) => void;
}) {
  const tracks = plan.releases.find((r) => r.id === track.release)?.tracks ?? [];
  const menu = useMenu("Which of the release's tracks it is", whichItems(tracks, track.release_track, onWhich));
  return (
    <div className="relative min-w-0">
      <Field label="Title" value={track.title} onCommit={onCommit} inset={tracks.length > 0} />
      {tracks.length > 0 && (
        <button {...menu.button} aria-label="Which of the release's tracks it is" {...help("Which of the release's tracks this is")}
          className="absolute right-px bottom-px grid h-[calc(var(--spacing-control)-2px)] w-8 place-items-center text-mute outline-none hover:text-ink focus-visible:text-ink focus-visible:outline-1 focus-visible:-outline-offset-3 focus-visible:outline-ink">
          <Icon name="chevron" className="size-4" />
        </button>
      )}
      {menu.element}
    </div>
  );
}

/** A track's start or end. It's typed as m:ss.mmm (or seconds) and set when the field is left, or set to where the
 * playhead is; heard with Play it. Beside its name, whether it was auto-detected or set by hand, when "Auto" puts it
 * back where Leadertape had it. The end of one that runs straight into the next has no time of its own: it says so, and
 * setting it sets that start. In the field, it's the one selected on the waveform, which the arrow keys move. */
function EdgeField({ plan, track, edge, playing, actions }: {
  plan: Plan; track: PlanTrack; edge: Edge; playing: { edge: EdgeRef; loading: boolean } | null; actions: TrackActions;
}) {
  const label = edge === "start" ? "Start" : "End";
  const at = edgeAt(track, edge), set = edge === "start" ? track.start_set : track.end_set;
  const into = edge === "end" ? runsInto(plan.tracks, track.index) : null, place = theEdge(plan.tracks, { track: track.index, edge });
  const shown = clock(at, 3);
  const [v, setV] = useState(shown);
  useEffect(() => setV(shown), [shown]);
  const id = useId();
  const head = usePlayhead(1);
  const [lo, hi] = edgeRange(plan.tracks, place.track, place.edge);
  const here = head !== null && head >= lo && head <= hi;
  const commit = () => {
    const m = v.trim().match(/^(?:(\d+):)?(\d+(?:\.\d*)?)$/);
    const t = m ? Number(m[1] ?? 0) * 60 + Number(m[2]) : NaN;
    if (Number.isFinite(t) && Math.abs(t - at) >= 0.0005) putBackIfRefused(actions.onTrim(track.index, edge, Math.min(Math.max(t, lo), hi)), () => setV(shown));
    else setV(shown);
  };
  const loading = playing?.loading && playing.edge.track === track.index && playing.edge.edge === edge;
  return (
    <div>
      <div className="flex h-5 items-baseline justify-between gap-2">
        <label htmlFor={id} className="text-xs text-mute">{label}</label>
        <span className="flex items-baseline gap-2 text-xs text-mute">
          {into ? <span {...help(`Moving it moves where ${trackNumber(into)} starts too`)}>Where {trackNumber(into)} starts</span>
            : set || edge === "end" || track.split === null ? <span>{set ? "Set by hand" : "Auto-detected"}</span>
            : <span {...help(`You set a split at ${duration(track.split)} while recording`, true)}>Auto-detected by your split</span>}
          {set && (
            <button type="button" className={BRACKETED} onClick={() => actions.onTrim(track.index, edge, null)}
              aria-label={`${label}: back to auto-detected`} {...help(`Back to where Leadertape put the ${edge}`)}>
              <Brackets>Auto</Brackets>
            </button>
          )}
        </span>
      </div>
      <div className="mt-1 flex items-center gap-2">
        <input id={id} value={v} onChange={(e) => setV(e.target.value)} onFocus={() => actions.onSelect({ track: track.index, edge })}
          onBlur={commit} spellCheck={false}
          onKeyDown={(e) => {
            if (e.key === "Enter") (e.target as HTMLInputElement).blur();
            if (e.key === "Escape") { setV(shown); (e.target as HTMLInputElement).blur(); }
          }}
          className={cx(INPUT, "tabular w-[90px] shrink-0 px-2")} />
        <button type="button" className={cx(BRACKETED, "shrink-0")} onClick={() => actions.onHear({ track: track.index, edge })}
          aria-label={`Play the ${edge}`} {...help(`Hear a couple of seconds either side of the ${edge}`)}>
          <Brackets>{loading ? <Spinner /> : <Icon name="play" className="size-3" />}Play it</Brackets>
        </button>
        <span className="relative ml-auto" {...help(here ? `Move the ${edge} to where the playhead is`
          : head === null ? `Play it first: this sets the ${edge} where the playhead is`
          : `The playhead isn't where ${trackNumber(track)} can ${edge}`)}>
          <Button className="tabular px-2.5!" disabled={!here} onClick={() => actions.onTrim(track.index, edge, head!)}
            aria-label={`Set the ${edge} to ${clock(head ?? 0, 1)}`}>
            Set to {clock(head ?? 0, 1)}
          </Button>
          <Key k={edge === "start" ? "I" : "O"} />
        </span>
      </div>
    </div>
  );
}

function TrackEditor({ plan, track, checks, jobId, playing, actions }: {
  plan: Plan; track: PlanTrack; checks: PlanCheck[]; jobId: string;
  playing: { edge: EdgeRef; loading: boolean } | null; actions: TrackActions;
}) {
  const i = track.index;
  const cleaning = !!plan.settings.clean;
  const was = (key: "title" | "artist") => (track.edited.includes(key) ? track[key] : "");
  return (
    <div className="bg-hover px-4 pt-3 pb-3 text-sm">
      {checks.length > 0 && (
        <ul className="mb-3 space-y-2">
          {checks.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-x-4 gap-y-1.5">
              <span className="flex min-w-0 flex-[1_1_16rem] items-start gap-2 font-bold">
                <Icon name="alert" className="mt-0.5 size-4 shrink-0 text-accent-ink" />
                <Tip tip={KINDS[c.kind][1]}>{said(c, plan.tracks)}</Tip>
              </span>
              <span className="ml-auto flex shrink-0 items-center gap-3">
                {c.kind === "cut_off" && track.gap !== null && (
                  <Button onClick={() => actions.onTrim(i, "end", track.gap)}
                    {...help("There's a gap in the music near where the release has the track end")}>
                    End it at the gap, {clock(track.gap)}
                  </Button>
                )}
                {c.kind === "cut_off" && track.gap !== null && splitsAt(track, track.gap) && (
                  <Button onClick={() => actions.onSplitAtGap(i, track.gap!)}
                    {...help("What's after the gap becomes a track of its own")}>
                    Split at the gap
                  </Button>
                )}
                <CheckActions check={c} to={actions.to(c)} onDismiss={() => actions.onDismiss(c.id)} />
              </span>
            </li>
          ))}
        </ul>
      )}
      {/* Short of room (in the tracks' box), the start and end go on lines of their own. */}
      <div className="grid grid-cols-2 gap-x-4 gap-y-2.5">
        <TitleField plan={plan} track={track} onCommit={(v) => actions.onSave(i, { title: v }, { title: was("title") })}
          onWhich={(n) => actions.onWhich(i, n)} />
        <Field label="Artist" value={track.artist} onCommit={(v) => actions.onSave(i, { artist: v }, { artist: was("artist") })} />
        {(["start", "end"] as const).map((edge) => (
          <div key={edge} className="col-span-2 @min-[680px]:col-span-1">
            <EdgeField plan={plan} track={track} edge={edge} playing={playing} actions={actions} />
          </div>
        ))}
      </div>
      <SplitJoin plan={plan} track={track} actions={actions} />
      <div className="mt-3 flex min-h-5 flex-wrap items-center gap-x-4 gap-y-1">
        <label className="flex items-center gap-2" {...help(cleaning ? "Untick tracks that sound better as they are" : undefined)}>
          <Switch label={`Clean “${track.title}”`} checked={cleaning && cleansTrack(plan, i)} disabled={!cleaning} onChange={() => actions.onClean(i)} />
          <span className={cleaning ? undefined : "text-mute"}>Clean this track</span>
        </label>
        {track.can_run_on && <RunsInto track={track} next={plan.tracks[i + 1]} actions={actions} />}
        <span className="ml-auto text-mute">
          {cleaning ? <ClicksToRepair jobId={jobId} plan={plan} track={track} /> : "Turn on a cleanup step first."}
        </span>
        {track.start_set && track.end_set && actions.onRevert && (
          <button type="button" className={BRACKETED} onClick={() => actions.onRevert!(i)}
            {...help("The start and the end back to where Leadertape put them")}>
            <Brackets>Revert</Brackets>
          </button>
        )}
      </div>
    </div>
  );
}

/** Whether a track runs straight into the next, with nothing between the two files. */
function RunsInto({ track, next, actions }: { track: PlanTrack; next: PlanTrack; actions: TrackActions }) {
  const one = trackNumber(track), two = trackNumber(next);
  return (
    <label className="flex items-center gap-2" {...help(`No gap and no fade: ${one}'s file ends on the sample before ${two}'s starts, so the two play on `
      + "without a break. On by itself where ID tracks finds no gap.")}>
      <Switch label={`“${track.title}” runs straight into “${next.title}”`} checked={track.runs_on}
        onChange={() => actions.onCommand({ does: "run on", track: track.index, on: !track.runs_on })} />
      <span>Runs straight into {two}</span>
    </label>
  );
}

/** Splitting a track in two where the playhead is, and joining it with the next: each has its opposite beside it. */
function SplitJoin({ plan, track, actions }: { plan: Plan; track: PlanTrack; actions: TrackActions }) {
  const head = usePlayhead(1), name = trackNumber(track);
  const here = head !== null && splitsAt(track, head);
  return (
    <div role="group" aria-label="Split/Join track" className="mt-3 flex flex-wrap items-center gap-2">
      <span aria-hidden className="mr-2 text-xs text-mute">Split/Join track</span>
      <span {...help(here ? `What's after ${clock(head, 1)} becomes a track of its own`
        : head === null ? "Play it first: this splits the track where the playhead is" : `The playhead isn't in ${name}, or it's at one end of it`)}>
        <Button className="px-2.5!" disabled={!here}
          onClick={() => actions.onCommand({ does: "split", track: track.index, at: player.lastPosition })}>
          Split at playhead
        </Button>
      </span>
      {joining(plan.tracks, track.index).map(({ command, words }) => (
        <Button key={words} className="px-2.5!" onClick={() => actions.onCommand(command)}
          {...help(command.does === "join" ? "The two become one file, with this one's title" : "It's a track of its own again, where it was")}>
          {words}
        </Button>
      ))}
    </div>
  );
}

/** How many clicks there are to repair in a track, counted while it's open, a stretch at a time. */
function ClicksToRepair({ jobId, plan, track }: { jobId: string; plan: Plan; track: PlanTrack }) {
  const declick = plan.settings.clean?.declick ?? null;
  const cleaned = cleansTrack(plan, track.index);
  const [found, setFound] = useState<number[] | null>(null);
  useEffect(() => {
    setFound(null);
    if (!declick || !cleaned) return;
    let gone = false;
    const timer = window.setTimeout(async () => {
      try {
        const times: number[] = [];
        for (const [a, b] of stretches(track.starts_at, track.ends_at)) {
          times.push(...(await api.clicks(jobId, a, b)).times);
          if (gone) return;
        }
        setFound(times);
      } catch {
        /* the recording's gone, which the page says */
      }
    }, 300);
    return () => { gone = true; window.clearTimeout(timer); };
  }, [jobId, declick, cleaned, track.starts_at, track.ends_at]);
  if (!cleaned || !declick) return null;
  if (!found) return <span className="inline-flex items-center gap-2"><Spinner /> Counting the clicks</span>;
  const n = clickCount(found, plan.marks.filter((m) => m.track === track.index));
  const s = track.clean_stats;
  return (
    <span className="tabular" {...help(s ? `When it was last made: ${Math.round(s.repairs_per_min)} repairs a minute, `
      + `${Math.round(s.on_hits_pct)}% on drum hits, 8–16 kHz ${signed(s.hf_change_db)} dB` : undefined, true)}>
      {n ? `${n} click${n === 1 ? "" : "s"} to repair` : "No clicks to repair"}
    </span>
  );
}

/** A release's cover in the table, as a button that opens its details: "Edit" shows over it on hover. */
function EditCover({ label, onClick, className, children }: {
  label: string; onClick: () => void; className?: string; children: ReactNode;
}) {
  return (
    <button type="button" onClick={onClick} aria-label={label} {...help(label)}
      className={cx("group relative block shrink-0 focus-visible:outline-1 focus-visible:-outline-offset-1 focus-visible:outline-accent", className)}>
      {children}
      <span aria-hidden className="pointer-events-none absolute inset-x-0 bottom-0 bg-ink/80 text-center text-scale text-paper opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
        Edit
      </span>
    </button>
  );
}

const named = (r: PlanRelease) => [r.artist, r.album].filter(Boolean).join(" – ");

/** A release's heading over its tracks: its cover and what it is (label, catalogue number, year, genre), and what
 * there is to check about it: no genre, with some to choose from, or no cover. "Edit release info" (or the cover)
 * opens its cover, artist, album, year and genre under it, the only place they're edited. "Change release…" opens `change`:
 * picking another, to ID the tracks again with. A record that isn't released says so, and how its tracks were found, with
 * how many there are, which can be put right; and "Add a release…", for when it turns up. */
function ReleaseHeading({ plan, release, first, open, change, counting, jobId, checks, actions }: {
  plan: Plan; release: PlanRelease; first: boolean; open: boolean; change: ReactNode; counting: Counting | null; jobId: string;
  checks: PlanCheck[]; actions: TrackActions;
}) {
  const n = plan.releases.indexOf(release);
  const unreleased = release.source === "none", name = named(release);
  const facts = [unreleased && name && "Not released", unreleased && foundFrom(plan.tracks.filter((t) => t.release === release.id)),
    labelName(release.label), release.catno, release.year, release.genre].filter(Boolean);
  const track = plan.tracks.find((t) => t.release === release.id);
  const inFacts = (c: PlanCheck) => c.about === "genre" || (c.kind === "art" && c.about !== "line");
  return (
    <li id={`release-${n}`} className={cx("scroll-mt-4 scroll-mb-4 border-b border-line", !first && "border-t border-t-ink")}>
      {/* (Short of room, its buttons go under what it is, so its name isn't cut short for them.) */}
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1 px-4 py-2 @2xl:flex-nowrap">
        <EditCover label={`Edit the cover of ${named(release) || "this release"}`} onClick={() => actions.onEditRelease(release.id)} className="size-9">
          <Cover url={release.art_url} className="size-full" />
        </EditCover>
        <div className="min-w-0 flex-[1_1_70%] @2xl:flex-1">
          <div className="flex min-w-0 flex-wrap items-baseline gap-x-4 text-sm">
            <span className="min-w-0 truncate font-bold">{unreleased ? name || "Not released" : `${release.artist} – ${release.album}`}</span>
            {/* As Discogs' API terms ask, by what came from it: a link to the release there. */}
            {release.source === "discogs" && release.source_url && (
              <a href={release.source_url} target="_blank" rel="noreferrer noopener"
                className="shrink-0 text-xs text-mute underline decoration-faint underline-offset-2 hover:decoration-ink">Data provided by Discogs</a>
            )}
          </div>
          <div className="flex min-h-5 flex-wrap items-center gap-x-2 text-xs text-mute">
            {facts.map((f, i) => <Fragment key={i}>{i > 0 && <span className="text-faint">//</span>}<span>{f}</span></Fragment>)}
            {checks.filter(inFacts).map((c, i) => (
              <Fragment key={c.id}>
                {facts.length + i > 0 && <span className="text-faint">//</span>}
                <span className="flex items-center gap-1 text-ink" {...help(c.text)}>
                  <Icon name="alert" className="size-3.5 text-accent-ink" />{c.about === "genre" ? "No genre" : "No cover"}
                </span>
                {c.about === "genre" && track && release.genre_ideas.map((g) => (
                  <button key={g} type="button" className={BRACKETED} {...help(`Set the genre to ${g}`)}
                    onClick={() => actions.onSave(track.index, { genre: g }, { genre: release.genre })}>
                    <Brackets>{g}</Brackets>
                  </button>
                ))}
                <RemoveButton small label={`Dismiss: ${c.about === "genre" ? "No genre" : "No cover"}`} title="Take this off the list"
                  onClick={() => actions.onDismiss(c.id)} />
              </Fragment>
            ))}
          </div>
        </div>
        {unreleased && (
          <div className="ml-12 flex shrink-0 items-center gap-2 text-sm @2xl:ml-0">
            <span aria-hidden className="text-mute">Tracks</span>
            <Stepper label="Tracks" value={counting ? counting.count : plan.tracks.length} max={MOST_TRACKS} onChange={actions.onCount} />
          </div>
        )}
        <div className="ml-10.5 flex shrink-0 items-center gap-2 @2xl:-mr-1.5 @2xl:ml-0">
          <button type="button" className={cx(BRACKETED, "px-1.5 text-sm")}
            {...help(change ? undefined : unreleased ? "Its tracks are ID'd again for the release, keeping what you set by hand"
              : "Another pressing, or another release: its tracks are ID'd again, keeping what you set by hand")}
            onClick={() => actions.onChangeRelease(change ? null : release.id)}>
            <Brackets>{change ? "Cancel" : unreleased ? "Add a release…" : "Change release…"}</Brackets>
          </button>
          <button type="button" className={cx(BRACKETED, "px-1.5 text-sm")} aria-expanded={open}
            onClick={() => actions.onEditRelease(open ? null : release.id)}>
            <Brackets>{open ? "Done" : "Edit release info"}</Brackets>
          </button>
        </div>
      </div>
      {change}
      {unreleased && counting?.box}
      {checks.filter((c) => !inFacts(c)).map((c) => (
        <div key={c.id} className="flex flex-wrap items-start gap-x-4 gap-y-1 border-t border-line px-4 py-2 text-sm">
          <span className="flex min-w-0 flex-[1_1_18rem] items-start gap-2">
            <Icon name="alert" className="mt-0.5 size-4 shrink-0 text-accent-ink" />{said(c, plan.tracks)}
          </span>
          <CheckActions check={c} to={null} onDismiss={() => actions.onDismiss(c.id)} className="ml-auto" />
        </div>
      ))}
      {open && track && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-3 bg-hover px-4 py-3">
          <ReleaseCover jobId={jobId} release={release} onCover={actions.onCover} />
          <div className="grid min-w-0 flex-[1_1_20rem] grid-cols-2 gap-x-4 gap-y-2.5 @2xl:grid-cols-[minmax(0,1.3fr)_minmax(0,1.3fr)_68px_minmax(0,1fr)]">
            {([["Artist", "album_artist", release.artist], ["Album", "album", release.album], ["Year", "year", release.year],
              ["Genre", "genre", release.genre]] as const).map(([label, key, value]) => (
              <Field key={key} label={label} value={value} onCommit={(v) => actions.onSave(track.index, { [key]: v }, { [key]: value })} />
            ))}
          </div>
        </div>
      )}
    </li>
  );
}

/** Over tracks of a release whose heading is further up, as another's come between: which one they're of. */
function ReleaseAgain({ release }: { release: PlanRelease }) {
  return (
    <li className="flex items-center gap-x-3 border-t border-b border-line border-t-ink px-4 py-2">
      <Cover url={release.art_url} className="size-9" />
      <span className="min-w-0 truncate text-sm font-bold">{release.artist} – {release.album}</span>
    </li>
  );
}

/** The label's name without the copyright line it can come with (an older rip's release from Apple Music has
 * "℗ 2025 Neptune Discs"). */
function labelName(label: string | null) {
  const name = label?.replace(/^\s*(?:[℗©]|\([PC]\))\s*(?:\d{4}(?:\s*[-–]\s*\d{4})?\s+)?/i, "").trim();
  return name && !/^\d{4}$/.test(name) ? name : null;   // only a year: nothing to show
}

/** Under the tracks: what's worth knowing about the rip, folded away. */
export function Notes({ notes }: { notes: string[] }) {
  if (!notes.length) return null;
  return (
    <details className="group border-t border-ink">
      {/* (The whole bar opens it: it's tinted under the pointer, so it looks it.) */}
      <summary className="flex h-control list-none items-center gap-2 px-4 text-sm transition-colors hover:bg-hover">
        <span aria-hidden className="inline-block w-2.5">
          <span className="group-open:hidden">▸</span><span className="hidden group-open:inline">▾</span>
        </span>
        Notes <span className="tabular text-mute">({notes.length})</span>
      </summary>
      <ol className="space-y-1 px-4 pt-1 pb-3 text-sm">
        {notes.map((n, i) => (
          <li key={i} className="flex gap-3">
            <span className="tabular shrink-0 text-mute">{String(i + 1).padStart(2, "0")}</span>
            <span>{n}</span>
          </li>
        ))}
      </ol>
    </details>
  );
}
