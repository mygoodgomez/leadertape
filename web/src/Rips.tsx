// Rips (5.1): the rip waiting on you, if one is, then every rip, newest first, as a grid of covers. To review
// (`only: "review"`, 5.2): the same, only the rips waiting on you, each with its one action. Before the first rip
// (5.3), one panel that says what vinylrip does.

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { refreshActivity, ripName, useTurning } from "./activity";
import { ACTIVE, api, problem, type Job } from "./api";
import { ActionBar } from "./frame";
import { go } from "./nav";
import { player, usePlayer } from "./player";
import { Button, Callout, Cover, Icon, Label, Mark, Section, Spinner, StatusChip, cx, useConfirmDelete, when, yourTurn, help } from "./ui";

export function RipsPage({ only }: { only: "review" | null }) {
  const [all, setJobs] = useState<Job[] | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(() => api.jobs().then(setJobs).catch((e) => setError(problem(e))), []);
  useEffect(() => {
    refresh();
    const t = setInterval(refresh, 3000);
    return () => clearInterval(t);
  }, [refresh]);

  const confirmDelete = useConfirmDelete();
  const remove = (j: Job) => confirmDelete.ask(ripName(j), () => removeNow(j));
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

  /** The rip's next step, from its row or the Your turn panel: its page, or (the release info in) ID'ing it. */
  async function next(j: Job) {
    setError(null);
    if (step(j).starts) {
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
  const waiting = all.filter(yourTurn);
  const turn = waiting[0];                                 // the newest
  const total = count(all.length);
  return (
    <div className="[&>:first-child]:mt-0 [&>section+section]:mt-5">
      {confirmDelete.element}
      {error && <div className="mb-5"><Callout tone="red" title={error} onDismiss={() => setError(null)} /></div>}
      {turn && <YourTurn key={turn.id} job={turn} onNext={() => next(turn)} />}
      {only === "review" ? (
        <Section title="To review" aside={count(waiting.length)} bodyClassName="px-4 pb-5">
          {!waiting.length ? (
            <p className="pt-5 text-sm text-mute">Nothing needs you. Everything else is done, or working by itself.</p>
          ) : (
            <>
              <ul className="mt-4 border-y border-dashed border-line-strong">
                {waiting.map((j) => <RipRow key={j.id} job={j} onNext={() => next(j)} onDelete={() => remove(j)} />)}
              </ul>
              <p className="pt-4 text-sm text-mute">Everything else is done, or working by itself.</p>
            </>
          )}
        </Section>
      ) : (
        <Section title="Rips" bodyClassName="p-5">
          <ul className="grid grid-cols-[repeat(auto-fill,minmax(8.5rem,1fr))] gap-x-10 gap-y-7">
            {all.map((j) => <RipTile key={j.id} job={j} onDelete={() => remove(j)} />)}
          </ul>
        </Section>
      )}
      <ActionBar>
        {only === "review" ? (
          <span className="mr-auto text-sm text-mute">
            {!waiting.length ? `${total}, none need you` : `${waiting.length} of ${total} need${waiting.length === 1 ? "s" : ""} you`}
          </span>
        ) : (
          <>
            <span className="mr-auto text-sm text-mute">{total}</span>
            <Button onClick={() => api.openFolder("output").catch((e) => setError(problem(e)))}
              {...help("Open the folder the files are made in")}>
              <Icon name="folder" /> Show in Finder
            </Button>
          </>
        )}
        <Button variant="primary" onClick={() => go("/")}>New rip <span aria-hidden>→</span></Button>
      </ActionBar>
    </div>
  );
}

const count = (n: number) => `${n} rip${n === 1 ? "" : "s"}`;

/** What to do next with a rip waiting on you, as its button says it. `starts`: the button starts ID'ing tracks
 * (the release info is in), as the rip's own “ID tracks” does. */
function step(j: Job): { label: string; starts?: boolean } {
  if (j.status === "review") return { label: "Review" };
  if (j.take_problem) return { label: "Check the recording" };
  if (!j.tracklist) return { label: "Add release info" };
  return { label: "ID tracks", starts: true };
}

/** "21 minutes recorded". */
function recorded(seconds: number): string {
  if (seconds < 60) return `${Math.round(seconds)} seconds recorded`;
  const m = Math.round(seconds / 60);
  return `${m} minute${m === 1 ? "" : "s"} recorded`;
}

/** A rip's name as the list gives it, with the line under it: the release and its artist, once known; else when
 * it was recorded, and how much. (A rip from before vinylrip kept the artist apart has its whole title.) */
function names(j: Job): { name: string; by: string | null } {
  if (j.album) return { name: j.album, by: j.artist };
  return { name: ripName(j), by: !j.title && j.length ? recorded(j.length) : null };
}

/** What's known of a rip, in a few words between //: "4 tracks ID'd // 1 thing to check". */
function known(j: Job): ReactNode[] {
  if (j.status !== "review" && j.status !== "done") {
    return [j.length ? recorded(j.length) : null, j.take_problem && <span className="text-accent-ink">{j.take_problem}</span>];
  }
  return [
    j.tracks ? `${j.tracks} track${j.tracks === 1 ? "" : "s"} ID'd` : null,
    j.to_check ? <span className="text-accent-ink">{j.to_check} thing{j.to_check === 1 ? "" : "s"} to check</span> : null,
  ];
}

function Slashed({ parts }: { parts: ReactNode[] }) {
  const shown = parts.filter(Boolean);
  return <>{shown.map((p, i) => <span key={i}>{i > 0 && <span className="text-faint"> // </span>}{p}</span>)}</>;
}

/** The newest rip waiting on you, at the top: what it is, what's known, and its next step. */
function YourTurn({ job: j, onNext }: { job: Job; onNext: () => void }) {
  const { name, by } = names(j);
  const { label } = step(j);
  return (
    <Section title="Your turn" aside={<StatusChip job={j} />} bodyClassName="flex items-center gap-5 p-4">
      <Cover url={j.art_url} className="size-[7.5rem]" />
      <div className="min-w-0 flex-1">
        <Label className="truncate">Rip <span className="text-faint">//</span> {when(j.created)}</Label>
        <h2 className="mt-2 truncate text-2xl font-bold tracking-tight" {...help(name)}>{name}</h2>
        {j.album && <p className="mt-1.5 truncate text-sm">{by}</p>}
        <p className="mt-1.5 truncate text-sm text-mute"><Slashed parts={known(j)} /></p>
      </div>
      {j.status === "review" && <Listen job={j} />}
      <Button variant="primary" onClick={onNext}>{label} <span aria-hidden>→</span></Button>
    </Section>
  );
}

/** Play the start of the first track, as Review plays it: 30 s. Again: pause. */
function Listen({ job }: { job: Job }) {
  const state = usePlayer();
  const mine = useRef(false);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => () => {
    if (mine.current) player.stop();
  }, []);
  const on = mine.current && (state.playing || state.loading);
  async function click() {
    if (on) return player.pause();
    setError(null);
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
  return (
    <Button onClick={click} {...help(error ?? (mine.current ? state.error : null) ?? "Play the start of the first track")}>
      {on ? <><Icon name="pause" className="size-3" /> Pause</> : <><Icon name="play" className="size-3" /> Listen</>}
    </Button>
  );
}

/** Delete, shown on a rip under the pointer or with the keyboard in it: the rip and its recording go to the
 * Trash (Put Back brings them back). A rip that's running has to be stopped first. */
function Delete({ job, name, onDelete, className }: { job: Job; name: string; onDelete: () => void; className?: string }) {
  if (ACTIVE.includes(job.status) || job.status === "recording") return null;
  return (
    <span className={cx("hidden shrink-0 group-focus-within:block group-hover:block", className)}>
      <Button variant="danger" onClick={onDelete} aria-label={`Delete ${name}`} className="bg-panel"
        {...help("Delete this rip. The rip and its recording go to the Trash; any files made stay where they are.")}>
        Delete
      </Button>
    </span>
  );
}

/** A rip in the grid: its cover, name, artist (or how much was recorded) and chip. */
function RipTile({ job: j, onDelete }: { job: Job; onDelete: () => void }) {
  const { name, by } = names(j);
  const turning = useTurning(j.id);
  return (
    <li className="group relative min-w-0">
      <a href={`#/rip/${j.id}`} className="block" {...help(ripName(j))}>
        <Cover url={j.art_url} className="aspect-square w-full" turning={turning} />
        <div className="mt-2.5 truncate text-sm font-medium">{name}</div>
        <div className="mt-0.5 truncate text-xs text-mute">{by ?? when(j.created)}</div>
        {/* A long chip runs on past a narrow cover, into the gap, as in a Finder grid. */}
        <div className="mt-2 flex"><StatusChip job={j} /></div>
      </a>
      <Delete job={j} name={ripName(j)} onDelete={onDelete} className="absolute top-1.5 right-1.5" />
    </li>
  );
}

/** A rip in the To review list, with its next step. */
function RipRow({ job: j, onNext, onDelete }: { job: Job; onNext: () => void; onDelete: () => void }) {
  const { name, by } = names(j);
  const { label } = step(j);
  const day = when(j.created);
  const lower = day.charAt(0).toLowerCase() + day.slice(1);
  const details = j.album ? [by, lower, ...known(j)] : j.title ? [lower, ...known(j)] : known(j);
  return (
    <li className="group flex items-center gap-3 border-t border-dashed border-line-strong py-3 first:border-t-0">
      <a href={`#/rip/${j.id}`} className="flex min-w-0 flex-1 items-center gap-4" {...help(ripName(j))}>
        <Cover url={j.art_url} className="size-12" />
        <span className="min-w-0 flex-1">
          <span className="block truncate text-sm font-medium">{name}</span>
          <span className="mt-0.5 block truncate text-xs text-mute"><Slashed parts={details} /></span>
        </span>
      </a>
      <Delete job={j} name={ripName(j)} onDelete={onDelete} />
      <StatusChip job={j} />
      <Button onClick={onNext}>{label} <span aria-hidden>→</span></Button>
    </li>
  );
}

/** Before the first rip: what vinylrip does, and where to start. The page's own height, less the title bar
 * (38px) and the page's padding (4rem), so it sits in the middle. */
function NoRips() {
  return (
    <div className="flex min-h-[calc(100dvh-38px-4rem)] flex-col items-center justify-center text-center">
      <Mark className="size-20" />
      <h1 className="mt-8 text-2xl font-bold tracking-tight">No rips yet</h1>
      <p className="mt-4 max-w-[31rem] text-sm text-mute">
        Put a record on and press “Record”. vinylrip records the side, works out where each track starts and ends,
        and makes a tagged file for each.
      </p>
      <Button variant="primary" className="mt-6" onClick={() => go("/")}>New rip <span aria-hidden>→</span></Button>
      <p className="mt-4 text-xs text-mute">or drop a recording you already have on New rip</p>
    </div>
  );
}
