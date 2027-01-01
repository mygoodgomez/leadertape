// The server's JSON API. Every request that changes something carries the token: the one written into the page, or
// in the Mac app the shell's (`host.token`).

import { host } from "./host";

// The shapes come from the server (src/leadertape/server/schemas.py), generated into api.gen.ts.
import type {
  Activity, AppSettings, Clicks, CoverKept, Deleted, FilesThere, FoldersNow, InputDevices, Saved, Job, JobSettings, LocalRecording, NameExampleResult, NewJob,
  NotifySent, Opened, OutputSettings, Plan, PlanEdit, RecordingInfo, RecordStart, RecordStatus, Report, RipTracklist,
  AlbumFound, Lookup, ReleaseLength, SearchAnswer,
  SettingsEdit, Status, SystemInfo,
  TracklistCheck, Variant,
} from "./api.gen";
export type {
  Activity, AppSettings, CleanSettings, CleanStats, CleanupLevel, Clicks, EqSettings, FilesThere, FolderNow, FoldersNow, InputDevice, InputDevices, Job, LiveState,
  LoudSettings, NotifySettings, Plan, PlanEdit, PlanRelease, CheckKind, Format, NameExampleResult, OutputSettings, PlanCheck,
  JoinedTrack, PlanMark, PlanOneFile, PlanRecording, PlanTrack, Preset, ProgressEvent, RecordDrop, RecordMessage, RecordMessages, RecordMeter, RecordSnapshot, RecordStart,
  RecordStatus, RecordWave, RecordingInfo, ReleaseRead, Report, ReportCleanup, ReportRelease, ReportTrack, RipSummary,
  Split, Status, TracklistCheck, TracklistQuestion, Variant, AlbumFound, FitCheck, FoundTrack, IdAgain, Lookup, Pressing, ReleaseLength, ReleaseTrack, SearchAnswer,
} from "./api.gen";
export type Settings = JobSettings;
export type System = SystemInfo;

export const ACTIVE: Status[] = ["queued", "analysing", "rendering"];       // the worker's
export const STOPPED: Status[] = ["failed", "cancelled", "interrupted"];    // didn't finish: can be tried again
export const YOUR_TURN: Status[] = ["recorded", "review"];                  // waits on you (the server's YOUR_TURN)

export interface Peaks {
  data: Int8Array;      // min, max, min, max…, each a level in dB: 0 is −rangeDb or less, ±127 full scale
  perSecond: number;
  offset: number;       // the recording time of the first pair (the start point)
  rangeDb: number;
  noiseDb: number;      // the surface noise's peak level, measured between tracks
}

export class ApiError extends Error {
  /** The response's status and JSON body, when there was one. */
  constructor(message: string, readonly status = 0, readonly body: unknown = null) {
    super(message);
  }
}

/** The server didn't answer. The banner says so, so pages needn't. */
export class OfflineError extends ApiError {}

/** What a refused Make files says is already there, if that's why it was refused. */
export function filesThere(e: unknown): FilesThere | null {
  return e instanceof ApiError && e.status === 409 ? (e.body as FilesThere) : null;
}

/** Whether a request was refused because Leadertape isn't allowed to use a folder (macOS refused it, or the folder's
 * permissions): its message says so, and in the app the page offers System Settings beside it. */
export function refusedFolder(e: unknown): boolean {
  return e instanceof ApiError && e.status === 400 && (e.body as { refused?: boolean } | null)?.refused === true;
}

/** A request's error message, or null when the banner already covers it. */
export function problem(e: unknown): string | null {
  return e instanceof OfflineError ? null : (e as Error).message;
}

/** Whether the server answered the last request; the page shows a banner while it doesn't. */
const connection = { online: true, listeners: new Set<() => void>() };
export function setOnline(online: boolean) {
  if (connection.online === online) return;
  connection.online = online;
  connection.listeners.forEach((l) => l());
}
export const online = {
  get: () => connection.online,
  subscribe: (l: () => void) => {
    connection.listeners.add(l);
    return () => connection.listeners.delete(l);
  },
};

/** A promise's outcome, handed on in a task of its own. In Safari's engine (the Mac app's window), what comes after
 * an answer the browser hands over (a fetch's, a decoded image's) can wait until the next script runs, and that can
 * be in the middle of the next event: a key typed, after the text field has changed and before React has seen it.
 * A change it makes then to what's shown (a state, a store) is drawn at once, puts the field back to what it was,
 * and React sees no typing to report: the key is lost (#121). Handed on with a timer, it runs, and is drawn, in a
 * task of its own, before the event or after it. */
export function ownTask<T>(p: Promise<T>): Promise<T> {
  return new Promise((resolve, reject) => {
    p.then((v) => setTimeout(() => resolve(v), 0), (e) => setTimeout(() => reject(e), 0));
  });
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  // Sent and read, then the rest in a task of its own (`ownTask`), whoever is waiting for it included.
  const answer = await ownTask((async () => {
    let res: Response;
    try {
      res = await send(method, path, body);
    } catch {
      return { offline: true } as const;
    }
    try {
      return { value: await handle<T>(res) } as const;
    } catch (e) {
      return { error: e } as const;
    }
  })());
  if ("offline" in answer) {
    setOnline(false);
    throw new OfflineError("Leadertape isn't running. Start it again with `leadertape serve`.");
  }
  setOnline(true);
  if ("error" in answer) throw answer.error;
  return answer.value;
}

/** JSON, or a form (files) as it is: the browser sets its content type, with the boundary. */
function send(method: string, path: string, body?: unknown) {
  const json = body !== undefined && !(body instanceof FormData);
  return fetch(path, {
    method,
    headers: { "x-leadertape-token": host.token, ...(json ? { "content-type": "application/json" } : {}) },
    body: json ? JSON.stringify(body) : (body as FormData | undefined),
  });
}

async function handle<T>(res: Response): Promise<T> {
  if (!res.ok) {
    let detail = `${res.status} ${res.statusText}`;
    let body: unknown = null;
    try {
      body = await res.json();
      detail = (body as { detail?: string }).detail ?? detail;
    } catch {
      /* not JSON */
    }
    throw new ApiError(detail, res.status, body);
  }
  return res.json() as Promise<T>;
}

/** Peaks as /peaks and a file's /peaks send them: the pairs in the body, the rest in headers. */
function readPeaks(url: string, missing: string): Promise<Peaks> {
  return ownTask((async () => {
    const res = await fetch(url);
    if (!res.ok) throw new ApiError(missing);
    return {
      data: new Int8Array(await res.arrayBuffer()),
      perSecond: Number(res.headers.get("x-peaks-per-second") ?? 100),
      offset: Number(res.headers.get("x-peaks-offset") ?? 0),
      rangeDb: Number(res.headers.get("x-peaks-range-db") ?? 96),
      noiseDb: Number(res.headers.get("x-peaks-noise-db") ?? -60),
    };
  })());
}

/** A made file's levels for its play button's meter, as its /levels sends them: low, mid and high, each in dB
 * (−127 for that or quieter), `perSecond` times a second from the file's start. */
export type Levels = { data: Int8Array; perSecond: number };

export const api = {
  system: () => call<System>("GET", "/api/system"),
  /** What's happening anywhere, and the open rip (`rip`), for the menu bar. */
  activity: (rip: string | null) => call<Activity>("GET", `/api/activity${rip ? `?rip=${encodeURIComponent(rip)}` : ""}`),
  jobs: () => call<Job[]>("GET", "/api/jobs"),
  job: (id: string) => call<Job>("GET", `/api/jobs/${id}`),
  plan: (id: string) => call<Plan>("GET", `/api/jobs/${id}/plan`),
  start: (body: NewJob) =>
    call<Job>("POST", "/api/jobs", body),
  /** In the Mac app: a rip of a recording on this Mac, read where it is (not copied). */
  ripWhereItIs: (body: LocalRecording) => call<Job>("POST", "/api/inbox/local", body),
  /** In the Mac app: the rip's recording, moved, found again; refused if it's a different recording. */
  locate: (id: string, path: string) => call<Job>("POST", `/api/jobs/${id}/locate`, { path }),
  /** The rip's next side: a recording added after those it has, by its name in the Recordings folder or, in the Mac app, its
   * whole path. */
  addRecording: (id: string, recording: string) => call<Job>("POST", `/api/jobs/${id}/recordings`, { recording }),
  /** The rip's recordings (their paths) in another order, or without one. */
  arrangeRecordings: (id: string, recordings: string[]) => call<Job>("PUT", `/api/jobs/${id}/recordings`, { recordings }),
  /** Make the files. Files of the same names already there: refused (`filesThere` says which) unless confirmed. */
  render: (id: string, confirmation?: string) => call<Job>("POST", `/api/jobs/${id}/render`, { confirmation }),
  /** The success screen has been shown: the rip opens to its review from now on. */
  seen: (id: string) => call<Job>("POST", `/api/jobs/${id}/seen`),
  cancel: (id: string) => call<Job>("POST", `/api/jobs/${id}/cancel`),
  /** Again, after it failed or was stopped. A make is refused as `render` is, but not for files it wrote itself. */
  retry: (id: string, confirmation?: string) => call<Job>("POST", `/api/jobs/${id}/retry`, { confirmation }),
  /** The tracklist (or link) a rip was given, as text; and changing it, or once its tracks are ID'd, what they're to be
   * ID'd with again (null: they aren't). */
  tracklist: (id: string) => call<RipTracklist>("GET", `/api/jobs/${id}/tracklist`),
  setTracklist: (id: string, text: string | null) => call<Job>("PUT", `/api/jobs/${id}/tracklist`, { text }),
  /** Find tracks, on a rip whose take is in. */
  find: (id: string) => call<Job>("POST", `/api/jobs/${id}/find`),
  /** The take goes to the Trash; the rip waits for another. */
  /** Revert ID changes: the rip as it was before its tracks were ID'd again. */
  revertIds: (id: string) => call<Job>("POST", `/api/jobs/${id}/find/revert`),
  startAgain: (id: string) => call<Job>("POST", `/api/jobs/${id}/again`),
  remove: (id: string) => call<Deleted>("DELETE", `/api/jobs/${id}`),
  /** Show a made file in the Finder, selected: the one named, or the first. Only from the Mac Leadertape runs on. */
  reveal: (id: string, name?: string) => call<Opened>("POST", `/api/jobs/${id}/reveal`, name ? { name } : {}),
  /** The same for a file Make files would replace, named as `FilesThere` lists it; or, with no name, their folder. */
  revealThere: (id: string, name?: string) => call<Opened>("POST", `/api/jobs/${id}/reveal`, { there: true, ...(name && { name }) }),
  /** The folder the files went in (the plan's `folder`), with all of the rip's in it selected: its releases'
   * folders, with a folder each, else its files. (In a browser, only the first.) */
  revealAll: (id: string) => call<Opened>("POST", `/api/jobs/${id}/reveal`, { all: true }),
  settings: () => call<AppSettings>("GET", "/api/settings"),
  saveSettings: (body: SettingsEdit) =>
    call<AppSettings>("PUT", "/api/settings", body),
  /** Whether each of the two folders can be used now, and if not, why (Settings › Files & Output). */
  foldersNow: () => call<FoldersNow>("GET", "/api/settings/folders"),
  showFolder: (name: "recordings_folder" | "files_folder") => call<Opened>("POST", `/api/settings/folders/${name}/show`),
  /** Send a notification now, to see that macOS shows them. */
  testNotification: () => call<NotifySent>("POST", "/api/notify/test"),
  edit: (id: string, body: PlanEdit) => call<Plan>("PATCH", `/api/jobs/${id}/plan`, body),
  /** Keep an image in the rip's folder, to choose as a release's cover with `edit`'s `covers`. */
  keepCover(id: string, file: File) {
    const form = new FormData();
    form.append("file", file, file.name);
    return call<CoverKept>("POST", `/api/jobs/${id}/covers`, form);
  },
  /** Move the files an earlier make left behind to the Trash. */
  /** Where a made-up track's first file would go with these settings, or what's wrong with them. */
  nameExample: (output: OutputSettings) => call<NameExampleResult>("POST", "/api/names/example", output),
  /** The rip's waveform; with `n`, that of one of its recordings (0: the first) by itself. */
  peaks: (id: string, n?: number) => readPeaks(`/api/jobs/${id}/peaks${n === undefined ? "" : `?n=${n}`}`, "No waveform for this rip."),
  /** How long the rip's (first) recording is, its sample rate and bit depth, once it's in. */
  recording: (id: string) => call<RecordingInfo>("GET", `/api/jobs/${id}/recording`),
  /** A made file's waveform, from the file's start (offset 0). A track's formats share one. */
  filePeaks: (id: string, name: string) =>
    readPeaks(`/api/jobs/${id}/files/${encodeURIComponent(name)}/peaks`, `No waveform for ${name}.`),
  /** `version` changes whenever the settings that shape the audio do, so the player fetches it again. */
  audioUrl: (id: string, start: number, end: number, variant: Variant = "original", version = "") =>
    `/api/jobs/${id}/audio?start=${start.toFixed(3)}&end=${end.toFixed(3)}&variant=${variant}&v=${encodeURIComponent(version)}`,
  /** A stretch of one of the rip's recordings (0: the first), by its own time, as it is. */
  recordingUrl: (id: string, n: number, start: number, end: number) =>
    `/api/jobs/${id}/audio?start=${start.toFixed(3)}&end=${end.toFixed(3)}&n=${n}`,
  clicks: (id: string, start: number, end: number) =>
    call<Clicks>("GET", `/api/jobs/${id}/clicks?start=${start.toFixed(3)}&end=${end.toFixed(3)}`),
  fileUrl: (id: string, name: string) => `/api/jobs/${id}/files/${encodeURIComponent(name)}`,
  /** The levels of the file at `url` (a fileUrl or a madeUrl), for its play button's meter. */
  fileLevels: (url: string): Promise<Levels> => ownTask((async () => {
    const res = await fetch(`${url}/levels`);
    if (!res.ok) throw new ApiError("No levels for this file.");
    return { data: new Int8Array(await res.arrayBuffer()), perSecond: Number(res.headers.get("x-levels-per-second") ?? 20) };
  })()),
  /** Track `index`'s file, once it's made, while the rest are being made. */
  madeUrl: (id: string, index: number) => `/api/jobs/${id}/made/${index}`,
  /** The report from the last time the files were made, as a Markdown file to download. */
  reportUrl: (id: string) => `/api/jobs/${id}/report`,
  /** The same report, as data for the page. */
  report: (id: string) => call<Report>("GET", `/api/jobs/${id}/report/data`),
  /** What Leadertape makes of a tracklist (text or a release link), or what it needs added. */
  checkTracklist: (text: string) => call<TracklistCheck>("POST", "/api/tracklist/check", { text }),
  /** The pressings a line typed in the release info box finds, grouped by album; `again`: what a catalog that hadn't
   * answered yet adds. */
  search: (line: string, again = false) => call<SearchAnswer>("POST", "/api/search", { line, again }),
  /** Every pressing of an album found: for "N more pressings". */
  pressings: (album: AlbumFound) => call<AlbumFound>("POST", "/api/search/pressings",
    { artist: album.artist, title: album.title, albums: album.albums }),
  /** For a typed list, the release ID tracks will look up. */
  lookup: (text: string) => call<Lookup>("POST", "/api/tracklist/lookup", { text }),
  /** How many tracks the release picked lists, and how long they are together. */
  releaseLength: (link: string) => call<ReleaseLength>("POST", "/api/search/length", { link }),
  /** "Keep it": the release picked stays, though it may not fit the recording. */
  keepFit: (id: string) => call<Job>("POST", `/api/jobs/${id}/fit/keep`),
  /** Recording from the audio interface: the inputs there are now, and the take. */
  inputs: () => call<InputDevices>("GET", "/api/record/inputs"),
  recordStatus: () => call<RecordStatus>("GET", "/api/record"),
  record: (body: RecordStart) => call<RecordStatus>("POST", "/api/record", body),
  stopRecording: () => call<RecordStatus>("POST", "/api/record/stop"),
  /** Stop checking the level (New rip's live meter), and never a take being recorded. Sent even as the page
   * closes (`keepalive`), so the interface isn't left listening. */
  stopCheck: () => ownTask(fetch("/api/record/stop-check", { method: "POST", keepalive: true, headers: { "x-leadertape-token": host.token } })
    .then((res) => handle<RecordStatus>(res))),
  discardTake: () => call<RecordStatus>("POST", "/api/record/discard"),
  /** Start side B again: the sides before the one playing, whose needle was first dropped at `at`, are the rip's recording. */
  sideAgain: (at: number) => call<RecordStatus>("POST", "/api/record/side-again", { at }),
  setSplit: () => call<RecordStatus>("POST", "/api/record/split"),
  undoSplit: () => call<RecordStatus>("POST", "/api/record/split/undo"),
  dismissAdvice: (id: string) => call<RecordStatus>("POST", `/api/record/dismiss/${encodeURIComponent(id)}`),
  resetHold: () => call<RecordStatus>("POST", "/api/record/hold"),
  monitor: (on: boolean) => call<RecordStatus>("POST", `/api/record/monitor/${on ? "on" : "off"}`),
  clearRecordResult: () => call<RecordStatus>("POST", "/api/record/clear"),

  /** Copy recordings into the Recordings folder, reporting progress (0–1). */
  upload(files: File[], onProgress: (fraction: number) => void): Promise<Saved> {
    return new Promise((resolve, reject) => {
      const form = new FormData();
      files.forEach((f) => form.append("files", f, f.name));
      const xhr = new XMLHttpRequest();
      xhr.open("POST", "/api/inbox");
      xhr.setRequestHeader("x-leadertape-token", host.token);
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      xhr.onload = () => {
        if (xhr.status >= 200 && xhr.status < 300) resolve(JSON.parse(xhr.responseText));
        else {
          let detail = `Upload failed (${xhr.status})`;
          try {
            detail = JSON.parse(xhr.responseText).detail ?? detail;
          } catch {
            /* not JSON */
          }
          reject(new ApiError(detail));
        }
      };
      xhr.onerror = () => reject(new ApiError("Upload failed: the server didn't answer."));
      xhr.send(form);
    });
  },
};
