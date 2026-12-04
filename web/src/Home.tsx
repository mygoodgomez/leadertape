// Home: start a rip from the to-process folder, and see recent rips.

import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { ACTIVE, api, type InboxFile, type Job, type Settings, type System } from "./api";
import { go } from "./nav";
import { Button, Cover, Icon, Section, Spinner, StatusChip, cx, duration, size, when } from "./ui";

const CLEAN_NAMES: Record<Settings["clean"], string> = {
  none: "no cleanup", light: "light cleanup", standard: "standard cleanup", heavy: "heavy cleanup",
};

export function Home() {
  const [inbox, setInbox] = useState<InboxFile[] | null>(null);
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [system, setSystem] = useState<System | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [i, j] = await Promise.all([api.inbox(), api.jobs()]);
      setInbox(i);
      setJobs(j);
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    refresh();
    api.system().then(setSystem).catch(() => {});
    const t = setInterval(() => api.jobs().then(setJobs).catch(() => {}), 3000);
    return () => clearInterval(t);
  }, [refresh]);

  return (
    <>
      <header className="flex items-center justify-between">
        <h1 className="text-lg font-semibold tracking-tight">vinylrip</h1>
        <div className="flex items-center gap-4">
          {system && <Health system={system} />}
          <a href="#/settings" className="text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100">Settings</a>
        </div>
      </header>
      {error && <p className="mt-6 text-sm text-red-600">{error}</p>}
      <NewRip inbox={inbox} jobs={jobs} onChanged={refresh} />
      <Recent jobs={jobs} onDelete={async (j) => {
        try {
          await api.remove(j.id);
        } catch (e) {
          setError((e as Error).message);
        }
        refresh();
      }} />
    </>
  );
}

function Health({ system }: { system: System }) {
  const missing = [
    !system.ffmpeg && "ffmpeg isn't installed (brew install ffmpeg)",
    !system.claude && "Claude Code isn't installed or isn't on the PATH",
  ].filter(Boolean) as string[];
  const plugin = system.pedalboard && Object.values(system.plugins).every(Boolean);
  const title = [
    `ffmpeg ${system.ffmpeg ? "✓" : "missing"}`,
    `Claude ${system.claude ? "✓" : "missing"}`,
    `the plugins ${plugin ? "✓" : "not found, ffmpeg is used instead"}`,
    `${system.free_gb} GB free`,
  ].join(" · ");
  return (
    <div className="flex items-center gap-2 text-xs text-zinc-500" title={title}>
      <span className={cx("size-1.5 rounded-full", missing.length ? "bg-red-500" : "bg-emerald-500")} />
      {missing.length ? missing.join("; ") : `Ready · ${system.free_gb} GB free`}
    </div>
  );
}

/** The first `n` files, plus the chosen one if it's further down (such as an older file just added again). */
function shown(files: InboxFile[], chosen: InboxFile | undefined, n: number) {
  const first = files.slice(0, n);
  return chosen && !first.includes(chosen) ? [...first, chosen] : first;
}

function RemoveFile({ name, onRemove, className }: { name: string; onRemove: (name: string) => void; className?: string }) {
  return <RemoveButton label={`Remove ${name}`} title="Remove (moves it to the Trash)" onClick={() => onRemove(name)} className={className} />;
}

function RemoveButton({ label, title, onClick, className }: { label: string; title: string; onClick: () => void; className?: string }) {
  return (
    <button type="button" onClick={onClick} aria-label={label} title={title}
      className={cx("grid size-7 shrink-0 place-items-center rounded-md text-zinc-400 hover:bg-zinc-100 hover:text-red-600 dark:hover:bg-zinc-800 dark:hover:text-red-400", className)}>
      <Icon name="close" className="size-3.5" />
    </button>
  );
}

function NewRip({ inbox, jobs, onChanged }: { inbox: InboxFile[] | null; jobs: Job[] | null; onChanged: () => void }) {
  const recordings = inbox?.filter((f) => f.kind === "recording") ?? [];
  const screenshots = inbox?.filter((f) => f.kind === "screenshot") ?? [];
  const [recording, setRecording] = useState<string | null>(null);
  const [screenshot, setScreenshot] = useState<string | null>(null);
  const [defaults, setDefaults] = useState<Pick<Settings, "clean" | "loud" | "loud_target" | "loud_max_gr_db"> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [upload, setUpload] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  // New rips start with the cleanup and loudness from Settings; they're adjusted while reviewing.
  useEffect(() => {
    api.settings().then((s) => setDefaults({ clean: s.clean, loud: s.loud, loud_target: s.loud_target, loud_max_gr_db: s.loud_max_gr_db })).catch(() => {});
  }, []);

  // The newest of each is chosen until you pick another, as the CLI does.
  const rec = recordings.find((f) => f.name === recording) ?? recordings[0];
  const shot = screenshots.find((f) => f.name === screenshot) ?? screenshots[0];

  async function add(files: File[]) {
    if (!files.length) return;
    setError(null);
    setNotice(null);
    setUpload(0);
    try {
      const { saved, already = [] } = await api.upload(files, setUpload);
      if (already.length) {
        setNotice(`${already.map((n) => `“${n}”`).join(" and ")} ${already.length === 1 ? "was" : "were"} already in the to-process folder, so ${already.length === 1 ? "it's" : "they're"} chosen rather than added again.`);
      }
      for (const name of saved) {
        if (/\.(aiff?)$/i.test(name)) setRecording(name);
        else if (/\.(png|jpe?g|heic)$/i.test(name)) setScreenshot(name);
      }
      onChanged();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setUpload(null);
    }
  }

  async function remove(name: string) {
    setError(null);
    setNotice(null);
    const users = (jobs ?? []).filter((j) => [j.recording, j.screenshot, j.tracklist].includes(name));
    const busy = users.find((j) => ["queued", "analysing", "rendering", "review"].includes(j.status));
    if (busy) {
      setError(`“${busy.title ?? busy.recording}” is using ${name}. Finish or delete that rip first.`);
      return;
    }
    try {
      await api.removeInboxFile(name);
      if (recording === name) setRecording(null);
      if (screenshot === name) setScreenshot(null);
    } catch (e) {
      setError((e as Error).message);
    }
    onChanged();
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    add(Array.from(e.dataTransfer.files));
  }

  async function startRip() {
    if (!rec || !shot) return;
    setBusy(true);
    setError(null);
    try {
      const job = await api.start({
        recording: rec.name, screenshot: shot.name, start: "0",
        ...(defaults ?? { clean: "none", loud: false, loud_target: -9.5, loud_max_gr_db: 4 }),
      });
      go(`/rip/${job.id}`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <section
      className={cx("relative mt-10 rounded-2xl ring-1 transition-colors",
        dragging ? "bg-accent-soft/60 ring-2 ring-accent dark:bg-accent/10" : "ring-zinc-200 dark:ring-zinc-800")}
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false); }}
      onDrop={onDrop}
    >
      <div className="flex items-center justify-between gap-4 px-5 pt-5 sm:px-6">
        <h2 className="text-base font-semibold">New rip</h2>
        <input ref={fileInput} type="file" multiple hidden accept=".aif,.aiff,.png,.jpg,.jpeg,.heic"
          onChange={(e) => { add(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
        <Button variant="ghost" onClick={() => fileInput.current?.click()} disabled={upload !== null}>
          <Icon name="upload" /> Add files
        </Button>
      </div>
      <p className="px-5 text-sm text-zinc-500 sm:px-6">
        Drop a recording and a screenshot of its tracklist here, or put them in the to-process folder.
      </p>
      {notice && <p className="mx-5 mt-3 rounded-lg bg-zinc-50 px-3 py-2 text-sm text-zinc-600 sm:mx-6 dark:bg-zinc-900 dark:text-zinc-400">{notice}</p>}

      {upload !== null && (
        <div className="mx-5 mt-4 sm:mx-6">
          <div className="flex justify-between text-xs text-zinc-500"><span>Adding files…</span><span className="tabular">{Math.round(upload * 100)}%</span></div>
          <div className="mt-1.5 h-1 overflow-hidden rounded-full bg-zinc-100 dark:bg-zinc-800">
            <div className="h-full bg-accent transition-[width]" style={{ width: `${upload * 100}%` }} />
          </div>
        </div>
      )}

      <div className="mt-6 grid gap-6 px-5 sm:grid-cols-[1fr_auto] sm:px-6">
        <div className="min-w-0">
          <Label>Recording</Label>
          {inbox === null ? <Loading /> : recordings.length === 0 ? (
            <Empty>No recordings yet (.aif)</Empty>
          ) : (
            <div className="space-y-1" role="radiogroup" aria-label="Recording">
              {shown(recordings, rec, 5).map((f) => (
                <div key={f.name} className={cx("flex items-center rounded-lg ring-1 transition-colors",
                  rec?.name === f.name ? "ring-2 ring-accent" : "ring-zinc-200 hover:bg-zinc-50 dark:ring-zinc-800 dark:hover:bg-zinc-900")}>
                  <button type="button" role="radio" aria-checked={rec?.name === f.name}
                    onClick={() => setRecording(f.name)}
                    className="flex min-w-0 flex-1 items-center gap-3 py-2 pl-3 text-left">
                    <span className="min-w-0 flex-1 truncate text-sm">{f.name}</span>
                    <span className="tabular shrink-0 text-xs text-zinc-500">
                      {f.duration ? duration(f.duration) : size(f.size)}
                      {f.date ? ` · ${f.date}` : ""}
                    </span>
                  </button>
                  <RemoveFile name={f.name} onRemove={remove} className="mx-1.5" />
                </div>
              ))}
            </div>
          )}
        </div>
        <div>
          <Label>Tracklist screenshot</Label>
          {inbox === null ? <Loading /> : screenshots.length === 0 ? (
            <Empty>No screenshots yet</Empty>
          ) : (
            <div className="flex gap-2 sm:flex-col" role="radiogroup" aria-label="Screenshot">
              {shown(screenshots, shot, 3).map((f) => (
                <div key={f.name} className="relative w-fit">
                  <button type="button" role="radio" aria-checked={shot?.name === f.name} title={f.name}
                    onClick={() => setScreenshot(f.name)}
                    className={cx("block overflow-hidden rounded-lg ring-1 transition",
                      shot?.name === f.name ? "ring-2 ring-accent" : "opacity-60 ring-zinc-200 hover:opacity-100 dark:ring-zinc-800")}>
                    <img src={api.inboxImageUrl(f.name)} alt={f.name} className="h-24 w-36 bg-zinc-50 object-cover object-top dark:bg-zinc-900" />
                  </button>
                  <RemoveFile name={f.name} onRemove={remove}
                    className="absolute top-1.5 right-1.5 size-6 bg-white/90 shadow-sm ring-1 ring-zinc-200 hover:bg-white dark:bg-zinc-900/90 dark:ring-zinc-700 dark:hover:bg-zinc-900" />
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="mt-8 flex items-center justify-end gap-4 rounded-b-2xl bg-zinc-50 px-5 py-4 sm:px-6 dark:bg-zinc-900/60">
        {error ? <p className="mr-auto text-sm text-red-600 dark:text-red-400">{error}</p> : defaults && (
          <p className="mr-auto text-xs text-zinc-500">
            Starts with {CLEAN_NAMES[defaults.clean]} and {defaults.loud ? `loudness raised to ${defaults.loud_target} LUFS (at most ${defaults.loud_max_gr_db} dB of limiting)` : "peaks at −1 dB"},
            as in <a href="#/settings" className="underline underline-offset-2 hover:text-zinc-900 dark:hover:text-zinc-100">Settings</a>.
            You can change both while reviewing.
          </p>
        )}
        <Button variant="primary" onClick={startRip} busy={busy} disabled={!rec || !shot}>
          Find tracks
        </Button>
      </div>
    </section>
  );
}

function Label({ children }: { children: React.ReactNode }) {
  return <div className="mb-2 text-xs font-medium tracking-wide text-zinc-500 uppercase">{children}</div>;
}

function Empty({ children }: { children: React.ReactNode }) {
  return <div className="rounded-lg border border-dashed border-zinc-200 px-3 py-6 text-center text-sm text-zinc-400 dark:border-zinc-800">{children}</div>;
}

function Loading() {
  return <div className="flex h-12 items-center text-zinc-400"><Spinner /></div>;
}

function Recent({ jobs, onDelete }: { jobs: Job[] | null; onDelete: (j: Job) => void }) {
  if (!jobs?.length) return null;
  return (
    <Section title="Recent rips">
      <ul className="divide-y divide-zinc-100 dark:divide-zinc-800/70">
        {jobs.slice(0, 30).map((j) => (
          <li key={j.id} className="flex items-center gap-1">
            <a href={`#/rip/${j.id}`} className="-ml-3 flex min-w-0 flex-1 items-center gap-4 rounded-lg px-3 py-3 hover:bg-zinc-50 dark:hover:bg-zinc-900/60">
              <Cover url={j.art_url} className="size-10" />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium">{j.title ?? j.recording}</div>
                <div className="truncate text-xs text-zinc-500">
                  {when(j.created)}
                  {j.tracks ? ` · ${j.tracks} track${j.tracks === 1 ? "" : "s"}` : ""}
                  {j.to_check ? ` · ${j.to_check} to check` : ""}
                </div>
              </div>
              <StatusChip status={j.status} />
            </a>
            {/* A running rip has to be stopped first; the others go to the Trash (Put Back restores them). */}
            {ACTIVE.includes(j.status) ? <span className="size-7 shrink-0" /> : (
              <RemoveButton label={`Delete ${j.title ?? j.recording}`} onClick={() => onDelete(j)}
                title="Delete this rip from the list (moves it to the Trash). The recording and any MP3s stay where they are." />
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}
