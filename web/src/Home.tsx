// Home: start a rip from a recording and its tracklist, and see recent rips.

import { useCallback, useEffect, useRef, useState, type DragEvent } from "react";
import { ACTIVE, api, type AppSettings, type InboxFile, type Job, type RecordStatus, type Settings, type TracklistCheck } from "./api";
import { go } from "./nav";
import { UnfinishedTakes } from "./Record";
import { BRACKETED, Brackets, Button, Cover, Icon, Label, Section, Spinner, StatusChip, TitleBar, Tip, cx, duration, size, when } from "./ui";

const CLEAN_NAMES: Record<Settings["clean"], string> = {
  none: "no cleanup", light: "gentle cleanup", standard: "normal cleanup", heavy: "strong cleanup",
};

export function Home() {
  const [inbox, setInbox] = useState<InboxFile[] | null>(null);
  const [jobs, setJobs] = useState<Job[] | null>(null);
  const [take, setTake] = useState<RecordStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const [i, j] = await Promise.all([api.inbox(), api.jobs()]);
      setInbox(i);
      setJobs(j);
    } catch (e) {
      setError((e as Error).message);
    }
    api.recordStatus().then(setTake).catch(() => {});
  }, []);

  useEffect(() => {
    refresh();
    const t = setInterval(() => {
      api.jobs().then(setJobs).catch(() => {});
      api.recordStatus().then(setTake).catch(() => {});
    }, 3000);
    return () => clearInterval(t);
  }, [refresh]);

  return (
    <>
      {error && <p className="mb-4 text-sm text-accent-ink">{error}</p>}
      {take && take.mode === "record" && take.phase !== "idle" && (
        <a href="#/record" className="mb-6 flex items-center gap-3 border border-ink bg-panel px-4 py-2.5 text-sm hover:bg-ink/[0.04]">
          <span aria-hidden className="size-2.5 bg-clip" />
          <span className="flex-1">Recording <span className="tabular">{duration(take.seconds)}</span></span>
          <span className={BRACKETED}><Brackets>Open</Brackets></span>
        </a>
      )}
      {take && take.phase === "idle" && <UnfinishedTakes takes={take.unfinished} onChanged={refresh} className="mb-6" />}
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

function RemoveFile({ name, onRemove, className }: { name: string; onRemove: (name: string) => void; className?: string }) {
  return <RemoveButton label={`Remove ${name}`} title="Remove (moves it to the Trash)" onClick={() => onRemove(name)} className={className} />;
}

function RemoveButton({ label, title, onClick, className }: { label: string; title: string; onClick: () => void; className?: string }) {
  return (
    <button type="button" onClick={onClick} aria-label={label} title={title}
      className={cx("grid size-7 shrink-0 place-items-center text-faint transition-colors hover:text-accent-ink", className)}>
      <Icon name="close" className="size-3.5" />
    </button>
  );
}

const EXAMPLE = `A link to the release, or one per line for several:
  https://www.discogs.com/release/…   (or /master/…)
  https://music.apple.com/…/album/…
  https://….bandcamp.com/album/…      (or /track/…)

Or the tracklist, copied from a Discogs, Bandcamp or Apple Music page,
or typed. Positions, lengths and lines like Label: are optional;
Link: (with Tracks: A1, B2), Genre:, Style: and Art: work too.

DJ Chupacabra – Modem
Label: Haws
Cat: HAWS009
Year: 2019
A1  Modem            5:41
A2  Second Track     6:02
B1  Another One      4:30`;

const FORMAT_TIP = "A link to the release on Discogs (a release or master page), Apple Music or Bandcamp (an album or " +
  "track page) is the whole release: the recording shows which tracks are on it; put each link on its own line for " +
  "several releases. So is a tracklist copied from a Discogs page, and usually one from a Bandcamp or Apple Music page. " +
  "A list you type is what you recorded: a first line “Artist – Album” (or Artist: and Album: lines; a new Album: " +
  "starts another release), then one track per line, with its position and length if you have them. For a " +
  "compilation, leave out the artist and write each track as “Artist – Title”. Optional lines: Link:, Cat:, Year:, " +
  "Genre:, Label:, Style:, Art: (a cover image link), and Tracks: A1, B2 to say which of a linked release's tracks " +
  "you recorded. Lines starting with # are ignored.";

const RECORDING = ".aif,.aiff,.wav,.flac,.mp3";

/** One recording and its tracklist. Files a rip has used leave it; others wait under "other files". */
function NewRip({ inbox, onChanged }: { inbox: InboxFile[] | null; onChanged: () => void }) {
  const [recording, setRecording] = useState<string | null>(null);
  const [text, setText] = useState("");
  const [textFrom, setTextFrom] = useState<{ name: string; text: string } | null>(null);   // a .txt in the to-process folder
  const [check, setCheck] = useState<TracklistCheck | null>(null);
  const [defaults, setDefaults] = useState<Pick<AppSettings, "clean" | "loud" | "loud_target" | "loud_max_gr_db" | "output" | "making"> | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [upload, setUpload] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);

  // A recording just made (#/?recording=<name>) is the one chosen.
  useEffect(() => {
    const m = location.hash.match(/[?&]recording=([^&]+)/);
    if (m) {
      setRecording(decodeURIComponent(m[1]));
      history.replaceState(null, "", "#/");
    }
  }, []);

  // New rips start with the cleanup, level and output from Settings; they're adjusted while reviewing.
  useEffect(() => {
    api.settings().then((s) => setDefaults({ clean: s.clean, loud: s.loud, loud_target: s.loud_target,
      loud_max_gr_db: s.loud_max_gr_db, output: s.output, making: s.making })).catch(() => {});
  }, []);

  // What vinylrip makes of the tracklist, as it's typed.
  useEffect(() => {
    if (!text.trim()) { setCheck(null); return; }
    let live = true;
    const t = setTimeout(() => api.checkTracklist(text).then((c) => live && setCheck(c)).catch(() => {}), 250);
    return () => { live = false; clearTimeout(t); };
  }, [text]);

  const free = inbox?.filter((f) => !f.used_by) ?? [];
  // The newest tracklist in the to-process folder that no rip has used goes in the box, once, if it's empty.
  const loaded = useRef(false);
  useEffect(() => {
    if (loaded.current || !inbox) return;
    loaded.current = true;
    const newest = inbox.find((f) => f.kind === "tracklist" && !f.used_by);
    if (newest && !text) api.inboxText(newest.name).then((t) => useText(t, { name: newest.name, text: t })).catch(() => {});
  }, [inbox]); // eslint-disable-line react-hooks/exhaustive-deps
  // The file chosen (even one a rip has used, added again to rip again), else the newest not yet used.
  const pick = (kind: InboxFile["kind"], name: string | null) =>
    (name ? inbox?.find((f) => f.kind === kind && f.name === name) : undefined) ?? free.find((f) => f.kind === kind);
  const rec = pick("recording", recording);
  const hasText = text.trim() !== "";
  const others = free.filter((f) => f !== rec && f.name !== textFrom?.name);
  const missing = !rec ? "Add the recording first." : !hasText ? "Paste the tracklist or a link first."
    : check && !check.readable ? check.problem : null;

  function choose() {
    if (!fileInput.current) return;
    fileInput.current.accept = RECORDING;
    fileInput.current.click();
  }

  function useText(value: string, from: { name: string; text: string } | null = null) {
    setText(value);
    setTextFrom(from);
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
      if (textFrom?.name === name) setTextFrom(null);
    } catch (e) {
      setError((e as Error).message);
    }
    onChanged();
  }

  async function use(f: InboxFile) {
    setError(null);
    if (f.kind === "recording") setRecording(f.name);
    else {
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
    const tracklist = textFrom && textFrom.text === text ? { tracklist: textFrom.name } : { tracklist_text: text };
    try {
      const { making: _, ...settings } = defaults ?? { clean: "none" as const, loud: false, loud_target: -9.5, loud_max_gr_db: 4 };
      const job = await api.start({ recording: rec.name, start: "0", ...tracklist, ...settings });
      go(`/rip/${job.id}`);
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <section
      className={cx("border bg-panel transition-colors", dragging ? "border-accent outline outline-accent" : "border-ink")}
      onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
      onDragLeave={(e) => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setDragging(false); }}
      onDrop={onDrop}
    >
      <input ref={fileInput} type="file" multiple hidden
        onChange={(e) => { add(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
      <TitleBar title="New rip" />
      <div className="p-4 sm:p-5">
        <p className="text-sm text-mute">
          Drop a recording and its tracklist here, or put them in the to-process folder, or <a href="#/record" className="underline decoration-dotted underline-offset-4 hover:text-ink">record it</a> from the audio interface.
        </p>
        {notice && <p className="mt-3 border border-dashed border-line-strong px-3 py-2 text-sm text-ink-2">{notice}</p>}

        {upload !== null && (
          <div className="mt-4">
            <div className="flex justify-between text-xs text-mute"><span>Adding files<Spinner /></span><span className="tabular">{Math.round(upload * 100)}%</span></div>
            <div className="mt-1.5 h-2.5 border border-ink p-px">
              <div className="h-full transition-[width]" style={{ width: `${upload * 100}%`,
                backgroundImage: "repeating-linear-gradient(to right, var(--ink) 0 2px, transparent 2px 4px)" }} />
            </div>
          </div>
        )}

        <div className="mt-6 space-y-6">
          <div>
            <Label className="mb-2">Recording</Label>
            {inbox === null ? <Loading /> : rec ? (
              <>
                <div className="flex items-center gap-3 border border-line bg-paper py-1 pr-1 pl-3">
                  <Icon name="note" className="size-4 shrink-0 text-mute" />
                  <span className="min-w-0 flex-1 truncate text-sm font-medium">{rec.name}</span>
                  <span className="tabular shrink-0 text-xs text-mute">{meta(rec)}</span>
                  <RemoveFile name={rec.name} onRemove={remove} />
                </div>
                {rec.used_by && (
                  <p className="mt-2 text-xs text-mute">
                    There's already <a href={`#/rip/${rec.used_by}`} className="underline underline-offset-2 hover:text-ink">a rip of this recording</a>; this starts another.
                  </p>
                )}
              </>
            ) : (
              <DropSlot onClick={choose}>Drop the recording here (AIFF, WAV, FLAC or MP3), or click to choose it</DropSlot>
            )}
          </div>

          <div>
            <Label className="mb-2">Tracklist</Label>
            <textarea value={text} onChange={(e) => useText(e.target.value, textFrom)} placeholder={EXAMPLE} spellCheck={false}
              aria-label="Tracklist or release link" rows={16}
              className="block w-full resize-y border border-line-strong bg-paper px-3 py-2.5 font-mono text-[13px] leading-relaxed placeholder:text-faint focus:border-ink focus:outline-none" />
            <div className="mt-2 space-y-1 text-xs text-mute">
              {check ? (check.readable ? (
                <>
                  {check.releases.map((r) => (
                    <p key={r} className="flex items-baseline gap-1.5 text-ink">
                      <Icon name="check" className="size-3.5 shrink-0 translate-y-0.5" /><span>{r}</span>
                    </p>
                  ))}
                  {check.notes.map((n) => <p key={n} className="pl-5">{n}</p>)}
                </>
              ) : (
                <p className="text-accent-ink">{check.problem}</p>
              )) : (
                <p>
                  A Discogs, Apple Music or Bandcamp link, a tracklist copied from one of their pages, or one
                  you type: <Tip tip={FORMAT_TIP}>what vinylrip reads</Tip>.
                </p>
              )}
            </div>
          </div>

          {others.length > 0 && <Others files={others} onUse={use} onRemove={remove} />}
        </div>
      </div>

      <div className="flex items-center justify-end gap-4 border-t border-ink px-4 py-3 sm:px-5">
        {error ? <p className="mr-auto text-sm text-accent-ink">{error}</p> : defaults && (
          <p className="mr-auto text-xs text-mute">
            Starts with {CLEAN_NAMES[defaults.clean]} and {defaults.loud
              ? `loudness raised to ${defaults.loud_target} LUFS (at most ${defaults.loud_max_gr_db} dB of limiting)`
              : defaults.output.level === "as-recorded" ? "the level as recorded" : "peaks at −1 dB"},
            making {defaults.making}, as in <a href="#/settings" className="underline decoration-dotted underline-offset-4 hover:text-ink">Settings</a>.
            You can change all of it while reviewing.
          </p>
        )}
        <span title={missing || undefined} className="shrink-0">
          <Button variant="primary" onClick={startRip} busy={busy} disabled={!!missing}>
            Find tracks <span aria-hidden>→</span>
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
      className={cx("relative flex w-full flex-col items-center justify-center gap-1.5 border border-dotted border-line-strong bg-paper px-4 text-center text-sm text-mute",
        "hover:border-ink hover:text-ink", tall ? "h-48" : "h-12")}>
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
        className="text-xs text-mute hover:text-ink">
        <span aria-hidden className="mr-1.5 inline-block w-2">{open ? "▾" : "▸"}</span>
        {files.length} other file{files.length === 1 ? "" : "s"} in the to-process folder · <span className="underline decoration-dotted underline-offset-4">{open ? "Hide" : "Show"}</span>
      </button>
      {open && (
        <ul className="mt-2 divide-y divide-dotted divide-line-strong border border-line">
          {files.map((f) => (
            <li key={f.name} className="flex items-center gap-3 py-1 pr-1 pl-2">
              <span className="grid h-8 w-12 shrink-0 place-items-center text-mute"><Icon name={f.kind === "recording" ? "note" : "text"} /></span>
              <span className="min-w-0 flex-1 truncate text-sm">{f.name}</span>
              <span className="tabular hidden shrink-0 text-xs text-mute sm:inline">{meta(f)}</span>
              <Button variant="ghost" className="h-7 text-xs" aria-label={`Use ${f.name}`} onClick={() => onUse(f)}>Use</Button>
              <RemoveFile name={f.name} onRemove={onRemove} />
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Loading() {
  return <div className="flex h-12 items-center text-mute"><Spinner /></div>;
}

function Recent({ jobs, onDelete }: { jobs: Job[] | null; onDelete: (j: Job) => void }) {
  if (!jobs?.length) return null;
  const shown = jobs.slice(0, 30);
  return (
    <Section title="Recent rips" bodyClassName="p-0">
      <ul className="divide-y divide-dotted divide-line-strong">
        {shown.map((j, i) => (
          <li key={j.id} className="flex items-center gap-1 pr-2 hover:bg-ink/[0.04]">
            <a href={`#/rip/${j.id}`} className="flex min-w-0 flex-1 items-center gap-4 py-2.5 pr-2 pl-4">
              <span className="tabular hidden w-5 shrink-0 text-xs text-faint sm:inline">{String(i + 1).padStart(2, "0")}</span>
              <Cover url={j.art_url} className="size-10" />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium">{j.title ?? j.recording}</div>
                <div className="truncate text-xs text-mute">
                  {when(j.created)}
                  {j.tracks ? ` · ${j.tracks} track${j.tracks === 1 ? "" : "s"}` : ""}
                  {j.to_check ? <span className="text-accent-ink"> · {j.to_check} thing{j.to_check === 1 ? "" : "s"} to check</span> : ""}
                </div>
              </div>
              <StatusChip status={j.status} files={j.files_word} />
            </a>
            {/* A running rip has to be stopped first; the others go to the Trash (Put Back restores them). */}
            {ACTIVE.includes(j.status) ? <span className="size-7 shrink-0" /> : (
              <RemoveButton label={`Delete ${j.title ?? j.recording}`} onClick={() => onDelete(j)}
                title={`Delete this rip from the list (moves it to the Trash). The recording and any ${j.files_word} stay where they are.`} />
            )}
          </li>
        ))}
      </ul>
    </Section>
  );
}
