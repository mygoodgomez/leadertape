// One rip: progress while it runs, then the found tracks to review. Once the files are made, the success
// screen, once; after that the rip opens to its review, which stays editable: the rip is the document and the
// files made from it are exports, the person's own, which nothing here keeps track of.

import { useCallback, useEffect, useRef, useState } from "react";
import { ACTIVE, STOPPED, api, filesThere, problem, type FilesThere, type Job, type Plan } from "./api";
import { unchecked } from "./checks";
import { NotIddAgain, type AgainActions } from "./ChangeRelease";
import { useConfirmDelete, whatGoes } from "./DeleteRip";
import { FilesBox, MakingBox, StoppedNote } from "./Files";
import { duration, fileName, folderOf, pathText } from "./format";
import { Modal } from "./Modal";
import { usePlanEdits } from "./planEdits";
import { Saves } from "./reviewSaves";
import { ReportModal } from "./Report";
import { Review } from "./Review";
import { refreshActivity, useActivity, watchRip } from "./activity";
import { ActionBar } from "./frame";
import { host } from "./host";
import { goneOf, withGone } from "./joined";
import { makesText } from "./makes";
import { ripView, streaming } from "./ripView";
import { filesText } from "./tracks";
import { ripName } from "./names";
import { filesMade, goOnLabel, rowsOf, stopLabel, unexpected } from "./progress";
import { go, toTryAgain } from "./nav";
import { RecordBox } from "./Record";
import { canChange, type RecordingActions } from "./Recordings";
import { BeforeTracks, RipBar } from "./RipStages";
import { IDing, KeepsGoing, Log, StepList, Waiting } from "./Running";
import { BRACKETED, Brackets, Button, Callout, cx, help, Icon, PathButton, Section, Spinner, Warn } from "./ui";
import { useJob } from "./useJob";

export function JobPage({ id }: { id: string }) {
  const { job, events, plan, error, reconnect, setJob, setPlan, loadPlan } = useJob(id);
  const [busy, setBusy] = useState<string | null>(null);
  const onPlan = useCallback((p: Plan) => {
    setPlan(p);
    api.job(id).then(setJob).catch(() => {});   // its summary (title, tracks, to check) for the header and sidebar
  }, [id, setPlan, setJob]);
  const editor = usePlanEdits(id, onPlan);
  const [actionError, setActionError] = useState<string | null>(null);
  // A make that stopped: where it got to, or its review. Done: the success screen, the first time it's seen
  // after a make, and the review after that (null: as the rip says, before the page has chosen).
  const [view, setView] = useState<"files" | "review" | null>(null);
  // Asked before a make replaces files already there, and the make to go on with.
  const [replacing, setReplacing] = useState<{ there: FilesThere; go: () => void } | null>(null);
  const [report, setReport] = useState(false);
  const confirmDelete = useConfirmDelete();

  // The stream ends once the rip stops running. What changes it then (a take starting or ending, Find tracks
  // started on another page, the queue reaching it) shows in the activity, asked every few seconds: follow it.
  const activity = useActivity();
  useEffect(() => {
    watchRip(id);
    return () => watchRip(null);
  }, [id]);
  const fresh = activity?.asked === id ? activity.open?.status : undefined;
  useEffect(() => {
    if (fresh && job && fresh !== job.status && !streaming(job)) reconnect();
  }, [fresh]); // eslint-disable-line react-hooks/exhaustive-deps
  // One of its recordings moved away (or put back) while the page is open: the activity says so too.
  // So does one Leadertape isn't allowed to read where it is (macOS refused its folder), or is again.
  const now = activity?.asked === id ? activity.open?.recordings : undefined;
  const gone = now && goneOf(now).join("\n");
  const refused = activity?.asked === id && activity.open ? activity.open.not_allowed : undefined;
  useEffect(() => {
    if (gone !== undefined && job && gone !== goneOf(job.recordings).join("\n")) setJob({ ...job, missing: gone !== "", recordings: withGone(job.recordings, gone.split("\n")) });
  }, [gone]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    if (refused !== undefined && job && refused !== job.not_allowed) setJob({ ...job, not_allowed: refused });
  }, [refused]); // eslint-disable-line react-hooks/exhaustive-deps
  // The next side's to be recorded: the box to do it in is open, until it's recording.
  const [next, setNext] = useState(false);
  // Each time the recording is found again, everything that reads it starts afresh (its waveform, what plays).
  const [found, setFound] = useState(0);
  // And the other way: what this page sees change (a recording saved, ID'ing done), the sidebar shows at once.
  // A make starting or ending shows its files (or where it got to) first.
  // Its tracks being ID'd again: the review, once they are or it's stopped; and nothing from before can be undone.
  const ran = useRef<Job["stage"] | null>(null);                 // what's running, as last seen
  useEffect(() => {
    if (job) refreshActivity();
    const running = job && ACTIVE.includes(job.status) ? job.stage : null;
    const stage = running ?? ran.current;
    if (stage) setView(stage === "analyse" ? "review" : "files");
    if (running === "analyse") editor.forget();
    ran.current = running;
  }, [job?.status]); // eslint-disable-line react-hooks/exhaustive-deps
  // Files made and the success screen not seen yet (a make that finished here, or while the page was closed):
  // it's shown, and said to be, so the rip opens to its review from now on.
  useEffect(() => {
    if (job?.status !== "done" || job.made_seen) return;
    setView("files");
    api.seen(id).then(setJob).catch(() => {});
  }, [job?.status, job?.made_seen]); // eslint-disable-line react-hooks/exhaustive-deps
  // Opened while the files are made, or after a make stopped: the tracks, for the rows (the plan comes by itself
  // once the stream ends).
  const making = job?.stage === "render" && (ACTIVE.includes(job.status) || STOPPED.includes(job.status));
  useEffect(() => {
    if (making && !plan) loadPlan();
  }, [making]); // eslint-disable-line react-hooks/exhaustive-deps

  async function act(name: string, fn: () => Promise<unknown>, after?: (result: unknown) => void) {
    setBusy(name);
    setActionError(null);
    try {
      const result = await fn();
      if (result && typeof result === "object" && "id" in result) setJob(result as Job);
      after ? after(result) : reconnect();
    } catch (e) {
      setActionError((e as Error).message);
    } finally {
      setBusy(null);
    }
  }

  // Make files, or a make that stopped tried again: files of the same names already there are replaced only once
  // the person says so (asked now, on disk; not about those the stopped make wrote itself).
  const start = (name: string, request: typeof api.render, confirmation?: string) =>
    act(name, async () => {
      if (!await editor.saves.flush()) return null;
      try {
        return await request(id, confirmation);
      } catch (e) {
        const there = filesThere(e);
        if (!there) throw e;
        setReplacing({ there, go: () => start(name, request, there.confirmation) });
        return null;
      }
    }, (started) => { if (started) reconnect(); });
  const make = () => start("render", api.render);
  const retry = () => start("retry", api.retry);
  // Opened by “Try again” on Rips.
  const here = !!job;
  useEffect(() => {
    if (here && toTryAgain(id)) retry();
  }, [here]); // eslint-disable-line react-hooks/exhaustive-deps

  if (error) {
    return <p className="mt-10 text-sm text-mute">{error === "No such rip." ? "This rip has been deleted." : error}</p>;
  }
  if (!job) {
    return <div className="mt-16 flex justify-center text-mute"><Spinner /></div>;
  }

  const again: AgainActions = {
    onJob: setJob, onFollow: reconnect,
    onStart: () => act("find", () => api.find(id)),
    onDismiss: () => act("dismiss", () => api.setTracklist(id, null), () => {}),
    onRevert: () => act("revert", () => api.revertIds(id), () => { editor.forget(); setView("review"); loadPlan(); refreshActivity(); }),
    busy,
  };
  const recordings: RecordingActions = { onJob: (j) => { setJob(j); refreshActivity(); }, onRecord: next ? undefined : () => setNext(true) };
  const recordNext = next && canChange(job) && (
    <RecordBox key="next" title="Record the next side" job={id} onCancel={() => setNext(false)} onRecording={() => { setNext(false); reconnect(); }} />
  );
  const shown = ripView(job, view);
  const active = ACTIVE.includes(job.status);
  const stopped = STOPPED.includes(job.status);
  const rendering = job.stage === "render" && (active || stopped || job.status === "done");   // the files
  const madeStop = stopped && job.stage === "render";
  const before = shown === "before";
  const reviewing = shown === "review";            // (while its plan comes, there's nothing under the rip's bar yet)
  // One quiet thing about it, beside its name: what there is of it before its tracks are ID'd, and what's being made.
  const fact = reviewing || job.status === "done" ? null
    : rendering ? plan && job.status !== "failed" && makesText(plan.settings.output, plan.sample_rate)
    : job.status === "new" || job.status === "recording" ? !job.tracklist && "No release info yet"
    : job.length && `${duration(job.length)} recorded`;
  const reveal = (file?: string) => act("reveal", () => api.reveal(id, file), () => {});
  // “Show files”: the first of them, selected in its folder; with a folder for each release, the folder they're in.
  const showAll = () => act("reveal", () => api.revealAll(id), () => {});
  const showFiles = () => (plan && plan.folders.length === 1 ? reveal(plan.folders[0].file ?? undefined) : showAll());
  const remove = () => confirmDelete.ask(ripName(job), job, () => act("delete", () => api.remove(id), () => { refreshActivity(); go("/rips"); }));
  const rows = plan && rendering ? rowsOf(job, plan, events) : null;
  const files = plan?.files_word ?? job.files_word;
  const count = plan ? filesText(plan.tracks, plan.settings.output.formats.length, files, plan.one_file?.files) : files;    // "4 MP3s"
  const goOn = job.status === "interrupted" ? "Carry on"
    : job.status === "cancelled" && madeStop && rows ? <>{goOnLabel(rows.count, plan!.kept.length, rows.rows.length, count)} <span aria-hidden>→</span></>
    : "Try again";

  return (
    <div key={found} data-review={reviewing ? "" : undefined} className="[&>:first-child]:mt-0">
      <RipBar job={job} fact={fact || null} reviewing={reviewing} />
      {job.status === "queued" && activity?.queue_problem &&
        <div className="mt-5"><Callout kind="failed" title={activity.queue_problem} /></div>}
      {actionError && <div className={reviewing ? "mb-4" : "mt-5"}><Callout kind="failed" title={actionError} /></div>}
      {job.recordings.filter((r) => r.missing).map((r) => (
        <div key={r.path} className={reviewing ? "mb-4" : "mt-5"}>
          <MissingRecording job={job} recording={r.path} onFound={(j) => { setJob(j); setFound((n) => n + 1); reconnect(); }} />
        </div>
      ))}
      {job.not_allowed && (
        <div className={reviewing ? "mb-4" : "mt-5"}><NotAllowed sentence={job.not_allowed} /></div>
      )}

      {job.status === "queued" && !(job.stage === "render" && plan) && <div className="mt-5"><Waiting job={job} /></div>}
      {/* Before the tracks are ID'd, once the recording's in, and while they are: the same box, so what it plays
          carries on as ID'ing starts, or is cancelled. */}
      {((before && job.status !== "new" && job.status !== "recording") || shown === "iding") && (
        <div className="mt-5 [&>section]:mt-0"><IDing job={job} events={events} recordings={recordings} /></div>
      )}
      {before && recordNext && <div className="mt-5 [&>section]:mt-0">{recordNext}</div>}
      {job.status === "rendering" && !plan && (
        <Section title="Making files"><StepList job={job} events={events} /></Section>
      )}

      {shown === "files" && plan && rows && (
        <>
          {stopped && <div className="mt-5"><StoppedNote job={job} rows={rows.rows} kept={plan.kept.length} /></div>}
          {stopped && editor.error && <Warn alert className="mt-2">{editor.error}</Warn>}
          {job.status === "queued" && <div className="mt-5"><Waiting job={job} /></div>}
          {job.status === "done"
            ? <FilesBox job={job} plan={plan} onReveal={reveal} onShow={showFiles} onReview={() => setView("review")} />
            : <MakingBox job={job} plan={plan} events={events} />}
          {active && <p className="mt-3 text-sm text-mute"><KeepsGoing kind="made" /></p>}
          {job.status !== "done" && <Log events={events} failed={job.status === "failed"} startOpen={unexpected(job)} />}
        </>
      )}
      {job.status === "done" && <ReportModal jobId={id} open={report} onClose={() => setReport(false)} />}

      {/* ID'ing that didn't finish says what happened, over the release info to try again with. */}
      {before && <BeforeTracks job={job} onChanged={reconnect} onJob={setJob} onRecordNext={() => setNext(true)} notice={stopped && (
        <div>
          <StoppedNote job={job} />
          <Log events={events} failed={job.status === "failed"} startOpen={unexpected(job)} />
        </div>
      )} />}

      {/* Over the review of a rip whose files are made: that they were, where to, and how (the report). Nothing
          about the files as they are now: they're the person's. */}
      {reviewing && plan && job.status === "done" && <MadeLine folder={plan.folder} onReport={() => setReport(true)}
        onShow={showAll} />}
      <ReplaceFiles jobId={id} there={replacing?.there ?? null} files={files} onCancel={() => setReplacing(null)}
        onReplace={() => { setReplacing(null); replacing?.go(); }} />
      {/* The review has its own bar: Delete rip, what's left to check and what's next. */}
      {reviewing && plan && job.again && ["failed", "stopped"].includes(job.again.state) && (
        <div className="mb-4"><NotIddAgain again={job.again} events={events} actions={again} /></div>
      )}
      {reviewing && plan && <Saves value={editor.saves}>
        <Review job={job} plan={plan} editor={editor} again={again} recordings={recordings} recordNext={recordNext || null} bar={{
          deleting: busy === "delete", onDelete: remove,
          // A make that stopped: back to where it got to, and on with it.
          onBack: madeStop ? () => setView("files") : undefined,
          next: job.status === "review" || job.status === "done" ? { label: <>{`Make ${count}`} <span aria-hidden>→</span></>, busy: busy === "render", run: make }
            : madeStop ? { label: goOn, busy: busy === "retry", run: retry }
            : undefined,
        }} />
      </Saves>}

      {/* Before the tracks are ID'd, once the recording's in, BeforeTracks has the bar; the review has its own. */}
      {job.status !== "recording" && !reviewing && !(before && job.status !== "new") && <ActionBar
        left={<>
          {/* ID'ing, or waiting to: Cancel puts the rip back as it was before “ID tracks”. */}
          {shown === "iding" && (
            <Button variant="quiet" onClick={() => act("cancel", () => api.cancel(id))} busy={busy === "cancel"}
              {...help(job.again ? "Stop ID'ing the tracks. The release and its tracks stay as they were."
                : "Stop ID'ing the tracks. The recording and its release info stay as they are, for “ID tracks” again.")}>
              Cancel
            </Button>
          )}
          {job.status === "rendering" && <p className="ml-1.5 text-sm text-mute">Recording waits while the files are made.</p>}
          {!active && (
            <Button variant="away" busy={busy === "delete"} onClick={remove}
              {...help(`${whatGoes(job)} Any files made stay where they are.`)}>
              Delete rip
            </Button>
          )}
        </>}
        right={<>
          {active && job.stage === "render" && (
            <Button variant="secondary" onClick={() => act("cancel", () => api.cancel(id))} busy={busy === "cancel"}>
              {stopLabel(rows && plan ? filesMade(rows.rows, plan.settings.output.formats.length, plan.one_file?.files ?? 0) : 0)}
            </Button>
          )}
          {/* A make that stopped: where it got to, and its review. */}
          {madeStop && plan && (
            <Button variant={job.status === "cancelled" ? "secondary" : "quiet"} onClick={() => setView("review")}>
              Back to review
            </Button>
          )}
          {stopped && !before && (
            <Button variant="primary" onClick={retry} busy={busy === "retry"}>{goOn}</Button>
          )}
          {job.status === "done" && <>
            <Button variant="quiet" onClick={() => setReport(true)}>View report</Button>
            {/* (With something unchecked, it's in the note that says so.) */}
            {plan && !unchecked(plan).length && <Button variant="quiet" onClick={() => setView("review")}>Back to review</Button>}
            <Button onClick={() => go("/")}>Next record <span aria-hidden>→</span></Button>
            <Button variant="primary" onClick={showFiles}><Icon name="folder" className="size-4" />Show files</Button>
          </>}
        </>} />}
      {confirmDelete.element}
    </div>
  );
}

// --- the files ------------------------------------------------------------------------------------

/** One of a rip's recordings that isn't where it was: says so, and where it was. In the Mac app, “Locate…” finds it
 * where it's gone (the same recording, by its checksum); a browser can't hand over a file's path, so there it can
 * only be put back. */
function MissingRecording({ job, recording, onFound }: { job: Job; recording: string; onFound: (job: Job) => void }) {
  const folder = folderOf(recording);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function locate() {
    setError(null);
    const path = await host.chooseFile("locate", folder);
    if (!path) return;
    setBusy(true);
    try {
      onFound(await api.locate(job.id, path));
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Callout title={`Can't find “${fileName(recording)}”.`}
      actions={host.native && <Button onClick={locate} busy={busy}>Locate…</Button>}>
      <p className="text-ink-2">
        It was in <span className="font-mono text-xs text-ink" {...help(folder)}>{pathText(folder)}</span>.
      </p>
      <p className="mt-2 text-ink-2">
        {host.native
          ? <>If it's been moved or renamed, “Locate…” finds it. If it's on a disk that isn't plugged in, plug it in.</>
          : <>Put it back there, or plug in the disk it's on, to hear it, ID its tracks or make its files.</>}
      </p>
      {error && <Warn small alert className="mt-2">{error}</Warn>}
    </Callout>
  );
}

/** The rip's recording is in a folder Leadertape isn't allowed to read (macOS refused it): the engine's sentence,
 * and in the app, System Settings, where it can be allowed. Allowed, the box goes by itself (the activity says so). */
function NotAllowed({ sentence }: { sentence: string }) {
  return (
    <Callout title={sentence} actions={host.native && <Button onClick={host.openFilesAndFoldersSettings}>Open System Settings</Button>} />
  );
}

/** Over the review of a rip whose files are made: "✓ Made · Music › Leadertape › … · [ View report ]". The folder
 * is the one the files went in (with several releases, the one their folders share); pressing it shows it in the
 * Finder, with the rip's files in it selected (or its releases' folders). It checks nothing: once made, the files are
 * the person's, to rename, move or delete. */
function MadeLine({ folder, onShow, onReport }: { folder: string; onShow: () => void; onReport: () => void }) {
  return (
    <p className="mb-4 flex min-w-0 items-center gap-x-3 text-sm text-mute">
      <Icon name="check" className="size-3.5 shrink-0" />
      <span>Made</span>
      <span aria-hidden>·</span>
      <PathButton path={folder} onShow={onShow} className="min-w-0 shrink text-ink-2" />
      <span aria-hidden>·</span>
      <button type="button" className={cx(BRACKETED, "shrink-0")} onClick={onReport}>
        <Brackets>View report</Brackets>
      </button>
    </p>
  );
}

/** A file or folder named in a sentence or a list, which shows it in the Finder when pressed (as `PathButton`, for
 * a folder on a line of its own). Not a `button`: one is a box, so a long folder's would be on lines of its own, and
 * the sentence's full stop alone under it. */
function ShownPath({ path, onShow, className, children }: {
  path: string; onShow: () => void; className?: string; children: string;
}) {
  return (
    <span role="button" tabIndex={0} onClick={onShow} {...help(`Show in Finder\n${path}`)}
      onKeyDown={(e) => {
        if (e.key !== "Enter" && e.key !== " ") return;
        e.preventDefault();
        onShow();
      }}
      className={cx("cursor-pointer underline-offset-4 decoration-1 hover:underline focus-visible:underline", className)}>
      {children}
    </span>
  );
}

/** Asked before Make files replaces files of the same names already where they go (from an earlier make, or
 * anything else there): "Replace" makes them, over those; "Cancel" leaves everything as it is. To look at them
 * first, or move them out of the way, the folder and each name show it in the Finder; the question stays open. */
function ReplaceFiles({ jobId, there, files, onCancel, onReplace }: {
  jobId: string; there: FilesThere | null; files: string; onCancel: () => void; onReplace: () => void;
}) {
  const n = there?.files.length ?? 0;
  const [error, setError] = useState<string | null>(null);      // here, as the page's own is behind this
  useEffect(() => setError(null), [there]);
  const show = (name?: string) => {
    setError(null);
    api.revealThere(jobId, name).catch((e) => setError(problem(e)));
  };
  return (
    <Modal open={there !== null} onClose={onCancel} title={`Replace ${n === 1 ? "file" : "files"}`} width="medium" footer={<>
      <p className="mr-auto text-xs text-mute">This writes new {files} from the rip's current settings.</p>
      <Button variant="quiet" onClick={onCancel}>Cancel</Button>
      <Button variant="sure" onClick={onReplace}>Replace</Button>
    </>}>
      <p className="text-sm leading-relaxed">
        {n === 1 ? "1 file with this name is" : `${n} files with these names are`} already
        in {there && <ShownPath path={there.path} onShow={() => show()} className="font-medium">{pathText(there.path)}</ShownPath>}. Replace {n === 1 ? "it" : "them"}?
      </p>
      <ul aria-label="Files already there" className="mt-3 max-h-48 overflow-y-auto border-t border-line py-1.5 text-xs text-ink-2">
        {there?.files.map((f) => (
          <li key={f} className="flex">
            <ShownPath path={`${there.path}/${f}`} onShow={() => show(f)} className="min-w-0 truncate py-0.5">{f}</ShownPath>
          </li>
        ))}
      </ul>
      {error && <Warn alert className="mt-3">{error}</Warn>}
    </Modal>
  );
}
