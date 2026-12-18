// New rip, in two steps. 1: the recording, made now (Record) or a file you already have (dropped anywhere on
// the page, or chosen). 2: its release info, which goes with either, or can wait. Either way the rip starts at
// once, and its page takes it from there.

import { useEffect, useRef, useState } from "react";
import { api, problem, type AppSettings } from "./api";
import { host } from "./host";
import { go } from "./nav";
import { RecordItNow } from "./Record";
import { ReleaseInfoField, isSearch, useCheck } from "./Tracklist";
import { Button, Callout, Icon, Section, Spinner, Step, fileName, help, num, pathText } from "./ui";

const CLEAN_NAMES: Record<AppSettings["clean"], string> = {
  none: "no cleanup", light: "gentle cleanup", standard: "normal cleanup", heavy: "strong cleanup",
};
const AUDIO = /\.(aiff?|wav|flac|mp3)$/i;
const ACCEPT = ".aif,.aiff,.wav,.flac,.mp3,.txt";
const LINK = "underline decoration-dotted underline-offset-4 hover:text-ink";

/** −9 or −9.5: a minus sign, and a decimal only when there is one. */
const plain = (n: number) => num(n, Number.isInteger(n) ? 0 : 1);

export function NewRipPage() {
  const [text, setText] = useState("");
  const check = useCheck(text);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [upload, setUpload] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.settings().then(setSettings).catch(() => {});
  }, []);

  const search = isSearch(text);                // words to find the release by: not release info to send
  const tracklistProblem = text.trim() && !search && check && !check.readable ? check.problem : null;

  /** A rip of a recording in the Recordings folder, with the release info in the box (if any); then on to it. */
  const ripOf = (name: string) => startRip((info) => api.start({ recording: name, ...info }));

  /** A rip made by `make`, given the release info in the box (if there's any, and it can be read); then on to it. */
  async function startRip(make: (info: { tracklist_text?: string }) => Promise<{ id: string }>) {
    if (tracklistProblem) {
      setError(`The release info can't be read (${tracklistProblem}) Fix it, or empty the box and give it on the rip.`);
      return;
    }
    try {
      const job = await make(text.trim() && !search ? { tracklist_text: text } : {});
      go(`/rip/${job.id}`);
    } catch (e) {
      setError(problem(e));
    }
  }

  /** Files dropped or chosen: a .txt goes in the release info box; a recording is copied into the
   * Recordings folder and is ripped. In the Mac app a recording is dropped, never chosen here, and is ripped where it
   * is: the app says where it was dropped from. */
  async function add(files: File[]) {
    setError(null);
    setNotice(null);
    const texts = files.filter((f) => /\.txt$/i.test(f.name));
    const audio = files.filter((f) => AUDIO.test(f.name));
    if (texts.length) setText(await texts[0].text());
    if (audio.length > 1) return setError("Drop one recording at a time: each is a rip of its own.");
    if (!audio.length) {
      if (!texts.length && files.length) setError(`“${files[0].name}” isn't a recording Leadertape can use (WAV, AIFF, FLAC or MP3).`);
      return;
    }
    if (host.native) {
      const path = (await host.dropped())?.find((p) => fileName(p) === audio[0].name);
      if (!path) return setError(`Leadertape couldn't tell where “${audio[0].name}” was dropped from. Use “Choose a file” instead.`);
      return ripWhereItIs(path);
    }
    setUpload(0);
    try {
      const { saved, already = [] } = await api.upload(audio, setUpload);
      if (already.length) setNotice(`“${already[0]}” was already in ${settings ? pathText(settings.recordings_folder) : "the folder for recordings"}, so that one is used.`);
      setUpload(null);
      const name = saved[0] ?? already[0];
      if (name) await ripOf(name);
    } catch (e) {
      setError(problem(e));
      setUpload(null);
    }
  }

  /** "Choose a file": in the Mac app, the Mac's file panel, and the recording used where it is; in a browser, the
   * browser's file box, and the recording copied in. */
  async function chooseFile() {
    if (!host.native) return fileInput.current?.click();
    setError(null);
    setNotice(null);
    const path = await host.chooseFile("open");
    if (path) await ripWhereItIs(path);
  }

  /** A recording on this Mac, by its path, made a rip of where it is: not copied, and left where it is when the
   * rip is deleted. */
  const ripWhereItIs = (path: string) => startRip((info) => api.ripWhereItIs({ path, ...info }));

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

  const given = text.trim() !== "" && !search && !tracklistProblem;
  return (
    <>
      {dragging && (
        <div className="pointer-events-none fixed inset-0 z-30 grid place-items-center bg-paper/85 p-6">
          <p className="w-full max-w-xl border-2 border-dashed border-ink bg-panel px-6 py-16 text-center text-lg font-bold tracking-tight">
            Drop a recording to rip it<span className="mt-1 block text-sm font-normal text-mute">or a .txt tracklist, for the release info</span>
          </p>
        </div>
      )}

      <Step n={1} title="Recording" aside="make one now, or use one you already have" />
      <div className="mt-2.5 grid grid-cols-[minmax(0,1.7fr)_auto_minmax(0,1fr)] [&>section]:mt-0">
        <RecordItNow tracklistText={given ? text : null} tracklistProblem={tracklistProblem}
          onRecording={(id) => go(`/rip/${id}`)} />
        <div aria-hidden className="flex w-11 flex-col items-center">
          <span className="w-px flex-1 border-l border-dashed border-line-strong" />
          <span className="py-2 text-[0.62rem] tracking-[0.18em] text-mute uppercase">or</span>
          <span className="w-px flex-1 border-l border-dashed border-line-strong" />
        </div>
        <Section title="Use a file">
          {error && <div className="mb-4"><Callout tone="red" title={error} onDismiss={() => setError(null)} /></div>}
          {notice && <p className="mb-4 text-xs text-ink-2">{notice}</p>}
          <input ref={fileInput} type="file" accept={ACCEPT} hidden aria-label="Choose a file"
            onChange={(e) => { add(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
          <div className="flex flex-col items-center border border-dashed border-line-strong px-4 py-4 text-center">
            <Icon name="folder" className="size-5" />
            <p className="mt-2.5 text-sm font-medium">Drop a recording you already have</p>
            <p className="mt-1.5 text-xs leading-relaxed text-mute">WAV, AIFF, FLAC or MP3. One at a time: each is a rip of its own.</p>
            {upload === null ? (
              <Button variant="ghost" className="mt-2.5" onClick={chooseFile}>Choose a file</Button>
            ) : (
              <div className="mt-3 w-full max-w-xs text-left">
                <div className="flex justify-between text-xs"><span>Adding the recording<Spinner /></span><span className="tabular">{Math.round(upload * 100)}%</span></div>
                <div className="mt-1.5 h-2.5 border border-ink p-px">
                  <div className="h-full transition-[width]" style={{ width: `${upload * 100}%`,
                    backgroundImage: "repeating-linear-gradient(to right, var(--ink) 0 2px, transparent 2px 4px)" }} />
                </div>
              </div>
            )}
            <p className="mt-2.5 text-xs leading-relaxed text-mute">
              {host.native ? "The file stays where it is" : <>The file is copied into {settings
                ? <span {...help(settings.recordings_folder)}>{pathText(settings.recordings_folder)}</span>
                : "the folder for recordings"}</>} and opens as a rip. Release info filled in below goes with it; if it's empty, the rip asks for it.
            </p>
          </div>
        </Section>
      </div>

      <Step n={2} title="Release info" aside="Tell us what's in your recording" className="mt-7" />
      <div className="mt-2.5 [&>section]:mt-0">
        <Section title="Release info">
          <ReleaseInfoField text={text} onText={setText} check={check}
            note={given && "“ID tracks” will start by itself when the recording is in."} />
        </Section>
      </div>

      {settings && (
        <p className="mt-3 text-xs text-mute">
          By default, makes {settings.making} with {CLEAN_NAMES[settings.clean]} applied and {settings.loud
            ? `the volume raised to ${plain(settings.loud_target)} LUFS (with at most ${plain(settings.loud_max_gr_db)} dB limiting)`
            : settings.output.level === "as-recorded" ? "the volume as recorded" : "peaks at −1 dB"},
          in <span {...help(settings.files_folder)}>{pathText(settings.files_folder)}</span>.
          You can change all of this in <a href="#/settings/files-and-output" className={LINK}>Settings</a>.
        </p>
      )}
    </>
  );
}
