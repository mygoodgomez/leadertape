// New rip: record one, or drop a recording file anywhere on the page (or use one waiting in the to-process
// folder). Either way the rip starts at once, and its page takes it from there.

import { useCallback, useEffect, useRef, useState } from "react";
import { api, problem, type AppSettings, type InboxFile } from "./api";
import { go } from "./nav";
import { RecordPanel } from "./Record";
import { TracklistField, useCheck } from "./Tracklist";
import { Button, Icon, RemoveButton, Spinner, duration, num, size, when } from "./ui";

const CLEAN_NAMES: Record<AppSettings["clean"], string> = {
  none: "no cleanup", light: "gentle cleanup", standard: "normal cleanup", heavy: "strong cleanup",
};
const AUDIO = /\.(aiff?|wav|flac|mp3)$/i;
const ACCEPT = ".aif,.aiff,.wav,.flac,.mp3,.txt";
const LINK = "underline decoration-dotted underline-offset-4 hover:text-ink";

/** −9 or −9.5: a minus sign, and a decimal only when there is one. */
const plain = (n: number) => num(n, Number.isInteger(n) ? 0 : 1);

type FromFile = { name: string; text: string };        // a .txt in the to-process folder, as it was read

export function NewRipPage() {
  const [text, setText] = useState("");
  const [textFrom, setTextFrom] = useState<FromFile | null>(null);
  const check = useCheck(text);
  const [inbox, setInbox] = useState<InboxFile[] | null>(null);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [showFiles, setShowFiles] = useState(false);
  const [upload, setUpload] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  const refresh = useCallback(() => api.inbox().then(setInbox).catch(() => {}), []);
  useEffect(() => {
    refresh();
    api.settings().then(setSettings).catch(() => {});
    const t = setInterval(refresh, 5000);
    return () => clearInterval(t);
  }, [refresh]);

  const tracklistProblem = text.trim() && check && !check.readable ? check.problem : null;
  const waiting = inbox?.filter((f) => !f.used_by) ?? [];

  function putText(value: string, from: FromFile | null = null) {
    setText(value);
    setTextFrom(from);
  }

  /** A rip of a recording in the to-process folder, with the tracklist in the box (if any); then on to it. */
  async function ripOf(name: string) {
    if (tracklistProblem) {
      setError(`The release info can't be read (${tracklistProblem}) Fix it, or empty the box and give it on the rip.`);
      return;
    }
    const tracklist = !text.trim() ? {} : textFrom?.text === text ? { tracklist: textFrom.name } : { tracklist_text: text };
    setBusy(name);
    setError(null);
    try {
      const job = await api.start({ recording: name, ...tracklist });
      go(`/rip/${job.id}`);
    } catch (e) {
      setError(problem(e));
      setBusy(null);
      refresh();
    }
  }

  /** Files dropped or chosen: a tracklist goes in the box; a recording goes to the to-process folder and is ripped. */
  async function add(files: File[]) {
    setError(null);
    setNotice(null);
    const texts = files.filter((f) => /\.txt$/i.test(f.name));
    const audio = files.filter((f) => AUDIO.test(f.name));
    if (texts.length) putText(await texts[0].text());
    if (audio.length > 1) return setError("Drop one recording at a time: each is a rip of its own.");
    if (!audio.length) {
      if (!texts.length && files.length) setError(`“${files[0].name}” isn't a recording vinylrip can use (AIFF, WAV, FLAC or MP3).`);
      return;
    }
    setUpload(0);
    try {
      const { saved, already = [] } = await api.upload(audio, setUpload);
      if (already.length) setNotice(`“${already[0]}” was already in the to-process folder, so that one is used.`);
      setUpload(null);
      const name = saved[0] ?? already[0];
      if (name) await ripOf(name);
    } catch (e) {
      setError(problem(e));
      setUpload(null);
    }
  }

  // A file dropped anywhere on the page. The listeners stay put; they call whatever `add` is now.
  const latestAdd = useRef(add);
  latestAdd.current = add;
  useEffect(() => {
    const hasFiles = (e: DragEvent) => !!e.dataTransfer?.types.includes("Files");
    const over = (e: DragEvent) => {
      if (!hasFiles(e)) return;
      e.preventDefault();
      setDragging(true);
    };
    const leave = (e: DragEvent) => { if (!e.relatedTarget) setDragging(false); };   // left the window
    const drop = (e: DragEvent) => {
      if (!hasFiles(e)) return;                         // text dropped in the box is the box's business
      e.preventDefault();
      setDragging(false);
      latestAdd.current(Array.from(e.dataTransfer?.files ?? []));
    };
    window.addEventListener("dragover", over);
    window.addEventListener("dragleave", leave);
    window.addEventListener("drop", drop);
    return () => {
      window.removeEventListener("dragover", over);
      window.removeEventListener("dragleave", leave);
      window.removeEventListener("drop", drop);
    };
  }, []);

  async function use(f: InboxFile) {
    setError(null);
    if (f.kind === "recording") return ripOf(f.name);
    try {
      const t = await api.inboxText(f.name);
      putText(t, { name: f.name, text: t });
    } catch (e) {
      setError(problem(e));
    }
  }

  async function remove(name: string) {
    setError(null);
    try {
      await api.removeInboxFile(name);
      if (textFrom?.name === name) setTextFrom(null);
    } catch (e) {
      setError(problem(e));
    }
    refresh();
  }

  return (
    <>
      {dragging && (
        <div className="pointer-events-none fixed inset-0 z-30 grid place-items-center bg-paper/85 p-6">
          <p className="w-full max-w-xl border-2 border-dashed border-ink bg-panel px-6 py-16 text-center text-lg font-bold tracking-tight">
            Drop a recording to rip it<span className="mt-1 block text-sm font-normal text-mute">or a .txt tracklist, for the release info</span>
          </p>
        </div>
      )}
      {error && <p role="alert" className="mb-4 text-sm text-accent-ink">{error}</p>}
      {notice && <p className="mb-4 text-sm text-ink-2">{notice}</p>}

      <RecordPanel tracklistText={text.trim() ? text : null} tracklistProblem={tracklistProblem}
        onRecording={(id) => go(`/rip/${id}`)}
        tracklist={<TracklistField text={text} onText={(t) => putText(t, textFrom)} check={check} compact />} />

      {settings && (
        <p className="mt-3 text-xs text-mute">
          By default, makes {settings.making} with {CLEAN_NAMES[settings.clean]} applied and {settings.loud
            ? `the volume raised to ${plain(settings.loud_target)} LUFS (with at most ${plain(settings.loud_max_gr_db)} dB limiting)`
            : settings.output.level === "as-recorded" ? "the volume as recorded" : "peaks at −1 dB"}.
          You can change all of this in <a href="#/settings" className={LINK}>Settings</a>.
        </p>
      )}

      <div className="mt-8 border-t border-dotted border-line-strong pt-4 text-sm text-mute">
        <input ref={fileInput} type="file" accept={ACCEPT} hidden
          onChange={(e) => { add(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
        <p>
          Or drop a recording file anywhere on this page (or <button type="button" className={LINK}
            onClick={() => fileInput.current?.click()}>choose one</button>)
          {waiting.length > 0 && <> · <button type="button" className={LINK} aria-expanded={showFiles}
            onClick={() => setShowFiles(!showFiles)}>{waiting.length} file{waiting.length === 1 ? "" : "s"} waiting in to-process</button></>}
        </p>
        {upload !== null && (
          <div className="mt-3 max-w-md">
            <div className="flex justify-between text-xs"><span>Adding the recording<Spinner /></span><span className="tabular">{Math.round(upload * 100)}%</span></div>
            <div className="mt-1.5 h-2.5 border border-ink p-px">
              <div className="h-full transition-[width]" style={{ width: `${upload * 100}%`,
                backgroundImage: "repeating-linear-gradient(to right, var(--ink) 0 2px, transparent 2px 4px)" }} />
            </div>
          </div>
        )}
        {showFiles && waiting.length > 0 && <Waiting files={waiting} busy={busy} onUse={use} onRemove={remove} />}
      </div>
    </>
  );
}

function meta(f: InboxFile): string {
  if (f.kind === "recording" && f.duration) return `${duration(f.duration)}${f.date ? ` · ${f.date}` : ""}`;
  return `${size(f.size)} · ${when(new Date(f.modified * 1000).toISOString())}`;
}

/** Files in the to-process folder no rip has used: a recording becomes a rip; a tracklist goes in the box. */
function Waiting({ files, busy, onUse, onRemove }: {
  files: InboxFile[]; busy: string | null; onUse: (f: InboxFile) => void; onRemove: (name: string) => void;
}) {
  return (
    <ul className="mt-3 divide-y divide-dotted divide-line-strong border border-line bg-panel">
      {files.map((f) => {
        const recording = f.kind === "recording";
        return (
          <li key={f.name} className="flex items-center gap-3 py-1 pr-1 pl-2">
            <span className="grid h-8 w-8 shrink-0 place-items-center"><Icon name={recording ? "note" : "text"} /></span>
            <span className="min-w-0 flex-1 truncate text-ink">{f.name}</span>
            <span className="tabular hidden shrink-0 text-xs sm:inline">{meta(f)}</span>
            <Button variant="ghost" className="h-7 text-xs" aria-label={`${recording ? "Rip" : "Use"} ${f.name}`}
              busy={busy === f.name} disabled={busy !== null} onClick={() => onUse(f)}>
              {recording ? "Rip it" : "Use it"}
            </Button>
            <RemoveButton label={`Remove ${f.name}`} title="Remove (moves it to the Trash)" onClick={() => onRemove(f.name)} />
          </li>
        );
      })}
    </ul>
  );
}
