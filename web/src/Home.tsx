// Home: start a rip from the to-process folder, and see recent rips.

import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { api, type InboxFile, type Job, type Settings, type System } from "./api";
import { go } from "./nav";
import { Button, Cover, Icon, Section, Segmented, Spinner, StatusChip, Switch, cx, duration, size, when } from "./ui";

const CLEAN_HINTS: Record<Settings["clean"], string> = {
  none: "The audio is left exactly as recorded.",
  light: "Removes rumble below 20 Hz and only the most obvious clicks.",
  standard: "Removes rumble and clicks. Drums are left alone.",
  heavy: "Also reduces crackle and surface hiss. For worn records.",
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
      <Recent jobs={jobs} />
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
  return (
    <button type="button" onClick={() => onRemove(name)} aria-label={`Remove ${name}`} title="Remove (moves it to the Trash)"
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
  const [start, setStart] = useState("");
  const [cleanup, setCleanup] = useState<Settings["clean"]>("none");
  const [loud, setLoud] = useState(false);
  const [target, setTarget] = useState(-9.5);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [upload, setUpload] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  // New rips start with the defaults from Settings.
  useEffect(() => {
    api.settings().then((s) => {
      setCleanup(s.clean);
      setLoud(s.loud);
      setTarget(s.loud_target);
    }).catch(() => {});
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
    const made = users.length
      ? `\n\n${users.map((j) => `“${j.title ?? j.recording}”`).join(", ")} ${users.length === 1 ? "was" : "were"} made from it. Without it, ${users.length === 1 ? "that rip's" : "their"} MP3s can't be changed or made again.`
      : "";
    if (!confirm(`Remove “${name}” from the to-process folder? It's moved to the Trash.${made}`)) return;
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
        recording: rec.name, screenshot: shot.name, start: start.trim() || "0",
        clean: cleanup, loud, loud_target: target,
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

      <div className="mt-8 space-y-6 border-t border-zinc-100 px-5 pt-6 sm:px-6 dark:border-zinc-800/70">
        <Row label="Cleanup" hint={CLEAN_HINTS[cleanup]}>
          <Segmented label="Cleanup" value={cleanup} onChange={setCleanup}
            options={[{ value: "none", label: "None" }, { value: "light", label: "Light" },
              { value: "standard", label: "Standard" }, { value: "heavy", label: "Heavy" }]} />
        </Row>
        <Row label="Loudness" hint={loud ? "Raised towards the target, with a limiter on the peaks. Most club tracks are around −9 LUFS."
          : "Each track is set so its loudest peak is at −1 dB."}>
          <div className="flex items-center gap-3">
            <Switch label="Raise loudness" checked={loud} onChange={setLoud} />
            {loud && (
              <label className="flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-400">
                <input type="number" step={0.5} min={-20} max={-5} value={target}
                  onChange={(e) => setTarget(Number(e.target.value))}
                  className="tabular h-8 w-20 rounded-md bg-white px-2 text-right ring-1 ring-zinc-200 dark:bg-zinc-900 dark:ring-zinc-700" />
                LUFS
              </label>
            )}
          </div>
        </Row>
        <Row label="Start at" hint="Skip a false start. Leave empty to use the whole recording.">
          <input value={start} onChange={(e) => setStart(e.target.value)} placeholder="0:00.000"
            className="tabular h-8 w-28 rounded-md bg-white px-2 text-sm ring-1 ring-zinc-200 placeholder:text-zinc-400 dark:bg-zinc-900 dark:ring-zinc-700" />
        </Row>
      </div>

      <div className="mt-8 flex items-center justify-end gap-4 rounded-b-2xl bg-zinc-50 px-5 py-4 sm:px-6 dark:bg-zinc-900/60">
        {error && <p className="mr-auto text-sm text-red-600 dark:text-red-400">{error}</p>}
        <Button variant="primary" onClick={startRip} busy={busy} disabled={!rec || !shot}>
          Find tracks
        </Button>
      </div>
    </section>
  );
}

function Row({ label, hint, children }: { label: string; hint: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-2 sm:grid-cols-[7rem_1fr] sm:items-start">
      <div className="pt-1.5 text-sm font-medium">{label}</div>
      <div>
        {children}
        <p className="mt-1.5 text-xs text-zinc-500">{hint}</p>
      </div>
    </div>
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

function Recent({ jobs }: { jobs: Job[] | null }) {
  if (!jobs?.length) return null;
  return (
    <Section title="Recent rips">
      <ul className="divide-y divide-zinc-100 dark:divide-zinc-800/70">
        {jobs.slice(0, 30).map((j) => (
          <li key={j.id}>
            <a href={`#/rip/${j.id}`} className="-mx-3 flex items-center gap-4 rounded-lg px-3 py-3 hover:bg-zinc-50 dark:hover:bg-zinc-900/60">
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
          </li>
        ))}
      </ul>
    </Section>
  );
}
