// A rip's recordings, listed when there's more than one, and the row that adds the next: a side recorded now, or a file.

import { useRef, useState, type ReactNode } from "react";
import { ACTIVE, api, problem, type Job } from "./api";
import { duration, fileName } from "./format";
import { host } from "./host";
import { AUDIO, movedUp, without } from "./joined";
import { Button, cx, help, Spinner, Warn } from "./ui";

/** What a rip's page does as its recordings change: `onJob`, the rip as it is then; `onRecord`, the next side's to be
 * recorded (undefined while its box is open). */
export interface RecordingActions { onJob: (job: Job) => void; onRecord?: () => void }

/** Whether a recording can be added to the rip, or taken out of it: not while it's working. */
export function canChange(job: Job): boolean {
  return job.recordings.length > 0 && !ACTIVE.includes(job.status) && job.status !== "recording";
}

/** The row under a rip's recording, in the same words however many it has. A recording dropped on it is added too. */
export function AddRecording({ job, actions }: { job: Job; actions: RecordingActions }) {
  const [over, setOver] = useState(false);
  const [adding, setAdding] = useState<number | null>(null);       // how much of a file is copied in, 0–1
  const [error, setError] = useState<string | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const holdsFiles = (e: React.DragEvent) => e.dataTransfer.types.includes("Files");

  async function add(recording: () => Promise<string | null>) {
    setError(null);
    try {
      const path = await recording();
      if (path) actions.onJob(await api.addRecording(job.id, path));
    } catch (e) {
      setError(problem(e));
    } finally {
      setAdding(null);
    }
  }
  /** A file dropped, or chosen in a browser: used where it is in the Mac app, copied in from a browser. */
  const take = (files: File[]) => add(async () => {
    const file = files.find((f) => AUDIO.test(f.name));
    if (!file) throw new Error(files.length ? `“${files[0].name}” isn't a recording Leadertape can use (WAV, AIFF, FLAC or MP3).` : "Drop the file itself, from the Finder.");
    if (files.length > 1) throw new Error("Add one recording at a time, in order.");
    return recordingPath(file, setAdding);
  });
  const choose = () => (host.native ? add(() => host.chooseFile("open")) : input.current?.click());

  return (
    <div data-testid="add-recording" className={cx("border border-dashed px-[19px] py-[11px] text-sm", over ? "border-accent" : "border-transparent")}
      onDragOver={(e) => { if (holdsFiles(e)) { e.preventDefault(); e.dataTransfer.dropEffect = "copy"; setOver(true); } }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node | null)) setOver(false); }}
      onDrop={(e) => { e.preventDefault(); setOver(false); void take(Array.from(e.dataTransfer.files)); }}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <p className="min-w-0 flex-[1_1_20rem] text-mute">
          <strong className="text-ink">Recorded one side at a time?</strong> Add the next side to this rip: the release is fitted
          across the recordings, in order. Or drop a file here.
        </p>
        <div className="flex shrink-0 items-center gap-2">
          {adding !== null
            ? <span role="status" className="text-mute">Adding the recording <span className="tabular">{Math.round(adding * 100)}%</span><Spinner /></span>
            : <>
              <Button disabled={!actions.onRecord} onClick={actions.onRecord}>Record the next side</Button>
              <Button variant="quiet" onClick={choose}>Choose a file</Button>
            </>}
        </div>
      </div>
      <input ref={input} type="file" accept=".aif,.aiff,.wav,.flac,.mp3" hidden aria-label="Choose the next side's file"
        onChange={(e) => { const files = Array.from(e.target.files ?? []); e.target.value = ""; if (files.length) void take(files); }} />
      {error && <Warn alert small className="mt-2">{error}</Warn>}
    </div>
  );
}

/** What the server knows a file by: in the Mac app, where it was dropped from; from a browser, its name in the Recordings
 * folder, copied there. */
export async function recordingPath(file: File, onProgress: (fraction: number) => void): Promise<string> {
  if (host.native) {
    const path = (await host.dropped())?.find((p) => fileName(p) === file.name);
    if (!path) throw new Error(`Leadertape couldn't tell where “${file.name}” was dropped from. Use “Choose a file” instead.`);
    return path;
  }
  onProgress(0);
  const { saved, already = [] } = await api.upload([file], onProgress);
  return saved[0] ?? already[0];
}

/** The recordings in order, a row each: its number, its name and how long it is, in what `row` makes of that (with its
 * waveform, where it isn't the review's); and Move up and Remove, while they can be changed. */
export function RecordingList({ job, onJob, row }: {
  job: Job; onJob?: (job: Job) => void; row?: (n: number, called: ReactNode) => ReactNode;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const paths = job.recordings.map((r) => r.path);
  async function arrange(to: string[]) {
    setBusy(true);
    setError(null);
    try {
      onJob?.(await api.arrangeRecordings(job.id, to));
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(false);
    }
  }
  const change = onJob && canChange(job) && paths.length > 1;
  const called = (n: number) => {
    const { name, length } = job.recordings[n];
    return (
      <div className={cx("flex min-w-0 flex-col justify-center gap-0.5 py-2", row ? "w-[210px] shrink-0 border-r border-line px-4" : "flex-1 px-5")}>
        <p className="flex justify-between gap-3"><span className="caps">Recording {n + 1}</span>
          {length !== null && <span className="tabular text-xs text-mute">{duration(length)}</span>}</p>
        <p className="truncate text-sm" {...help(name, true)}>{name}</p>
      </div>
    );
  };
  return (
    <>
      <ol aria-label="Recordings">
        {job.recordings.map((r, n) => (
          <li key={r.path} aria-label={`Recording ${n + 1}`} className="flex items-stretch border-b border-line last:border-b-0">
            {row ? row(n, called(n)) : called(n)}
            {change && (
              <div className="flex w-[116px] shrink-0 flex-col items-end justify-center px-2">
                {n > 0 && <Button variant="quiet" small disabled={busy} aria-label={`Move recording ${n + 1} up`} onClick={() => arrange(movedUp(paths, n))}
                  {...help("Puts it before the one above it: the release is fitted across them in this order")}>Move up</Button>}
                <Button variant="quiet" small disabled={busy} aria-label={`Remove recording ${n + 1}`} onClick={() => arrange(without(paths, n))}
                  {...help("Takes it out of this rip. The file stays where it is, to be added again.")}>Remove</Button>
              </div>
            )}
          </li>
        ))}
      </ol>
      {error && <Warn alert small className="mx-5 my-2">{error}</Warn>}
    </>
  );
}
