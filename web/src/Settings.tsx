// Settings: the web app's defaults for new rips, the Discogs token, and where files go.

import { useEffect, useState } from "react";
import { api, problem, type AppSettings, type Settings } from "./api";
import { Button, Icon, Section, Segmented, Spinner, Switch } from "./ui";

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
      const { model, clean, loud, loud_target, loud_max_gr_db } = s;
      setS(await api.saveSettings({ model, clean, loud, loud_target, loud_max_gr_db, ...change }));
      setSaved(true);
      setTimeout(() => setSaved(false), 1500);
    } catch (e) {
      setError(problem(e));
    }
  }

  return (
    <>
      <a href="#/" className="-ml-2 inline-flex items-center gap-1 rounded-md px-2 py-1 text-sm text-zinc-500 hover:text-zinc-900 dark:hover:text-zinc-100">
        <Icon name="back" className="size-3.5" /> Rips
      </a>
      <div className="mt-6 flex items-baseline justify-between">
        <h1 className="text-xl font-semibold tracking-tight">Settings</h1>
        <span className="text-xs text-zinc-500" aria-live="polite">{saved ? "Saved" : ""}</span>
      </div>
      {error && <p className="mt-4 text-sm text-red-600 dark:text-red-400">{error}</p>}
      {!s ? <div className="mt-16 flex justify-center text-zinc-400"><Spinner /></div> : (
        <>
          <Section title="New rips start with">
            <div className="space-y-6">
              <Row label="Cleanup">
                <Segmented label="Default cleanup" value={s.clean} onChange={(v) => save({ clean: v as Settings["clean"] })}
                  options={[{ value: "none", label: "None" }, { value: "light", label: "Light" },
                    { value: "standard", label: "Standard" }, { value: "heavy", label: "Heavy" }]} />
              </Row>
              <Row label="Loudness">
                <div className="flex items-center gap-3">
                  <Switch label="Raise loudness by default" checked={s.loud} onChange={(v) => save({ loud: v })} />
                  {s.loud && (
                    <>
                      <NumberField label="LUFS" value={s.loud_target} min={-20} max={-5} onCommit={(v) => save({ loud_target: v })} />
                      <NumberField label="dB max limiting" value={s.loud_max_gr_db} min={0} max={12}
                        onCommit={(v) => save({ loud_max_gr_db: v })} />
                    </>
                  )}
                </div>
              </Row>
              <Row label="Claude model" hint="Reads the screenshot and reviews the result. Opus is the most careful.">
                <Segmented label="Claude model" value={["opus", "sonnet", "haiku"].includes(s.model) ? s.model : "opus"}
                  onChange={(v) => save({ model: v })}
                  options={[{ value: "opus", label: "Opus" }, { value: "sonnet", label: "Sonnet" }, { value: "haiku", label: "Haiku" }]} />
              </Row>
            </div>
          </Section>

          <Section title="Discogs">
            <Row label="Token" hint="Finds vinyl-only releases that aren't on Apple Music. Free, from discogs.com/settings/developers.">
              {s.discogs_from_env ? (
                <p className="pt-1.5 text-sm text-zinc-600 dark:text-zinc-400">Set by the DISCOGS_TOKEN environment variable.</p>
              ) : s.discogs_token_set ? (
                <div className="flex items-center gap-3 pt-0.5">
                  <span className="inline-flex items-center gap-1.5 text-sm"><Icon name="check" className="size-4 text-emerald-600" /> Saved</span>
                  <Button variant="ghost" className="h-8 text-xs" onClick={() => save({ discogs_token: "" })}>Remove</Button>
                </div>
              ) : (
                <form className="flex gap-2" onSubmit={(e) => { e.preventDefault(); if (token.trim()) save({ discogs_token: token.trim() }).then(() => setToken("")); }}>
                  <input type="password" value={token} onChange={(e) => setToken(e.target.value)} placeholder="Paste your token" autoComplete="off"
                    aria-label="Discogs token"
                    className="h-9 min-w-0 flex-1 rounded-md bg-white px-2.5 text-sm ring-1 ring-zinc-200 dark:bg-zinc-900 dark:ring-zinc-700" />
                  <Button type="submit" variant="secondary" disabled={!token.trim()}>Save</Button>
                </form>
              )}
            </Row>
          </Section>

          <Section title="Folders">
            <div className="space-y-3">
              <Folder label="To process" path={s.inbox} onOpen={() => api.openFolder("inbox")} />
              <Folder label="MP3s" path={s.output} onOpen={() => api.openFolder("output")} />
            </div>
            <p className="mt-3 text-xs text-zinc-500">To use other folders, start vinylrip with <code className="font-mono">--folder</code> and <code className="font-mono">--out</code>.</p>
          </Section>
        </>
      )}
    </>
  );
}

function Row({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="grid gap-2 sm:grid-cols-[8rem_1fr] sm:items-start">
      <div className="pt-1.5 text-sm font-medium">{label}</div>
      <div>
        {children}
        {hint && <p className="mt-1.5 text-xs text-zinc-500">{hint}</p>}
      </div>
    </div>
  );
}

function Folder({ label, path, onOpen }: { label: string; path: string; onOpen: () => void }) {
  return (
    <div className="flex items-center gap-3">
      <div className="w-24 shrink-0 text-sm font-medium">{label}</div>
      <code className="min-w-0 flex-1 truncate font-mono text-xs text-zinc-500" title={path}>{path}</code>
      <Button variant="ghost" className="h-8 text-xs" onClick={onOpen}><Icon name="folder" className="size-3.5" /> Open</Button>
    </div>
  );
}

function NumberField({ label, value, min, max, onCommit }: {
  label: string; value: number; min: number; max: number; onCommit: (v: number) => void;
}) {
  return (
    <label className="flex items-center gap-2 text-sm text-zinc-600 dark:text-zinc-400">
      <input type="number" step={0.5} min={min} max={max} defaultValue={value} key={value} aria-label={label}
        onBlur={(e) => {
          const v = Number(e.target.value);
          if (Number.isFinite(v) && v !== value && v >= min && v <= max) onCommit(v);
        }}
        onKeyDown={(e) => e.key === "Enter" && (e.target as HTMLInputElement).blur()}
        className="tabular h-8 w-20 rounded-md bg-white px-2 text-right ring-1 ring-zinc-200 dark:bg-zinc-900 dark:ring-zinc-700" />
      {label}
    </label>
  );
}
