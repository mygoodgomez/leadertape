// Rips: every rip, newest first, as a grid of covers, on one page with three ways to look at it: all of them, those
// waiting on you, and those whose files are made; and a box to find one by its artist or album. A rip that needs
// something has a button that says what. Before the first rip, one panel that says what Leadertape does.
// (Which rips a tab has, what a search finds, and what each says: ripList.ts.)

import { useCallback, useEffect, useRef, useState } from "react";
import { everyWhileShown, refreshActivity, useActivity, useTurning } from "./activity";
import { ACTIVE, api, problem, type Job } from "./api";
import { Cover } from "./Cover";
import { useConfirmDelete, whatGoes } from "./DeleteRip";
import { when } from "./format";
import { ripLines, ripName } from "./names";
import { go, goAndTryAgain, type RipsTab } from "./nav";
import { player, usePlayer } from "./player";
import { facts, finding, onTab, step } from "./ripList";
import { StatusChip } from "./StatusChip";
import { Button, Callout, cx, help, Icon, Mark, Segmented, Spinner } from "./ui";

const TABS: { tab: RipsTab; name: string; path: string; none: string }[] = [
  { tab: "all", name: "All", path: "/rips", none: "" },
  { tab: "review", name: "To review", path: "/rips/review", none: "Nothing needs you." },
  { tab: "made", name: "Made", path: "/rips/made", none: "Nothing made yet." },
];

export function RipsPage({ tab }: { tab: RipsTab }) {
  const queueProblem = useActivity()?.queue_problem;
  const [all, setJobs] = useState<Job[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [text, setText] = useState("");                    // what's looked for: kept from tab to tab, gone with the page

  const refresh = useCallback(() => api.jobs().then(setJobs).catch((e) => setError(problem(e))), []);
  useEffect(() => {
    refresh();
    return everyWhileShown(refresh, 3000);
  }, [refresh]);

  const listen = useListen();
  const confirmDelete = useConfirmDelete();
  const remove = (j: Job) => confirmDelete.ask(ripName(j), j, () => removeNow(j));
  async function removeNow(j: Job) {
    setError(null);
    try {
      await api.remove(j.id);
    } catch (e) {
      setError(problem(e));
    }
    refresh();
    refreshActivity();
  }

  /** What a rip's button does: opens it, after starting ID'ing its tracks, or trying it again there. */
  async function next(j: Job, does: "id" | "again" | null) {
    setError(null);
    if (does === "again") return goAndTryAgain(j.id);
    if (does === "id") {
      try {
        await api.find(j.id);
        refreshActivity();
      } catch (e) {
        setError(problem(e));
        return;
      }
    }
    go(`/rip/${j.id}`);
  }

  if (!all) return <div className="mt-16 flex justify-center text-mute"><Spinner /></div>;
  if (!all.length) return <NoRips />;
  const here = TABS.find((t) => t.tab === tab)!;
  const jobs = onTab(all, tab), shown = finding(jobs, text);
  return (
    <div>
      {confirmDelete.element}
      <h1 className="sr-only">{tab === "all" ? "Rips" : here.name}</h1>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <Segmented label="Which rips" value={tab} onChange={(to) => go(TABS.find((t) => t.tab === to)!.path)}
          options={TABS.map((t) => ({ value: t.tab, label: `${t.name} ${onTab(all, t.tab).length}` }))} />
        <label className="flex h-control w-[270px] items-center gap-3 border border-ink bg-panel px-3 focus-within:outline focus-within:outline-1 focus-within:outline-ink">
          <Icon name="search" className="size-4 shrink-0 text-mute" />
          <input type="text" aria-label="Find a rip" placeholder="Artist or album" value={text} spellCheck={false} autoComplete="off"
            onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Escape") setText(""); }}
            className="min-w-0 flex-1 bg-transparent text-sm outline-none placeholder:text-mute" />
        </label>
        <p className="ml-auto text-sm text-mute">Newest first</p>
      </div>
      {queueProblem && <div className="mt-5"><Callout kind="failed" title={queueProblem} /></div>}
      {error && <div className="mt-5"><Callout kind="failed" title={error} onDismiss={() => setError(null)} /></div>}
      {shown.length ? (
        <ul aria-label={tab === "all" ? "Rips" : here.name} className="mt-5 grid grid-cols-[repeat(auto-fill,minmax(165px,1fr))] gap-6">
          {shown.map((j) => (
            <RipTile key={j.id} job={j} listening={listen.playing === j.id} unheard={listen.errorOf(j.id)}
              onListen={() => listen.toggle(j)} onNext={(does) => next(j, does)} onDelete={() => remove(j)} />
          ))}
        </ul>
      ) : <p className="mt-18 text-center text-sm text-mute">{jobs.length ? `Nothing here called “${text.trim()}”.` : here.none}</p>}
    </div>
  );
}

/** Playing the start of a rip's first track, as Review plays it: 30 s, one rip at a time. `playing`: which (by its id);
 * `toggle` plays one, or pauses it. */
function useListen() {
  const state = usePlayer();
  const [of, setOf] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const mine = useRef(false);
  useEffect(() => () => {
    if (mine.current) player.stop();
  }, []);
  const playing = of !== null && (state.playing || state.loading) ? of : null;
  async function toggle(job: Job) {
    if (playing === job.id) return player.pause();
    setError(null);
    setOf(job.id);
    try {
      const plan = await api.plan(job.id);
      const first = plan.tracks[0];
      const a = first?.starts_at ?? 0;
      const b = Math.min(first?.ends_at ?? plan.duration, a + 30, plan.duration);
      mine.current = true;
      player.play(api.audioUrl(job.id, a, b), a, b);
    } catch (e) {
      setError(problem(e));
    }
  }
  return { playing, toggle, errorOf: (id: string) => (of === id ? error ?? state.error : null) };
}

/** A rip in the grid: its cover, the album over its artist, what's known of it, and what to do next, if there's anything.
 * What it's doing by itself, or that it failed or was stopped, is a label on its cover. Pointed at, or with the keyboard
 * anywhere in it, there's Listen (one ready to review) and Delete: the rip and its recording go to the Trash (Put Back
 * brings them back). One that's running has to be stopped first. */
function RipTile({ job: j, listening, unheard, onListen, onNext, onDelete }: {
  job: Job; listening: boolean; unheard: string | null;           // unheard: why it couldn't be played
  onListen: () => void; onNext: (does: "id" | "again" | null) => void; onDelete: () => void;
}) {
  const [name, by] = ripLines(j);
  const turning = useTurning(j.id);
  const next = step(j);
  const working = ACTIVE.includes(j.status) || j.status === "recording";
  const labelled = working || j.status === "failed" || j.status === "cancelled" || j.status === "interrupted";
  const about = facts(j);
  return (
    <li className="group relative flex min-w-0 flex-col">
      <a href={`#/rip/${j.id}`} className="block" {...help(ripName(j))}>
        <span className="relative block group-focus-within:outline-2 group-focus-within:outline-ink group-hover:outline-2 group-hover:outline-ink">
          <Cover url={j.art_url} className="aspect-square w-full" turning={turning} lazy />
          {labelled && <span className="absolute bottom-1.5 left-1.5 flex max-w-[calc(100%-12px)]"><StatusChip job={j} /></span>}
        </span>
        <span className="mt-2.5 block truncate text-sm font-bold">{name}</span>
        <span className="block truncate text-sm">{by ?? (j.title ? "" : when(j.created))}</span>
        {about.length > 0 && (
          <span className="mt-0.5 block truncate text-xs text-mute">
            {about.map((f, i) => <span key={i}>{i > 0 && " // "}<span className={cx(f.strong && "text-ink")}>{f.text}</span></span>)}
          </span>
        )}
      </a>
      {!working && (
        <span className={cx("absolute top-1.5 right-1.5 gap-1.5", listening ? "flex" : "hidden group-focus-within:flex group-hover:flex")}>
          {j.status === "review" && (
            <Button small onClick={onListen} aria-label={`${listening ? "Pause" : "Listen to"} ${ripName(j)}`}
              {...help(unheard ?? "Play the start of the first track")}>
              <Icon name={listening ? "pause" : "play"} className="size-3" /> {listening ? "Pause" : "Listen"}
            </Button>
          )}
          <Button small onClick={onDelete} aria-label={`Delete ${ripName(j)}`}
            {...help(`Delete this rip. ${whatGoes(j)} Any files made stay where they are.`)}>
            <Icon name="trash" className="size-3.5" /> Delete
          </Button>
        </span>
      )}
      {next && (
        <Button variant="primary" className="mt-2 w-full text-xs!" onClick={() => onNext(next.does)}
          aria-label={`${next.label}: ${ripName(j)}`}>
          <span className="truncate">{next.label}</span> <span aria-hidden>→</span>
        </Button>
      )}
    </li>
  );
}

/** Before the first rip: what Leadertape does, and where to start. The page's own height, less the title bar
 * (38px) and the page's padding (24 over it, 32 under), so it sits in the middle. */
function NoRips() {
  return (
    <div className="flex min-h-[calc(100dvh-38px-56px)] flex-col items-center justify-center text-center">
      <Mark className="size-[80px]" />
      <h1 className="mt-8 text-2xl font-bold tracking-tight">No rips yet</h1>
      <p className="mt-4 max-w-[31rem] text-sm text-mute">
        Put a record on and press “Record”. Leadertape records the side, works out where each track starts and ends,
        and makes a tagged file for each.
      </p>
      <Button variant="primary" className="mt-6" onClick={() => go("/")}>New rip <span aria-hidden>→</span></Button>
      <p className="mt-4 text-xs text-mute">or drop a recording you already have on New rip</p>
    </div>
  );
}
