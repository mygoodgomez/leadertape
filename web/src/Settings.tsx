// Settings: the web app's defaults for new rips (cleanup, level, what's made), the Discogs token, and where
// files go.

import { useEffect, useState } from "react";
import { api, problem, type AppSettings, type Settings } from "./api";
import { LEVEL_OPTIONS, OutputFields, levelOf, type LevelChoice } from "./Output";
import { InputPicker, useInputs } from "./Record";
import { setTheme, useTheme } from "./theme";
import { Button, Icon, Section, Segmented, Spinner } from "./ui";

export function SettingsPage() {
  const [s, setS] = useState<AppSettings | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saved, setSaved] = useState(false);
  const [token, setToken] = useState("");

  useEffect(() => {
    api.settings().then(setS).catch((e) => setError(problem(e)));
  }, []);

  async function save(change: Partial<AppSettings> & { discogs_token?: string }) {
    if (!s) return;
    setError(null);
    setSaved(false);
    try {
      setS(await api.saveSettings(change));     // the server keeps what isn't given
      setSaved(true);
      setTimeout(() => setSaved(false), 1500);
    } catch (e) {
      setError(problem(e));
    }
  }

  return (
    <>
      <div className="flex items-end justify-between border-b border-ink pb-2">
        <h1 className="text-lg font-bold tracking-tight">Settings</h1>
        <span className="text-xs" aria-live="polite">{saved ? <span className="bg-ink px-1.5 py-0.5 text-paper">Saved</span> : ""}</span>
      </div>
      {error && <p className="mt-4 text-sm text-accent-ink">{error}</p>}
      <Appearance />
      {!s ? <div className="mt-16 flex justify-center text-mute"><Spinner /></div> : (
        <>
          <Section title="New Rips Cleanup">
            <div className="space-y-6">
              <Row label="Cleanup">
                <Segmented label="Default cleanup" value={s.clean} onChange={(v) => save({ clean: v as Settings["clean"] })}
                  options={[{ value: "none", label: "Off" }, { value: "light", label: "Gentle" },
                    { value: "standard", label: "Normal" }, { value: "heavy", label: "Strong" }]} />
              </Row>
              <Row label="Level" hint={LEVEL_OPTIONS.find((o) => o.value === levelOf(s.loud, s.output))!.hint}>
                <div className="flex flex-col items-start gap-2">
                  <Segmented label="Default level" value={levelOf(s.loud, s.output)} options={LEVEL_OPTIONS}
                    onChange={(v: LevelChoice) => save(v === "loudness" ? { loud: true }
                      : { loud: false, output: { ...s.output, level: v } })} />
                  {s.loud && (
                    <div className="flex flex-wrap gap-3">
                      <NumberField label="Target LUFS" value={s.loud_target} min={-20} max={-5} onCommit={(v) => save({ loud_target: v })} />
                      <NumberField label="Max limiting dB" value={s.loud_max_gr_db} min={0} max={12}
                        onCommit={(v) => save({ loud_max_gr_db: v })} />
                    </div>
                  )}
                </div>
              </Row>
            </div>
          </Section>

          <Section title="Output Format">
            <OutputFields value={s.output} onChange={(output) => save({ output })} labels="sm:grid-cols-[9rem_1fr]" />
            <p className="mt-4 text-xs text-mute">Each rip can be changed in its review, under Output format. Changing these doesn&apos;t change rips already started.</p>
          </Section>

          <Recording s={s} onChange={(c) => save({ record_device: c.device, record_hostapi: c.hostapi, record_first: c.first, record_rate: c.rate })} />

          <Section title="Discogs">
            <Row label="Token" hint="Lets vinylrip search Discogs for vinyl-only releases that aren't on Apple Music, and gives covers for Discogs links. Free, from discogs.com/settings/developers. Discogs links work without it.">
              {s.discogs_from_env ? (
                <p className="pt-1.5 text-sm text-ink-2">Set by the DISCOGS_TOKEN environment variable.</p>
              ) : s.discogs_token_set ? (
                <div className="flex items-center gap-3 pt-0.5">
                  <span className="inline-flex items-center gap-1.5 text-sm"><span className="grid size-4 place-items-center bg-ink text-paper"><Icon name="check" className="size-3" /></span> Saved</span>
                  <Button variant="ghost" className="h-8 text-xs" onClick={() => save({ discogs_token: "" })}>Remove</Button>
                </div>
              ) : (
                <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (token.trim()) save({ discogs_token: token.trim() }).then(() => setToken("")); }}>
                  <input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="Paste your token" autoComplete="off"
                    aria-label="Discogs token"
                    className="h-8 min-w-0 flex-1 border border-line-strong bg-paper px-2.5 text-sm placeholder:text-faint hover:border-ink focus:border-ink focus:outline-none" />
                  <Button type="submit" variant="secondary" disabled={!token.trim()}>Save</Button>
                </form>
              )}
            </Row>
          </Section>

          <Section title="Folders">
            <div className="space-y-3">
              <Folder label="To process" path={s.inbox} onOpen={() => api.openFolder("inbox")} />
              <Folder label="Output" path={s.output_folder} onOpen={() => api.openFolder("output")} />
            </div>
            <p className="mt-4 border-t border-dotted border-line-strong pt-3 text-xs text-mute">To use other folders, start vinylrip with <code className="font-mono">--folder</code> and <code className="font-mono">--out</code>.</p>
          </Section>
        </>
      )}
    </>
  );
}

/** Light or dark, for this browser only: it doesn't wait for the server's settings, and needs none of them. */
function Appearance() {
  const { choice, system } = useTheme();
  return (
    <Section title="Appearance">
      <Row label="Theme" hint={choice === "system" ? `${system === "dark" ? "Dark" : "Light"} now, as the system is. Kept in this browser only.`
        : "Kept in this browser only."}>
        <Segmented label="Theme" value={choice} onChange={setTheme}
          options={[{ value: "system", label: "System" }, { value: "light", label: "Light" }, { value: "dark", label: "Dark" }]} />
      </Row>
    </Section>
  );
}

/** The input the Record page starts with (it remembers the last one recorded from). */
function Recording({ s, onChange }: { s: AppSettings; onChange: (c: { device: string | null; hostapi: string | null; first: number; rate: number | null }) => void }) {
  const { devices, why, reload } = useInputs();
  const value = { device: s.record_device, hostapi: s.record_hostapi, first: s.record_first, rate: s.record_rate };
  return (
    <Section title="Recording">
      <Row label="Input" hint="What Record records from: the audio interface, which pair of its inputs, and the sample rate. Recording always makes a 24-bit WAV in the to-process folder.">
        {devices === null ? <Spinner /> : devices.length === 0 ? (
          <p className="pt-1.5 text-sm text-mute">{why ?? "No audio input found."} <Button variant="ghost" className="h-6 text-xs" onClick={reload}>Look again</Button></p>
        ) : (
          <>
            <InputPicker devices={devices} value={value} onChange={onChange} />
            {s.record_device && !devices.some((d) => d.name === s.record_device) && (
              <p className="mt-1.5 text-xs text-accent-ink">“{s.record_device}” isn't plugged in now.</p>
            )}
          </>
        )}
      </Row>
    </Section>
  );
}

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-2 sm:grid-cols-[9rem_1fr] sm:items-start">
      <div className="pt-1.5 text-xs tracking-[0.15em] text-mute uppercase">{label}</div>
      <div>
        {children}
        {hint && <p className="mt-1.5 text-xs text-mute">{hint}</p>}
      </div>
    </div>
  );
}

function Folder({ label, path, onOpen }: { label: string; path: string; onOpen: () => void }) {
  return (
    <div className="flex items-center gap-3">
      <div className="w-[9rem] shrink-0 text-xs tracking-[0.15em] text-mute uppercase">{label}</div>
      <code className="min-w-0 flex-1 truncate border border-dashed border-line-strong bg-paper px-2 py-1 font-mono text-xs" title={path}>{path}</code>
      <Button variant="ghost" className="h-7 text-xs" onClick={onOpen}><Icon name="folder" className="size-3.5" /> Open</Button>
    </div>
  );
}

function NumberField({ label, value, min, max, onCommit }: {
  label: string; value: number; min: number; max: number; onCommit: (v: number) => void;
}) {
  return (
    <label className="flex h-8 items-stretch border border-ink text-xs">
      <input type="number" step={0.5} min={min} max={max} defaultValue={value} key={value} aria-label={label}
        onBlur={(e) => {
          const v = Number(e.target.value);
          if (Number.isFinite(v) && v !== value && v >= min && v <= max) onCommit(v);
        }}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        className="tabular w-16 bg-panel px-2 text-right text-sm focus:bg-paper focus:outline-none" />
      <span className="grid place-items-center border-l border-ink px-2 text-mute">{label}</span>
    </label>
  );
}
