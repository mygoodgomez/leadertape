// New rip: a recording, made now (Record) or a file you already have (dropped anywhere on the page, or chosen); its
// release info, which goes with either, or can wait; and what this rip will make. Either way the rip starts at once, and
// its page takes it from there.

import { useEffect, useRef, useState } from "react";
import { api, problem, type AppSettings } from "./api";
import { fileName, pathText } from "./format";
import { AUDIO, bySide } from "./joined";
import { host } from "./host";
import { go } from "./nav";
import { RecordBox } from "./Record";
import { recordingPath } from "./Recordings";
import { ReleaseInfoField, isSearch, useCheck } from "./Tracklist";
import { carryPick, usePick } from "./ReleaseSearch";
import { Button, Callout, help, Icon, Section, Spinner } from "./ui";
import { notReleased } from "./unreleased";
import { WillMake } from "./WillMake";
import { choices, type Chosen, type RipChoices } from "./choices";

const ACCEPT = ".aif,.aiff,.wav,.flac,.mp3,.txt";

export function NewRipPage() {
  const [text, setText] = useState("");
  const check = useCheck(text);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [chosen, setChosen] = useState<Chosen>({});            // what this rip makes that Settings doesn't say
  const [upload, setUpload] = useState<number | null>(null);
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [sides, setSides] = useState<{ files: File[]; paths: string[] | null } | null>(null);     // several, dropped together
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api.settings().then(setSettings).catch(() => {});
  }, []);

  const search = isSearch(text);                // words to find the release by: not release info to send
  const tracklistProblem = text.trim() && !search && check && !check.readable ? check.problem : null;

  const makes = settings ? choices(settings, chosen) : {};
  /** On to the rip, the release picked here with it. */
  const on = (id: string) => { carryPick("new", id); go(`/rip/${id}`); };

  /** A rip of a recording in the Recordings folder, with the release info in the box (if any); then on to it. */
  const ripOf = (name: string) => startRip((given) => api.start({ recording: name, ...given }));

  /** Whether the release info in the box can't be read, which is said. */
  function cantRead(): boolean {
    if (tracklistProblem) setError(`The release info can't be read (${tracklistProblem}) Fix it, or empty the box and give it on the rip.`);
    return !!tracklistProblem;
  }

  /** A rip made by `make`, given what it will make and the release info in the box (if there's any, and it can be read);
   * then on to it. */
  async function startRip(make: (given: RipChoices & { tracklist_text?: string }) => Promise<{ id: string }>) {
    if (cantRead()) return;
    try {
      const job = await make({ ...makes, ...(text.trim() && !search && { tracklist_text: text }) });
      on(job.id);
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
    setSides(null);
    const texts = files.filter((f) => /\.txt$/i.test(f.name));
    const audio = files.filter((f) => AUDIO.test(f.name));
    if (texts.length) setText(await texts[0].text());
    if (audio.length > 1) return setSides({ files: bySide(audio), paths: await host.dropped() });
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

  /** The files dropped together, one rip of them all, in order: its tracks are ID'd once they're all in it. */
  async function ripOfSides({ files, paths }: NonNullable<typeof sides>) {
    if (cantRead()) return;
    setError(null);
    setUpload(0);
    try {
      const at: string[] = [];
      for (const [i, file] of files.entries()) {
        const path = paths?.find((p) => fileName(p) === file.name);
        at.push(path ?? await recordingPath(file, (f) => setUpload((i + f) / files.length)));
      }
      const job = host.native ? await api.ripWhereItIs({ path: at[0], ...makes }) : await api.start({ recording: at[0], ...makes });
      for (const path of at.slice(1)) await api.addRecording(job.id, path);
      if (text.trim() && !search) {
        await api.setTracklist(job.id, text);
        await api.find(job.id);
      }
      on(job.id);
    } catch (e) {
      setError(problem(e));
    } finally {
      setUpload(null);
      setSides(null);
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
  const ripWhereItIs = (path: string) => startRip((given) => api.ripWhereItIs({ path, ...given }));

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
  const picked = usePick("new", text).pressing !== null || notReleased(text) !== null;
  return (
    <>
      {dragging && (
        <div className="pointer-events-none fixed inset-0 z-30 grid place-items-center bg-paper/85 p-6">
          <p className="w-full max-w-xl border-2 border-dashed border-ink bg-panel px-6 py-16 text-center text-lg font-bold tracking-tight">
            Drop a recording to rip it<span className="mt-1 block text-sm font-normal text-mute">or a .txt tracklist, for the release info</span>
          </p>
        </div>
      )}

      {/* (Over both boxes: there's no room for it in the one it's about.) */}
      {sides && (
        <div className="mb-5">
          <Callout title="Drop one recording at a time: each is a rip of its own." onDismiss={() => setSides(null)}
            actions={<Button busy={upload !== null} onClick={() => ripOfSides(sides)}
              {...help(`One rip, of ${sides.files.map((f) => `“${f.name}”`).join(", then ")}`)}>These are sides of one record</Button>} />
        </div>
      )}
      <div className="grid grid-cols-[minmax(0,1.75fr)_auto_minmax(0,1fr)] [&>section]:mt-0">
        <RecordBox title="Record it now" tracklistText={given ? text : null} tracklistProblem={tracklistProblem} makes={makes} onRecording={on} />
        <span className="w-8 self-center text-center text-xs text-mute">or</span>
        <Section title="Use a file" className="flex flex-col" bodyClassName="flex flex-1 flex-col px-5 py-4">
          {error && <div className="mb-4"><Callout kind="failed" title={error} onDismiss={() => setError(null)} /></div>}
          {notice && <p className="mb-4 text-xs text-ink-2">{notice}</p>}
          <input ref={fileInput} type="file" accept={ACCEPT} hidden aria-label="Choose a file"
            onChange={(e) => { add(Array.from(e.target.files ?? [])); e.target.value = ""; }} />
          <div className="flex flex-1 flex-col items-center justify-center border border-dashed border-line-strong px-3 py-4 text-center">
            <Icon name="folder" className="size-5" />
            <p className="mt-2 text-sm font-bold">Drop a recording here</p>
            <p className="mt-1 text-sm text-mute">WAV, AIFF, FLAC or MP3, one at a time</p>
            {upload === null ? (
              <Button variant="quiet" className="mt-1" onClick={chooseFile}>Choose a file</Button>
            ) : (
              <div className="mt-3 w-full max-w-xs text-left">
                <div className="flex justify-between text-xs"><span>Adding the recording<Spinner /></span><span className="tabular">{Math.round(upload * 100)}%</span></div>
                <div className="mt-1.5 h-2.5 border border-ink p-px">
                  <div className="h-full transition-[width]" style={{ width: `${upload * 100}%`,
                    backgroundImage: "repeating-linear-gradient(to right, var(--ink) 0 2px, transparent 2px 4px)" }} />
                </div>
              </div>
            )}
            <p className="mt-2 text-xs text-mute">
              {host.native ? "The file stays where it is." : <>The file is copied into {settings
                ? <span {...help(settings.recordings_folder)}>{pathText(settings.recordings_folder)}</span>
                : "the folder for recordings"}.</>}
            </p>
          </div>
        </Section>
      </div>

      <Section title="Release info" aside={picked ? undefined : "now, while it records, or after"}>
        <ReleaseInfoField text={text} onText={setText} check={check} backLabel="Change" />
      </Section>

      {settings && <WillMake settings={settings} chosen={chosen} onChoose={setChosen} />}
    </>
  );
}
