// Home: start a rip from a recording and its tracklist, and see recent rips.

import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { ACTIVE, api, type InboxFile, type Job, type Settings, type System, type TracklistCheck } from "./api";
import { go } from "./nav";
import { Button, Cover, Icon, Section, Segmented, Spinner, StatusChip, Tip, cx, duration, size, when } from "./ui";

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
      <NewRip inbox={inbox} onChanged={refresh} />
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

const EXAMPLE = `Artist: DJ Chupacabra
Album: Modem

A1  Modem            5:41
A2  Second Track     6:02
B1  Another One      4:30`;

const FORMAT_TIP = "Artist: and Album: apply to the tracks below them; a new Album: partway down starts another release. " +
  "For a compilation, leave out Artist: and write each track as “Artist – Title”. Cat: gives the catalogue number. " +
  "Lines starting with # are ignored.";

const RECORDING = ".aif,.aiff,.wav,.flac,.mp3";
const ACCEPT = { all: `${RECORDING},.png,.jpg,.jpeg,.heic,.txt`, recording: RECORDING, screenshot: ".png,.jpg,.jpeg,.heic" };

type Source = "screenshot" | "text";

/** One recording and its tracklist. Files a rip has used leave it; others wait under "other files". */
function NewRip({ inbox, onChanged }: { inbox: InboxFile[] | null; onChanged: () => void }) {
  const [recording, setRecording] = useState<string | null>(null);
  const [screenshot, setScreenshot] = useState<string | null>(null);
  const [source, setSource] = useState<Source>("screenshot");
  const [text, setText] = useState("");
  const [textFrom, setTextFrom] = useState<{ name: string; text: string } | null>(null);   // a .txt in the to-process folder
  const [check, setCheck] = useState<TracklistCheck | null>(null);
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

  // Whether vinylrip reads the text itself, or Claude will.
  useEffect(() => {
    if (source !== "text" || !text.trim()) { setCheck(null); return; }
    let live = true;
    const t = setTimeout(() => api.checkTracklist(text).then((c) => live && setCheck(c)).catch(() => {}), 250);
    return () => { live = false; clearTimeout(t); };
  }, [text, source]);

  const free = inbox?.filter((f) => !f.used_by) ?? [];
  // The file chosen (even one a rip has used, added again to rip again), else the newest not yet used.
  const pick = (kind: InboxFile["kind"], name: string | null) =>
    (name ? inbox?.find((f) => f.kind === kind && f.name === name) : undefined) ?? free.find((f) => f.kind === kind);
  const rec = pick("recording", recording);
  const shot = pick("screenshot", screenshot);
  const hasText = text.trim() !== "";
  const others = free.filter((f) => f !== rec && !(source === "screenshot" && f === shot)
    && !(source === "text" && f.name === textFrom?.name));
  const missing = !rec ? "Add the recording first." : source === "screenshot" ? (!shot && "Add a screenshot of the tracklist first.")
    : (!hasText && "Paste the tracklist first.");

  function choose(which: keyof typeof ACCEPT) {
    if (!fileInput.current) return;
    fileInput.current.accept = ACCEPT[which];
    fileInput.current.click();
  }

  function useText(value: string, from: { name: string; text: string } | null = null) {
    setText(value);
    setTextFrom(from);
    setSource("text");
  }

  async function add(files: File[]) {
    if (!files.length) return;
    setError(null);
    setNotice(null);
    // A text tracklist goes in the text box: it needn't be in the to-process folder.
    const texts = files.filter((f) => /\.txt$/i.test(f.name));
    if (texts.length) useText(await texts[0].text());
    files = files.filter((f) => !texts.includes(f));
    if (!files.length) return;
    setUpload(0);
    try {
      const { saved, already = [] } = await api.upload(files, setUpload);
      if (already.length) {
        setNotice(`${already.map((n) => `“${n}”`).join(" and ")} ${already.length === 1 ? "was" : "were"} already in the to-process folder, so ${already.length === 1 ? "it's" : "they're"} chosen rather than added again.`);
      }
      for (const name of saved) {
        if (/\.(aiff?|wav|flac|mp3)$/i.test(name)) setRecording(name);
        else if (/\.(png|jpe?g|heic)$/i.test(name)) {
          setScreenshot(name);
          setSource("screenshot");
        }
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
    try {
      await api.removeInboxFile(name);
      if (recording === name) setRecording(null);
      if (screenshot === name) setScreenshot(null);
      if (textFrom?.name === name) setTextFrom(null);
    } catch (e) {
      setError((e as Error).message);
    }
    onChanged();
  }

  async function use(f: InboxFile) {
    setError(null);
    if (f.kind === "recording") setRecording(f.name);
    else if (f.kind === "screenshot") {
      setScreenshot(f.name);
      setSource("screenshot");
    } else {
      try {
        const t = await api.inboxText(f.name);
        useText(t, { name: f.name, text: t });
      } catch (e) {
        setError((e as Error).message);
      }
    }
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    const files = Array.from(e.dataTransfer.files);
    const dropped = e.dataTransfer.getData("text/plain");
    if (!files.length && dropped.trim()) useText(dropped);        // text dragged from a web page
    else add(files);
  }

  async function startRip() {
    if (missing || !rec) return;
    setBusy(true);
    setError(null);
    const tracklist = source === "screenshot" ? { screenshot: shot!.name }
      : textFrom && textFrom.text === text ? { tracklist: textFrom.name } : { tracklist_text: text };
    try {
      const job = await api.start({
        recording: rec.name, start: "0", ...tracklist,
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
        <input ref={fileInput} type="file" multiple hidden
          onChange={(e) => { add(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
        <Button variant="ghost" onClick={() => choose("all")} disabled={upload !== null}>
          <Icon name="upload" /> Add files
        </Button>
      </div>
      <p className="px-5 text-sm text-zinc-500 sm:px-6">
        Drop a recording and its tracklist here, or put them in the to-process folder.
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

      <div className="mt-6 space-y-6 px-5 sm:px-6">
        <div>
          <div className="mb-2 flex items-center justify-between gap-4">
            <Label className="mb-0">Tracklist</Label>
            <Segmented small label="Tracklist as" value={source} onChange={setSource} options={[
              { value: "screenshot", label: "Screenshot", hint: "A screenshot of the tracklist, read by Claude" },
              { value: "text", label: "Text", hint: "The tracklist as text, typed or pasted" },
            ]} />
          </div>
          {inbox === null ? <Loading /> : source === "screenshot" ? (
            shot ? (
              <div className="relative overflow-hidden rounded-xl bg-zinc-50 ring-1 ring-zinc-200 dark:bg-zinc-900 dark:ring-zinc-800">
                <a href={api.inboxImageUrl(shot.name)} target="_blank" rel="noreferrer" title={`${shot.name} (opens full size)`}>
                  <img src={api.inboxImageUrl(shot.name)} alt={`Tracklist screenshot ${shot.name}`}
                    className="mx-auto block max-h-[28rem] max-w-full object-contain" />
                </a>
                <RemoveFile name={shot.name} onRemove={remove}
                  className="absolute top-2 right-2 bg-white/90 shadow-sm ring-1 ring-zinc-200 hover:bg-white dark:bg-zinc-900/90 dark:ring-zinc-700 dark:hover:bg-zinc-900" />
              </div>
            ) : (
              <DropSlot tall onClick={() => choose("screenshot")}>
                <Icon name="image" className="size-5 text-zinc-400" />
                <span>Drop a screenshot of the tracklist here, or click to choose one</span>
                <span className="text-xs text-zinc-400">No screenshot? Switch to Text and paste the tracklist.</span>
              </DropSlot>
            )
          ) : (
            <>
              <textarea value={text} onChange={(e) => setText(e.target.value)} placeholder={EXAMPLE} spellCheck={false}
                aria-label="Tracklist as text" rows={9}
                className="block w-full resize-y rounded-xl bg-white px-3.5 py-3 font-mono text-[13px] leading-relaxed ring-1 ring-zinc-200 placeholder:text-zinc-400 focus:ring-2 focus:ring-accent focus:outline-none dark:bg-zinc-950 dark:ring-zinc-800 dark:placeholder:text-zinc-600" />
              <div className="mt-1.5 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-xs text-zinc-500">
                <span>
                  <Tip tip={FORMAT_TIP}>Artist: and Album: lines, then one track per line</Tip>; the position and length are optional.
                  {" "}Anything else, such as a tracklist copied from Discogs, is read by Claude.
                </span>
                {check && (check.readable ? (
                  <span className="inline-flex items-center gap-1 text-emerald-700 dark:text-emerald-400">
                    <Icon name="check" className="size-3.5" />
                    {check.tracks} track{check.tracks === 1 ? "" : "s"} · {check.releases.join(", ")}
                  </span>
                ) : (
                  <span title={check.problem}>Claude will read this</span>
                ))}
              </div>
            </>
          )}
        </div>

        <div>
          <Label>Recording</Label>
          {inbox === null ? <Loading /> : rec ? (
            <>
              <div className="flex items-center gap-3 rounded-xl py-2 pr-1.5 pl-3.5 ring-1 ring-zinc-200 dark:ring-zinc-800">
                <Icon name="note" className="size-4 shrink-0 text-zinc-400" />
                <span className="min-w-0 flex-1 truncate text-sm font-medium">{rec.name}</span>
                <span className="tabular shrink-0 text-xs text-zinc-500">{meta(rec)}</span>
                <RemoveFile name={rec.name} onRemove={remove} />
              </div>
              {rec.used_by && (
                <p className="mt-1.5 text-xs text-zinc-500">
                  There's already <a href={`#/rip/${rec.used_by}`} className="underline underline-offset-2 hover:text-zinc-900 dark:hover:text-zinc-100">a rip of this recording</a>; this starts another.
                </p>
              )}
            </>
          ) : (
            <DropSlot onClick={() => choose("recording")}>Drop the recording here (AIFF, WAV, FLAC or MP3), or click to choose it</DropSlot>
          )}
        </div>

        {others.length > 0 && <Others files={others} onUse={use} onRemove={remove} />}
      </div>

      <div className="mt-8 flex items-center justify-end gap-4 rounded-b-2xl bg-zinc-50 px-5 py-4 sm:px-6 dark:bg-zinc-900/60">
        {error ? <p className="mr-auto text-sm text-red-600 dark:text-red-400">{error}</p> : defaults && (
          <p className="mr-auto text-xs text-zinc-500">
            Starts with {CLEAN_NAMES[defaults.clean]} and {defaults.loud ? `loudness raised to ${defaults.loud_target} LUFS (at most ${defaults.loud_max_gr_db} dB of limiting)` : "peaks at −1 dB"},
            as in <a href="#/settings" className="underline underline-offset-2 hover:text-zinc-900 dark:hover:text-zinc-100">Settings</a>.
            You can change both while reviewing.
          </p>
        )}
        <span title={missing || undefined} className="shrink-0">
          <Button variant="primary" onClick={startRip} busy={busy} disabled={!!missing}>
            Find tracks
          </Button>
        </span>
      </div>
    </section>
  );
}

function meta(f: InboxFile): string {
  if (f.kind === "recording" && f.duration) return `${duration(f.duration)}${f.date ? ` · ${f.date}` : ""}`;
  return `${size(f.size)} · ${when(new Date(f.modified * 1000).toISOString())}`;
}

/** An empty slot: a drop target that also opens the file chooser. */
function DropSlot({ children, onClick, tall = false }: { children: React.ReactNode; onClick: () => void; tall?: boolean }) {
  return (
    <button type="button" onClick={onClick}
      className={cx("flex w-full flex-col items-center justify-center gap-1.5 rounded-xl border border-dashed border-zinc-300 px-4 text-center text-sm text-zinc-500",
        "hover:border-zinc-400 hover:bg-zinc-50 dark:border-zinc-700 dark:hover:border-zinc-600 dark:hover:bg-zinc-900", tall ? "h-48" : "h-12")}>
      {children}
    </button>
  );
}

/** Files in the to-process folder that no rip has used and that aren't chosen: out of the way until wanted. */
function Others({ files, onUse, onRemove }: { files: InboxFile[]; onUse: (f: InboxFile) => void; onRemove: (name: string) => void }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button" onClick={() => setOpen(!open)} aria-expanded={open}
        className="text-xs text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100">
        {files.length} other file{files.length === 1 ? "" : "s"} in the to-process folder · <span className="underline underline-offset-2">{open ? "Hide" : "Show"}</span>
      </button>
      {open && (
        <ul className="mt-2 divide-y divide-zinc-100 rounded-xl ring-1 ring-zinc-200 dark:divide-zinc-800/70 dark:ring-zinc-800">
          {files.map((f) => (
            <li key={f.name} className="flex items-center gap-3 py-1.5 pr-1.5 pl-3">
              {f.kind === "screenshot"
                ? <img src={api.inboxImageUrl(f.name)} alt="" className="h-8 w-12 shrink-0 rounded bg-zinc-50 object-cover object-top ring-1 ring-black/5 dark:bg-zinc-900 dark:ring-white/10" />
                : <span className="grid h-8 w-12 shrink-0 place-items-center text-zinc-400"><Icon name={f.kind === "recording" ? "note" : "text"} /></span>}
              <span className="min-w-0 flex-1 truncate text-sm">{f.name}</span>
              <span className="tabular hidden shrink-0 text-xs text-zinc-500 sm:inline">{meta(f)}</span>
              <Button variant="ghost" className="h-7 px-2.5 text-xs" aria-label={`Use ${f.name}`} onClick={() => onUse(f)}>Use</Button>
              <RemoveFile name={f.name} onRemove={onRemove} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Label({ children, className }: { children: React.ReactNode; className?: string }) {
  return <div className={cx("mb-2 text-xs font-medium tracking-wide text-zinc-500 uppercase", className)}>{children}</div>;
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
