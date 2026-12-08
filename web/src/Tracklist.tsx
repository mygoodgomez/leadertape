// The tracklist or release link: the box it's typed or pasted into, what vinylrip makes of it as it's typed, and,
// for a rip waiting for its tracks to be found, keeping it on the rip (so Find tracks starts with it).

import { useEffect, useRef, useState } from "react";
import { api, problem, type TracklistCheck } from "./api";
import { Icon, Tip, cx } from "./ui";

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

const FORMAT_TIP = "A link to the release on Bandcamp (an album or track page), Apple Music or Discogs (a release or " +
  "master page) is the whole release: the recording shows which tracks are on it; put each link on its own line for " +
  "several releases. So, usually, is a tracklist copied from a Bandcamp or Apple Music page, and always one from a " +
  "Discogs page. " +
  "A list you type is what you recorded: a first line “Artist – Album” (or Artist: and Album: lines; a new Album: " +
  "starts another release), then one track per line, with its position and length if you have them. For a " +
  "compilation, leave out the artist and write each track as “Artist – Title”. Optional lines: Link:, Cat:, Year:, " +
  "Genre:, Label:, Style:, Art: (a cover image link, or a JPEG or PNG's whole path), and Tracks: A1, B2 to say which of a linked release's tracks " +
  "you recorded. Lines starting with # are ignored.";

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
        aria-label="Tracklist or release link" placeholder={compact ? "A link to the release, or the tracklist" : EXAMPLE}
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
            type: <Tip tip={FORMAT_TIP}>what vinylrip reads</Tip>.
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
