// Settings, in six panes with a tab row (#/settings/<pane>): General (the theme, and in the Mac app the app's
// own switches), Recording (the interface, its live meter, and auto-stop), Cleanup (the default for new rips), Files &
// Output (where recordings and files go, the format new rips make, and what the files are called), Notifications,
// and the Discogs token. A change is saved as it's made; one that's for new rips only says so then, under its box.

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { api, problem, refusedFolder, type AppSettings, type FolderNow, type FoldersNow, type NotifySettings, type Preset } from "./api";
import { homePath, pathText } from "./format";
import { host, useHostEvent, type AppSwitch, type NotificationsAllowed } from "./host";
import { choiceKept, keptIsHere, savedChoice, willRecordFrom, type InputChoice } from "./interfaces";
import { LEVEL_NAMES, takesOut } from "./levels";
import { useLiveCheck } from "./listening";
import { Names } from "./NameFields";
import { allOn, isOn, NOTICES, switchAll, switchOne } from "./notifications";
import { LEVEL_OPTIONS, OutputFields, levelOf, type LevelChoice } from "./Output";
import { useInputs } from "./Record";
import { CheckLine, InputPicker, Meters, MonitorButton } from "./RecordParts";
import { Select } from "./Select";
import { useSystemSettings } from "./systemSettings";
import { discogsUsable } from "./discogs";
import { useTake } from "./take";
import { setTheme, useTheme } from "./theme";
import {
  Button, Callout, cx, help, Icon, LoadingInterfaces, Mark, NumberField, PathButton, Section, Segmented, Spinner,
  Switch, Tabs, Warn,
} from "./ui";

const PANES = [
  { id: "general", label: "General" },
  { id: "recording", label: "Recording" },
  { id: "cleanup", label: "Cleanup" },
  { id: "files-and-output", label: "Files & Output" },
  { id: "notifications", label: "Notifications" },
  { id: "discogs", label: "Discogs" },
] as const;
type Pane = (typeof PANES)[number]["id"];

/** Saves a change; whether it was. */
type Save = (change: Partial<AppSettings> & { discogs_token?: string }) => Promise<boolean>;

/** Panes there were, and the one each is part of now: Files and Output became Files & Output. */
const MOVED: Record<string, Pane> = { files: "files-and-output", output: "files-and-output" };

/** Whether Settings has a Discogs pane: not while Leadertape's own key works and no token is saved, as there's nothing
 * there to set (issue vinylrip#83). Until the settings have come, only if it was asked for by its address. */
function hasDiscogsPane(s: AppSettings | null, asked: string | null): boolean {
  return s ? s.discogs_key !== "yes" || s.discogs_token_set : asked === "discogs";
}

/** `pane`: from the address (#/settings/recording); none, or one there isn't, is General. One that moved (MOVED) is
 * the pane it's part of now, at its own address; so is Discogs, where there's no Discogs pane. */
export function SettingsPage({ pane: asked }: { pane: string | null }) {
  const [s, setS] = useState<AppSettings | null>(null);
  const panes = PANES.filter((p) => p.id !== "discogs" || hasDiscogsPane(s, asked));
  const pane: Pane = panes.find((p) => p.id === (MOVED[asked ?? ""] ?? asked))?.id ?? "general";
  useEffect(() => {
    if (asked && MOVED[asked]) location.replace(`#/settings/${MOVED[asked]}`);
    else if (asked === "discogs" && s && !hasDiscogsPane(s, asked)) location.replace("#/settings/general");
  }, [asked, s]);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const shown = useRef<ReturnType<typeof setTimeout>>(undefined);

  useEffect(() => {
    api.settings().then(setS).catch((e) => setError(problem(e)));
    return () => clearTimeout(shown.current);
  }, []);
  // A token saved or removed: the release info box's suggestions follow, without a reload (discogs.ts).
  useEffect(() => {
    if (s) discogsUsable(s.discogs_token_set || s.discogs_key === "yes");
  }, [s]);

  const done = (now: AppSettings) => {
    setS(now);
    setSaved(true);
    clearTimeout(shown.current);
    shown.current = setTimeout(() => setSaved(false), 1500);
  };
  const save: Save = async (change) => {
    if (!s) return false;
    setError(null);
    setSaved(false);
    try {
      done(await api.saveSettings(change));     // the server keeps what isn't given
      return true;
    } catch (e) {
      setError(problem(e));
      return false;
    }
  };

  return (
    <>
      <div className="flex items-center gap-5">
        <h1 className="text-lg font-bold tracking-tight">Settings</h1>
        <Tabs label="Settings" current={pane} tabs={panes.map((p) => ({ ...p, href: `#/settings/${p.id}` }))} />
        <span className="ml-auto text-xs" aria-live="polite">
          {saved ? <span className="bg-ink px-1.5 py-0.5 text-paper">Saved</span> : ""}
        </span>
      </div>
      {error && <Warn className="mt-4">{error}</Warn>}
      <div className="mt-5 flex flex-col gap-5 [&>section]:mt-0">
        {pane === "general" ? <General />          // (needs none of the server's settings)
          : !s ? <div className="mt-11 flex justify-center text-mute"><Spinner /></div>
          : pane === "recording" ? <Recording s={s} save={save} />
          : pane === "cleanup" ? <Cleanup s={s} save={save} />
          : pane === "files-and-output" ? <FilesAndOutput s={s} save={save} onSaved={done} />
          : pane === "notifications" ? <Notifications s={s} onChange={(notify) => save({ notify })} />
          : <Discogs s={s} save={save} />}
      </div>
    </>
  );
}

// --- General ------------------------------------------------------------------------------------------

/** Light or dark, for this browser only: it doesn't wait for the server's settings, and needs none of them. In
 * the Mac app, the app's own switches too. */
function General() {
  const { choice, system } = useTheme();
  return (
    <>
      <Section title="Appearance">
        <Row label="Theme" hint={choice === "system" ? `${system === "dark" ? "Dark" : "Light"} now, as the system is.` : undefined}>
          <Segmented label="Theme" value={choice} onChange={setTheme}
            options={[{ value: "system", label: "System" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" }]} />
        </Row>
      </Section>
      {host.native && <TheApp />}
    </>
  );
}

/** What only the Mac app can do. Never shown in a browser. */
function TheApp() {
  return (
    <Section title="The app">
      <div className="space-y-5">
        <Row label="Menu bar" hint="The time and the levels, with “Stop”, while a record plays.">
          <AppSwitchRow name="menu_bar" label="Show the recording in the menu bar" />
        </Row>
        <Row label="Dock"><AppSwitchRow name="dock_progress" label="Show progress on the Dock icon" /></Row>
        <Row label="Updates" hint="Once a day, and as Leadertape opens. A new version is installed only when you say so.">
          <AppSwitchRow name="check_for_updates" label="Check for updates automatically" />
        </Row>
        {host.version && <Row label="Version"><p className="pt-1.5 text-sm tabular">Leadertape {host.version}</p></Row>}
      </div>
    </Section>
  );
}

function AppSwitchRow({ name, label }: { name: AppSwitch; label: string }) {
  const [on, setOn] = useState(() => host.appSwitch(name));
  useHostEvent("appSwitch", (d) => { if (d.switch === name) setOn(d.on); });     // set by the app itself
  return (
    <SwitchLine label={label} checked={on} onChange={(v) => {
      setOn(v);
      host.setAppSwitch(name, v);
    }} />
  );
}

// --- Recording ----------------------------------------------------------------------------------------

/** How long after the music auto-stop waits: the choices (the server takes 30 s to 5 minutes). Not under 30 s:
 * a quiet passage can be taken for the run-out, and a shorter wait would stop a side partway through. */
const STOP_AFTER = [
  { value: 30, label: "30 seconds" }, { value: 60, label: "1 minute" }, { value: 120, label: "2 minutes" },
  { value: 300, label: "5 minutes" },
];

/** What "Record" records from (as New rip picks it: the interface kept here if it's plugged in, else the Mac's
 * default), with its live meter and Monitor while this pane is open (see listening.ts), and auto-stop. (The Monitor
 * button is its only control: there's no row for it here.) */
function Recording({ s, save }: { s: AppSettings; save: Save }) {
  const { devices, why, reload } = useInputs();
  const { status, meters, setStatus, resetClips } = useTake();
  const kept = savedChoice(s);
  const will = devices ? willRecordFrom(devices, kept) : null;
  const choice = will?.choice ?? null;
  const dev = will?.dev;
  const recordPressed = useRef(false);                 // (Settings has no Record)
  const live = useLiveCheck({ status, setStatus, devices, choice, dev, recordPressed });
  const choose = (c: InputChoice) => {
    save({ record_device: c.device, record_hostapi: c.hostapi, record_first: c.first })
      .then(choiceKept);                               // (the sidebar's foot shows it)
  };
  const stopAfter = STOP_AFTER.some((o) => o.value === s.record_stop_after_s) ? STOP_AFTER
    : [...STOP_AFTER, { value: s.record_stop_after_s, label: `${s.record_stop_after_s} seconds` }]
      .sort((a, b) => a.value - b.value);

  return (
    <>
      <Section title="Recording">
        {devices === null || !status ? <LoadingInterfaces className="h-control" />
          : devices.length === 0 || !choice ? (
            <Callout title="No audio interface found" actions={
              <Button variant="quiet" small onClick={reload} aria-label="Refresh the list" {...help("List the interfaces again")}>
                <Icon name="reset" className="size-3.5" />
              </Button>
            }>
              {why && <p className="text-mute">{why}</p>}
              <p>Plug the interface in, then refresh the list</p>
            </Callout>
          ) : (
            <div className="space-y-5">
              <Row label="Interface" wide hint="It records at the sample rate the interface is set to (in Audio MIDI Setup, or the interface's own app), always as a 24-bit WAV.">
                <div className={cx("flex items-start gap-2", WIDE)}>
                  <div className="min-w-0 flex-1"><InputPicker devices={devices} value={choice} onChange={choose}
                    fallback={!keptIsHere(devices, kept)} /></div>
                  <button type="button" onClick={reload} aria-label="Refresh the list"
                    {...help("List the interfaces again (one just plugged in)")}
                    className="grid size-control shrink-0 place-items-center text-mute transition-colors hover:text-ink">
                    <Icon name="reset" className="size-3.5" />
                  </button>
                </div>
                {kept.device && !keptIsHere(devices, kept) && (
                  <Warn small className="mt-1.5">
                    “{kept.device}” isn't plugged in now: “Record” records from “{dev?.name}”.
                  </Warn>
                )}
              </Row>
              <Row label="Level" wide hint="Leadertape can't change the interface's gain: turn its knob.">
                <div className={WIDE}>
                  <Meters channels={live.ours ? status.channels ?? 2 : Math.min(2, dev?.channels ?? 2)}
                    meters={live.ours ? meters : []} onResetClips={resetClips} />
                  <div className="mt-3 flex items-start gap-3">
                    <div className="min-w-0 flex-1">
                      <CheckLine status={status} live={live} onMeasureAgain={() => {
                        resetClips();
                        api.resetHold().then(() => api.recordStatus()).then(setStatus).catch(() => {});
                      }} />
                    </div>
                    <MonitorButton status={status} setStatus={setStatus}
                      microphone={!!dev?.microphone || (live.ours && status.microphone)} />
                  </div>
                </div>
              </Row>
            </div>
          )}
      </Section>

      <Section title="The end of the record">
        <div className="space-y-5">
          <Row label="Auto-stop" hint="When it's off, the recording runs until you press “Stop”.">
            <SwitchLine label="Auto-stop recording when the record ends" checked={s.record_stop_at_end}
              onChange={(v) => save({ record_stop_at_end: v })} />
          </Row>
          <Row label="After" hint="How long the needle sits in the run-out groove before the recording stops. From 30 seconds to 5 minutes. Flipping the record within that time carries the recording on.">
            <div className="flex items-center gap-3">
              <Select label="Auto-stop after" className="w-40" value={s.record_stop_after_s} options={stopAfter}
                disabled={!s.record_stop_at_end} onChange={(v) => save({ record_stop_after_s: v })} />
              <span className={cx("text-sm", s.record_stop_at_end ? "text-ink-2" : "text-mute")}>of run-out groove</span>
            </div>
          </Row>
        </div>
      </Section>
    </>
  );
}

// --- Cleanup: the default for new rips ----------------------------------------------------------------

function Cleanup({ s, save }: { s: AppSettings; save: Save }) {
  const level = levelOf(s.loud, s.output);
  const presetRumble = s.clean !== "none";             // every preset but Off has the rumble filter on
  const rumble = s.derumble ?? presetRumble;
  const [change, changed] = useForNewRips(save);
  return (
    <Section title="Default cleanup settings">
      <div className="space-y-5">
        <div role="radiogroup" aria-label="Default cleanup" className="grid grid-cols-4 border border-ink">
          {(Object.keys(LEVEL_NAMES) as Preset[]).map((value) => {
            const on = s.clean === value;
            return (
              <button key={value} type="button" role="radio" aria-checked={on} onClick={() => { if (!on) change({ clean: value }); }}
                className={cx("flex min-h-[102px] flex-col items-start border-l border-ink px-3 pt-2.5 pb-3 text-left transition-colors first:border-l-0",
                  on ? "bg-ink text-paper" : "hover:bg-hover")}>
                <span className="mb-1.5 text-base font-bold">{LEVEL_NAMES[value]}</span>
                {takesOut(value, s.derumble).map((what) => (
                  <span key={what} className={cx("text-sm leading-5", !on && "text-mute")}>{what}</span>
                ))}
              </button>
            );
          })}
        </div>
        <Row label="Low end">
          <div className="flex flex-col gap-2 pt-1">
            {/* Left as the preset has it, the filter follows the preset; changed, it's kept as it is. */}
            <SwitchLine tight label="Rumble filter" checked={rumble}
              title="Cuts everything below 20 Hz: the turntable's rumble and warps, which you feel more than hear. The kick and bass are left as they were."
              onChange={(v) => change({ derumble: v === presetRumble ? null : v })} />
            <SwitchLine tight label="Mono bass" checked={s.mono_bass !== null}
              title={`Makes the bass below ${s.mono_bass ?? 100} Hz mono: a warped record moves the stylus up and down, which comes out as bass that differs between left and right.`}
              onChange={(v) => change({ mono_bass: v ? 100 : null })} />
          </div>
        </Row>
        <Row label="Volume" hint={LEVEL_OPTIONS.find((o) => o.value === level)!.hint}>
          <div className="flex flex-col items-start gap-2">
            <Segmented label="Default volume" value={level} options={LEVEL_OPTIONS.map(({ value, label }) => ({ value, label }))}
              onChange={(v: LevelChoice) => change(v === "loudness" ? { loud: true }
                : { loud: false, output: { ...s.output, level: v } })} />
            {s.loud && (
              <div className="flex flex-wrap gap-3">
                <NumberField label="LUFS" value={s.loud_target} step={0.5} min={-20} max={-5} onCommit={(v) => change({ loud_target: v })} />
                <NumberField label="Max limit dB" value={s.loud_max_gr_db} step={0.5} min={0} max={12}
                  onCommit={(v) => change({ loud_max_gr_db: v })} />
              </div>
            )}
          </div>
        </Row>
      </div>
      {changed && <ForNewRips />}
    </Section>
  );
}

/** Saving what's only for new rips: whether something has been, until the tab's left. */
function useForNewRips(save: Save): [Save, boolean] {
  const [changed, setChanged] = useState(false);
  return [async (change) => {
    const saved = await save(change);
    if (saved) setChanged(true);
    return saved;
  }, changed];
}

function ForNewRips() {
  return (
    <p role="status" className="mt-5 flex items-center gap-2 border-t border-line pt-4 text-sm">
      <Icon name="check" className="size-4 shrink-0" /> New rips will use this. Rips you&apos;ve started stay as they are.
    </p>
  );
}

// --- Files & Output -----------------------------------------------------------------------------------

const KEEP_AS: { value: AppSettings["keep_as"]; label: string }[] = [{ value: "flac", label: "FLAC" }, { value: "wav", label: "WAV" }];

/** What new rips make, and where things go: the format, the two folders, and what the files and their folders are
 * called. */
function FilesAndOutput({ s, save, onSaved }: { s: AppSettings; save: Save; onSaved: (now: AppSettings) => void }) {
  const [now, askNow] = useFoldersNow();
  const saved = (settings: AppSettings) => { onSaved(settings); askNow(); };
  const [change, changed] = useForNewRips(save);
  const [rename, renamed] = useForNewRips(save);
  return (
    <>
      <Section title="Output format">
        <OutputFields value={s.output} onChange={(output) => change({ output })} labels="grid-cols-[10rem_1fr]" />
        {changed && <ForNewRips />}
      </Section>
      <Section title="Folders">
        <div className="space-y-5">
          <Row label="Recordings" hint="What “Record” records, and copies of the files you drop on New rip.">
            <FolderField label="Recordings folder" name="recordings_folder" path={s.recordings_folder}
              flag={s.recordings_folder_by_flag} now={now?.recordings_folder ?? null} onSaved={saved} onAsk={askNow} />
          </Row>
          <Row label="Keep as" hint="The same sound either way. FLAC takes about 40% less space. WAV opens in more audio editors.">
            <Segmented label="Keep recordings as" value={s.keep_as} options={KEEP_AS} onChange={(keep_as) => save({ keep_as })} />
          </Row>
          <Row label="Processed files" hint="The files made, in a folder for each release. Changing a folder moves nothing: what's there stays.">
            <FolderField label="Processed files folder" name="files_folder" path={s.files_folder}
              flag={s.files_folder_by_flag} now={now?.files_folder ?? null} onSaved={saved} onAsk={askNow} />
          </Row>
        </div>
      </Section>
      <Section title="Names">
        <div className="grid grid-cols-[10rem_1fr] items-start gap-x-2 gap-y-4 [&_[data-tip]]:leading-8">
          <Names value={s.output} onChange={(output) => rename({ output })} where={s.files_folder} />
        </div>
        {renamed && <ForNewRips />}
      </Section>
    </>
  );
}

/** Whether each folder can be used now (`/api/settings/folders`): asked as the pane opens, each time the window comes
 * back to the front (from System Settings, say, where a folder macOS refused may have been allowed since), and when
 * asked (`ask`). Trying the folder is what has macOS ask the person, in a folder it guards. */
function useFoldersNow(): [FoldersNow | null, () => Promise<void>] {
  const [now, setNow] = useState<FoldersNow | null>(null);
  const live = useRef(true);
  const ask = useCallback(() => api.foldersNow().then((n) => { if (live.current) setNow(n); }).catch(() => {}), []);
  useEffect(() => {
    live.current = true;
    ask();
    window.addEventListener("focus", ask);
    return () => { live.current = false; window.removeEventListener("focus", ask); };
  }, [ask]);
  return [now, ask];
}

/** A folder, written as the page writes one ("Music › Leadertape › Raw Recordings"), which shows it in the Finder when
 * pressed, and Change…: in the Mac app the Mac's folder panel; in a browser, the path to type over, checked and saved as
 * you leave it. If a folder can't be used, what you chose or typed stays, in the field, with why under it and a button to
 * check it again (once the folder's been made, or its disk plugged in). Emptied, the field goes back to the folder
 * Leadertape started with; Esc, to the one that's set. The one that's set says
 * the same under it when it can't be used now (`now`): its disk unplugged, or Leadertape not allowed to use it. Not
 * allowed, the app offers System Settings, where macOS allows it. One a cloud service syncs (iCloud Drive, Dropbox…)
 * says so, more quietly: it can be used, but recordings are large (issue vinylrip#144). */
function FolderField({ label, name, path, flag, now, onSaved, onAsk }: {
  label: string; name: "recordings_folder" | "files_folder"; path: string; flag: boolean; now: FolderNow | null;
  onSaved: (now: AppSettings) => void; onAsk: () => Promise<void>;
}) {
  const [typed, setTyped] = useState<string | null>(null);         // while it's being typed, or refused
  const [why, setWhy] = useState<{ text: string; refused: boolean } | null>(null);
  const [checking, setChecking] = useState(false);
  const left = useRef(false);                                       // Esc: leaving the field saves nothing
  const commit = () => {
    if (left.current || typed === null || typed.trim() === homePath(path)) {
      left.current = false;
      setTyped(null);
      setWhy(null);
    } else check(typed);
  };
  const check = async (folder: string) => {
    try {
      const now = await api.saveSettings({ [name]: folder.trim() });
      setTyped(null);
      setWhy(null);
      onSaved(now);
    } catch (e) {
      const text = problem(e);
      setWhy(text === null ? null : { text, refused: refusedFolder(e) });
    }
  };
  // The answer comes at once, and may be the same one: "Checking…" shows long enough to see that it was asked.
  // In the Mac app, the Mac's folder panel, opened at the folder that's set: the folder chosen is checked and saved
  // as a typed one is.
  const show = () => api.showFolder(name).then(() => setWhy(null), (e) => {
    const text = problem(e);
    if (text) setWhy({ text, refused: false });
  });
  const choose = async () => {
    const chosen = await host.chooseFolder(path);
    if (chosen) {
      setTyped(chosen);
      await check(chosen);
    }
  };
  const again = async () => {
    setChecking(true);
    await new Promise((done) => setTimeout(done, 300));
    await (why ? check(typed ?? "") : onAsk());
    setChecking(false);
  };
  // What's typed and refused, else the folder that's set, if it can't be used now.
  const line = why ?? (now?.problem ? { text: now.problem, refused: now.refused } : null);
  const said = line && (
    <p className="mt-1.5 flex max-w-xl flex-wrap items-center gap-x-3 gap-y-1 text-xs">
      <span>
        <Icon name="alert" className="mr-2 inline-block size-3.5 align-[-2px] text-accent-ink" />
        <span role="alert">{checking ? "Checking…" : line.text}</span>{" "}
        <button type="button" onClick={again} disabled={checking} aria-label="Check the folder again"
          {...help("Check the folder again")}
          className="-my-1 inline-grid size-6 place-items-center align-middle transition-colors hover:text-ink">
          <Icon name="reset" className="size-3.5" />
        </button>
      </span>
      {line.refused && host.native && (
        <Button variant="quiet" onClick={host.openFilesAndFoldersSettings}>Open System Settings</Button>
      )}
    </p>
  ) || (now?.synced && <p className="mt-1.5 max-w-xl text-xs text-mute">{now.synced}</p>);
  if (flag) {
    return (
      <>
        <p className="pt-1.5 text-sm">
          <span {...help(path)}>{pathText(path)}</span> <span className="text-mute">// set by “leadertape serve”</span>
        </p>
        {said}
      </>
    );
  }
  const button = (
    <Button variant="quiet" className="shrink-0" onClick={host.native ? choose : () => setTyped(homePath(path))}
      aria-label={`Change the ${label.toLowerCase()}`}>Change…</Button>
  );
  return (
    <div role="group" aria-label={label}>
      {typed === null ? (
        <div className="flex min-h-control items-center gap-3 text-sm">
          <PathButton path={path} onShow={show} />
          {button}
        </div>
      ) : (
        <div className="flex w-full max-w-xl items-center gap-2">
          <input value={typed} aria-label={label} aria-invalid={!!why} spellCheck={false} autoComplete="off" autoFocus={!host.native}
            onChange={(e) => setTyped(e.target.value)} onBlur={commit}
            onKeyDown={(e) => {
              if (e.key === "Escape") left.current = true;
              if (e.key === "Enter" || e.key === "Escape") (e.target as HTMLInputElement).blur();
            }}
            className="h-control min-w-0 flex-1 border border-ink bg-panel px-2.5 font-mono text-xs focus:bg-paper focus:outline-none" />
          {host.native && button}
        </div>
      )}
      {said}
    </div>
  );
}

// --- Notifications ------------------------------------------------------------------------------------

/** Which macOS notifications the server sends, each beside one as macOS would show it, and a switch for all of them.
 * They come from the Mac running Leadertape, whichever browser this is. */
function Notifications({ s, onChange }: { s: AppSettings; onChange: (notify: NotifySettings) => void }) {
  const flag = s.notify_off_by_flag;       // started with --no-notify: nothing here can be changed
  const all = flag ? false : allOn(s.notify);
  const change = (next: NotifySettings, on: boolean) => { onChange(next); if (on) askPerson(); };
  const [test, setTest] = useState<{ sending: boolean; sent: boolean; problem: string | null }>({ sending: false, sent: false, problem: null });
  const [allowed, askPerson] = useNotificationsAllowed();
  // System Settings' Notifications, in the words of this Mac's macOS (systemSettings.ts); null on one that isn't a Mac.
  const where = useSystemSettings()?.notifications.words;
  // (Worked out as it's drawn, not as it's sent: where to look may be known only after.)
  const said = !test.sent ? test.problem
    : !where ? "Sent."
    : host.native ? `Sent. If nothing appeared, look in ${where} › Leadertape.`
    : `Sent. If nothing appeared, look in ${where}: Leadertape's are listed under Script Editor.`;

  async function sendTest() {
    setTest({ sending: true, sent: false, problem: null });
    try {
      await api.testNotification();
      setTest({ sending: false, sent: true, problem: null });
    } catch (e) {
      setTest({ sending: false, sent: false, problem: problem(e) });
    }
  }

  return (
    <Section title="Notifications">
      <div className="border-b border-ink pb-3.5">
        <label className={cx("flex items-center gap-2.5 text-sm font-bold", flag && "text-mute")}>
          <Switch label="All notifications" checked={all} disabled={flag} onChange={(v) => change(switchAll(v), v)} />
          All notifications
        </label>
        {flag && <p className="mt-1.5 text-xs text-ink-2">Off: Leadertape was started with <code className="font-mono">--no-notify</code>.</p>}
        {allowed === "denied" && all !== false && (
          <p className="mt-2 flex flex-wrap items-center gap-x-3 gap-y-1 text-xs">
            <Icon name="alert" className="-mr-1 size-3.5 shrink-0 text-accent-ink" />
            Notifications are switched off for Leadertape in {where ?? "System Settings"}.
            <Button variant="quiet" onClick={host.openNotificationSettings}>Open System Settings</Button>
          </p>
        )}
      </div>
      <ul>
        {NOTICES.map(({ kind, label, when, says }) => {
          const on = !flag && isOn(s.notify, kind);
          return (
            <li key={kind} className="flex min-h-[82px] items-center justify-between gap-6 border-b border-line py-2.5 last:border-b-0">
              <SwitchLine label={label} title={when} checked={on} disabled={flag} onChange={(v) => change(switchOne(s.notify, kind, v), v)} />
              <AsMacOsShows text={says} faded={!on} />
            </li>
          );
        })}
      </ul>
      <Button variant="secondary" className="mt-1" busy={test.sending} disabled={test.sending || all === false} onClick={sendTest}>
        Send a test notification
      </Button>
      <p className="mt-1.5 text-xs text-mute">{said ?? (flag ? "None can be sent." : all === false ? "Switch one on first." : host.native
        ? "None show while Leadertape is in front, except this test." : "Sends one now, whichever are on, to check that macOS shows them.")}</p>
    </Section>
  );
}

/** A notification, drawn as macOS draws one: its size, its corners and its own letters (nothing of Leadertape's own look but
 * the icon). One that's switched off is faded. */
function AsMacOsShows({ text, faded }: { text: string; faded: boolean }) {
  return (
    <div className={cx("mac-notice flex w-[344px] shrink-0 items-center gap-2.5 px-2.5 py-2.5 transition-opacity", faded && "opacity-35")}>
      <span className="mac-notice-icon grid size-[38px] shrink-0 place-items-center"><Mark className="size-[24px]" /></span>
      <span className="min-w-0 flex-1 self-start">
        <span className="flex justify-between"><strong>Leadertape</strong><span className="mac-notice-when">now</span></span>
        <span className="block">{text}</span>
      </span>
    </div>
  );
}

/** In the Mac app, whether macOS lets Leadertape notify: asked when the pane opens, and again when the window comes
 * back to the front (it may have been changed in System Settings meanwhile). Null in a browser. With it, how to have
 * macOS ask the person, if it hasn't yet (one switched on): never before, so not at launch. */
function useNotificationsAllowed(): [NotificationsAllowed | null, () => void] {
  const [allowed, setAllowed] = useState<NotificationsAllowed | null>(null);
  const live = useRef(true);
  useEffect(() => {
    if (!host.native) return;
    live.current = true;
    const ask = () => host.notifications().then((a) => live.current && setAllowed(a));
    ask();
    window.addEventListener("focus", ask);
    return () => { live.current = false; window.removeEventListener("focus", ask); };
  }, []);
  const askPerson = useCallback(() => {
    if (host.native) host.notifications(true).then((a) => live.current && setAllowed(a));
  }, []);
  return [allowed, askPerson];
}

// --- Discogs ------------------------------------------------------------------------------------------

/** As Discogs' API terms ask, wherever Leadertape says what it is (here, About in the Mac app, the README). */
const DISCOGS_NOTICE = "Leadertape uses Discogs' API but isn't affiliated with, sponsored or endorsed by Discogs. “Discogs” is a trademark of Zink Media, LLC.";

/** Only where there's something to set (hasDiscogsPane): a token saved before, shown to be removed, while
 * Leadertape's own key works; or a token asked for because it's needed: Discogs has turned the key away (until an
 * update brings a new one), or there's no key (run from source). The notice Discogs' API terms ask for, under it
 * (it's in About and the README too). */
function Discogs({ s, save }: { s: AppSettings; save: Save }) {
  const [token, setToken] = useState("");
  const saved = s.discogs_from_env ? (
    <p className="pt-1.5 text-sm text-ink-2">Set by the DISCOGS_TOKEN environment variable.</p>
  ) : (
    <div className="flex items-center gap-3 pt-0.5">
      <span className="inline-flex items-center gap-1.5 text-sm"><span className="grid size-4 place-items-center bg-ink text-paper"><Icon name="check" className="size-3" /></span> Saved</span>
      <Button variant="quiet" onClick={() => save({ discogs_token: "" })}>Remove</Button>
    </div>
  );
  const hint = s.discogs_key === "yes"
    ? "Your own token, used instead of Leadertape's key. It isn't needed: you can remove it."
    : s.discogs_key === "turned_away"
      ? "Discogs has stopped accepting Leadertape's own key, so Discogs links can't be read and Discogs isn't searched until an update brings a new one. A free token of your own, from discogs.com/settings/developers, works meanwhile."
      : "For searching Discogs and reading its links, with covers. Free, from discogs.com/settings/developers. Without it, paste the release's Discogs page instead of its link.";
  return (
    <Section title="Discogs">
      <Row label="Token" hint={hint}>
        {s.discogs_token_set ? saved : (
          <form className="flex max-w-md gap-2" onSubmit={(e) => { e.preventDefault(); if (token.trim()) save({ discogs_token: token.trim() }).then(() => setToken("")); }}>
            <input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="Paste your token" autoComplete="off"
              aria-label="Discogs token"
              className="h-control min-w-0 flex-1 border border-ink bg-panel px-2.5 text-sm placeholder:text-mute focus:bg-paper focus:outline-none" />
            <Button type="submit" variant="secondary" disabled={!token.trim()}>Save</Button>
          </form>
        )}
      </Row>
      <p className="mt-5 text-xs text-mute">{DISCOGS_NOTICE}</p>
    </Section>
  );
}

// --- parts --------------------------------------------------------------------------------------------

/** How wide the interface's fields and its meters grow with the pane (Settings › Recording), and their hints: as
 * far as reads well, a line of 100 characters for the hints. */
const WIDE = "max-w-4xl";
const WIDE_HINT = "max-w-[100ch]";

/** `wide`: its hint grows with the pane as its fields do (WIDE), not stopping at a narrow column. */
function Row({ label, hint, wide = false, children }: { label: string; hint?: string; wide?: boolean; children: ReactNode }) {
  return (
    <div className="grid grid-cols-[10rem_1fr] items-start gap-x-2">
      <div className="caps pt-2 text-mute">{label}</div>
      <div className="min-w-0">
        {children}
        {hint && <p className={cx("mt-1.5 text-xs text-mute", wide ? WIDE_HINT : "max-w-xl")}>{hint}</p>}
      </div>
    </div>
  );
}

/** A switch and what it switches, on a line as tall as a button (`tight`: one of a list, closer together). */
function SwitchLine({ label, checked, onChange, disabled, title, tight = false }: {
  label: string; checked: boolean; onChange: (v: boolean) => void; disabled?: boolean; title?: string; tight?: boolean;
}) {
  return (
    <label className={cx("flex items-center gap-2.5 text-sm", tight ? "min-h-6" : "min-h-control", disabled && "text-mute")}
      {...help(title, true)}>
      <Switch label={label} checked={checked} disabled={disabled} onChange={onChange} />
      {/* Dotted, as a label with an explanation is everywhere. */}
      <span className={cx(title && "cursor-help underline decoration-line-strong decoration-dotted underline-offset-4")}>{label}</span>
    </label>
  );
}
