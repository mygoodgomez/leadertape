// The release info (a release link, or the tracklist): the box it's typed or pasted into, what vinylrip makes of it
// as it's typed, and, for a rip waiting for its tracks to be ID'd, keeping it on the rip (so “ID tracks” starts with it).

import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, problem, type TracklistCheck } from "./api";
import { Button, Icon, Label, Modal, Part, cx } from "./ui";

const EXAMPLE = `A link to the release, or one per line for several:
  https://….bandcamp.com/album/…      (or /track/…)
  https://music.apple.com/…/album/…
  https://www.discogs.com/release/…   (or /master/…)

Or the tracklist, copied from a Bandcamp, Apple Music or Discogs page,
or typed. Positions, lengths and lines like Label: are optional;
Link: (with Tracks: A1, B2), Genre:, Style: and Art: work too.

DJ Chupacabra – Modem
Label: Haws
Cat: HAWS009
Year: 2019
A1  Modem            5:41
A2  Second Track     6:02
B1  Another One      4:30`;

/** "What vinylrip reads": the release info's forms, in a modal, for anyone who'd rather read than guess. */
function FormatHelp({ label = "what vinylrip reads" }: { label?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} aria-haspopup="dialog"
        className="cursor-pointer underline decoration-line-strong decoration-dotted underline-offset-4 transition-colors hover:text-ink hover:decoration-ink">
        {label}
      </button>
      <Modal open={open} onClose={() => setOpen(false)} title="Release info" footer={<Button onClick={() => setOpen(false)}>Close</Button>}>
        <FormatGuide />
      </Modal>
    </>
  );
}

const OPTIONAL_LINES: [string, string][] = [
  ["Link:", "The release, so its cover, year and previews come with it."],
  ["Tracks: A1, B2", "Under a link: which of its tracks you recorded."],
  ["Cat:", "The catalogue number."],
  ["Label:", "The label (“Label – CATNO” works too)."],
  ["Year:", "The year it came out."],
  ["Genre:", "The genre, which wins over the one worked out from the styles."],
  ["Style:", "Styles, from which the genre is worked out."],
  ["Art:", "A link to a cover image, or an image file's whole path."],
  ["# …", "A line starting with # is ignored."],
];

function FormatGuide() {
  const code = "overflow-x-auto border border-line-strong bg-paper px-3 py-2.5 font-mono text-[13px] leading-relaxed whitespace-pre";
  return (
    <div className="space-y-6 text-sm leading-relaxed [&>section>*+*]:mt-2">
      <Part title="A link">
        <p>To the release on Bandcamp, Apple Music or Discogs. A link is the whole release: vinylrip works out from the recording which of its tracks you recorded. For several releases, put each link on a line of its own.</p>
        <div className={code}>{`https://….bandcamp.com/album/…      (or /track/…)
https://music.apple.com/…/album/…
https://www.discogs.com/release/…   (or /master/…)`}</div>
        <p className="text-mute">A Discogs master is read as its earliest vinyl pressing. A link to another shop can't be read: paste its page instead.</p>
      </Part>

      <Part title="A copied page">
        <p>On a Discogs release page, select from the artist and title down to the end of the tracklist (or the whole page) and paste it. The title, label, catalogue number, year, genre and styles are read; credits, buttons and everything from Credits or Notes down are left out. A Bandcamp or Apple Music album page usually works the same way. Like a link, a copied page is the whole release.</p>
      </Part>

      <Part title="A list you type">
        <p>A typed list is what you recorded, in the order you recorded it. The first line is the artist and the album, then any of the lines below, then one track per line. Positions and lengths are optional, but lengths help when a track has no preview to match against.</p>
        <div className={code}>{`DJ Chupacabra – Modem       ← artist – album
Label: Haws                 ← optional lines
Cat: HAWS009
Year: 2019
A1  Modem            5:41   ← position, title, length
A2  Second Track     6:02
B1  Another One      4:30`}</div>
        <p>For a compilation, leave out the artist on the first line and write each track as “Artist – Title”. Artist: and Album: lines work instead of the first line, and a new Album: partway down starts another release.</p>
      </Part>

      <Part title="Lines you can add">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
          {OPTIONAL_LINES.map(([line, what]) => (
            <div key={line} className="contents">
              <dt className="font-mono text-[13px] whitespace-nowrap">{line}</dt>
              <dd className="text-ink-2">{what}</dd>
            </div>
          ))}
        </dl>
        <p className="text-mute">Misspelt header lines (Artsit:, Released:) are read too, and the box says how it read them.</p>
      </Part>
    </div>
  );
}

/** What vinylrip makes of `text`, asked a moment after typing stops; null while there's nothing to ask about. */
export function useCheck(text: string): TracklistCheck | null {
  const [check, setCheck] = useState<TracklistCheck | null>(null);
  useEffect(() => {
    if (!text.trim()) { setCheck(null); return; }
    let live = true;
    const t = setTimeout(() => api.checkTracklist(text).then((c) => live && setCheck(c)).catch(() => {}), 250);
    return () => { live = false; clearTimeout(t); };
  }, [text]);
  return check;
}

/** Whether the text can go to the rip: nothing (none), or something vinylrip reads. */
export function sendable(text: string, check: TracklistCheck | null): boolean {
  return !text.trim() || (check !== null && check.readable);
}

/** The three ways to give it, side by side under the empty box. */
const HINTS: [string, string][] = [
  ["A link", "Bandcamp, Apple Music or Discogs: brings the tracks, lengths, year, label and cover."],
  ["A copied page", "On Discogs, copy from the title to the end of the tracklist."],
  ["Typed", "Artist – Album, then one track a line. As loose as you like."],
];

/** The box as New rip lays it out: a label (with the guide by it), the field at full width, a line for a link
 * and growing with typed lines; under it, empty, the three ways to give it; filled, what was read at the left and
 * the tracks listed at the right, then `note`. */
export function ReleaseInfoField({ text, onText, check, note }: {
  text: string; onText: (t: string) => void; check: TracklistCheck | null; note?: ReactNode;
}) {
  const link = /^\s*\S+:\/\/\S+\s*$/.test(text);
  const rows = link ? 1 : Math.min(Math.max(text.split("\n").length + 1, 3), 14);
  const read = text.trim() && check?.readable ? check : null;
  return (
    <div>
      <div className="mb-2 flex items-baseline justify-between gap-4">
        <Label>A release link, a copied Discogs page, or the tracks typed</Label>
        <span className="shrink-0 text-xs text-mute"><FormatHelp label="How to type it" /></span>
      </div>
      <textarea value={text} onChange={(e) => onText(e.target.value)} rows={rows} spellCheck={false}
        aria-label="Release info" placeholder="Paste or type here"
        className={cx("block w-full resize-y border border-ink bg-panel px-3 py-2 font-mono text-[13px] leading-relaxed",
          "placeholder:text-faint focus:border-accent focus:outline-none")} />
      <div className="mt-4 text-xs" aria-live="polite">
        {!text.trim() ? (
          <div className="grid grid-cols-3 gap-6">
            {HINTS.map(([title, what]) => (
              <div key={title}>
                <div className="mb-1 text-[0.68rem] font-medium tracking-[0.15em] uppercase">{title}</div>
                <p className="leading-relaxed text-mute">{what}</p>
              </div>
            ))}
          </div>
        ) : check && !check.readable ? <p className="text-accent-ink">{check.problem}</p>
        : read ? (
          <>
            <div className="grid grid-cols-[minmax(0,2fr)_minmax(0,3fr)] gap-6">
              <div className="space-y-1">
                {read.releases.map((r) => (
                  <p key={r} className="flex items-baseline gap-1.5 text-sm">
                    <Icon name="check" className="size-3.5 shrink-0 translate-y-0.5" /><span>{r}</span>
                  </p>
                ))}
                {read.notes.map((n) => <p key={n} className="pl-5 text-mute">{n}</p>)}
              </div>
              {read.listed.length > 0 && (
                <ol aria-label="Tracks" className="border-y border-dashed border-line-strong text-sm">
                  {read.listed.map((t, i) => (
                    <li key={i} className="flex items-baseline gap-4 border-dashed border-line-strong py-1.5 [&+&]:border-t">
                      <span className="tabular w-8 shrink-0 text-mute">{t.position}</span>
                      <span className="min-w-0 flex-1 truncate">{t.artist ? `${t.artist} – ${t.title}` : t.title}</span>
                      <span className="tabular shrink-0 text-mute">{t.time}</span>
                    </li>
                  ))}
                </ol>
              )}
            </div>
            {note && <p className="mt-4 text-mute">{note}</p>}
          </>
        ) : null}
      </div>
    </div>
  );
}

/** The box, and under it what's read from it (or what's missing, or how to write one). A link is a line: the box
 * opens out to a tracklist's height once there's more than one line in it (or the placeholder's example). */
export function TracklistField({ text, onText, check, compact = false, disabled = false }: {
  text: string; onText: (t: string) => void; check: TracklistCheck | null; compact?: boolean; disabled?: boolean;
}) {
  const lines = text.split("\n").length;
  const rows = compact ? Math.min(Math.max(lines + 1, 3), 14) : 14;
  return (
    <div>
      <textarea value={text} onChange={(e) => onText(e.target.value)} rows={rows} spellCheck={false} disabled={disabled}
        aria-label="Release info" placeholder={compact ? "A link to the release, or the tracklist" : EXAMPLE}
        className={cx("block w-full resize-y border border-line-strong bg-paper px-3 py-2 font-mono text-[13px] leading-relaxed",
          "placeholder:text-faint focus:border-ink focus:outline-none disabled:opacity-60")} />
      <div className="mt-1.5 space-y-1 text-xs text-mute" aria-live="polite">
        {text.trim() && check ? (check.readable ? (
          <>
            {check.releases.map((r) => (
              <p key={r} className="flex items-baseline gap-1.5 text-ink">
                <Icon name="check" className="size-3.5 shrink-0 translate-y-0.5" /><span>{r}</span>
              </p>
            ))}
            {check.notes.map((n) => <p key={n} className="pl-5">{n}</p>)}
          </>
        ) : <p className="text-accent-ink">{check.problem}</p>) : (
          <p>
            A Bandcamp, Apple Music or Discogs link, a tracklist copied from one of their pages, or one you
            type: <FormatHelp />.
          </p>
        )}
      </div>
    </div>
  );
}

/** A rip's tracklist, as typed here, kept on the rip a moment after typing stops (once it reads, or is emptied).
 * `flush` sends what's waiting at once (before Stop or Find tracks). Another page's change (a phone at the
 * turntable) shows here, unless something's being typed. */
export function useRipTracklist(id: string) {
  const [text, setText] = useState<string | null>(null);         // null until it's loaded
  const [error, setError] = useState<string | null>(null);
  const saved = useRef<string | null>(null);
  const check = useCheck(text ?? "");

  useEffect(() => {
    let live = true;
    const load = () => api.tracklist(id).then((t) => {
      if (!live) return;
      const server = t.text ?? "";
      setText((now) => (now === null || now === saved.current ? server : now));
      saved.current = server;
    }).catch(() => {});
    load();
    const t = setInterval(load, 5000);
    return () => { live = false; clearInterval(t); };
  }, [id]);

  const waiting = text !== null && text.trim() !== (saved.current ?? "").trim() && sendable(text, check) ? text : null;

  async function flush() {
    if (waiting === null) return;
    saved.current = waiting;
    setError(null);
    try {
      await api.setTracklist(id, waiting.trim() ? waiting : null);
    } catch (e) {
      setError(problem(e));                      // not sent again until it's changed
    }
  }

  useEffect(() => {
    if (waiting === null) return;
    const t = setTimeout(flush, 600);
    return () => clearTimeout(t);
  }, [waiting]); // eslint-disable-line react-hooks/exhaustive-deps

  return { text: text ?? "", loaded: text !== null, setText, check, error, flush };
}
