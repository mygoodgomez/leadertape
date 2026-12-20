// The release info (a release link, or the tracklist): the box it's typed or pasted into, what Leadertape makes of it
// as it's typed, and, for a rip waiting for its tracks to be ID'd, keeping it on the rip (so “ID tracks” starts with it).

import { Fragment, useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { api, problem, type FitCheck, type Job, type ReleaseRead, type TracklistCheck } from "./api";
import { everyWhileShown } from "./activity";
import { useDiscogs } from "./discogs";
import { FitLine, FitWarning, LookupCard, PickedCard, SearchResults, isSearch, useLookup, usePick, useSearch } from "./ReleaseSearch";
import { Button, Callout, Cover, Icon, Label, Modal, Part, cx } from "./ui";

/** "Format": the release info's forms, in a modal, for anyone who'd rather read than guess. */
function FormatHelp({ label = "Format" }: { label?: string }) {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button type="button" onClick={() => setOpen(true)} aria-haspopup="dialog"
        className="underline decoration-line-strong decoration-dotted underline-offset-4 transition-colors hover:text-ink hover:decoration-ink">
        {label}
      </button>
      <Modal open={open} onClose={() => setOpen(false)} title="Release Info input" width="medium" footer={<Button onClick={() => setOpen(false)}>Close</Button>}>
        <FormatGuide />
      </Modal>
    </>
  );
}

const OPTIONAL_LINES: [string, string][] = [
  ["Link:", "The release, so its cover, year and lengths come with it."],
  ["Tracks: A1, B2", "Under a link: which of its tracks you recorded."],
  ["Cat:", "The catalogue number."],
  ["Label:", "The label (“Label – CATNO” works too)."],
  ["Year:", "The year it came out."],
  ["Genre:", "The genre, which wins over the one worked out from the styles."],
  ["Style:", "Styles, from which the genre is worked out."],
  ["Art:", "A link to a cover image, or an image file's whole path."],
  ["# …", "A line starting with # is ignored."],
];

/** Discogs links only where they can be read (useDiscogs): a copied Discogs page is read with or without. */
function FormatGuide() {
  const discogs = useDiscogs();
  const code = "overflow-x-auto border border-line-strong bg-paper px-3 py-2.5 font-mono text-[13px] leading-relaxed whitespace-pre";
  return (
    <div className="space-y-6 text-sm leading-relaxed [&>section>*+*]:mt-2">
      <Part title="A search">
        <p>One line that isn't a link (the artist and album, the catalogue number on the spine, or the barcode) is searched for on {discogs ? "Discogs and MusicBrainz" : "MusicBrainz"} when you stop typing. Pick the pressing you have from what's found, and its link goes in the box. Press Return after the first line to type the tracks instead.</p>
        <div className={code}>{`burial untrue
HDBLP002`}</div>
      </Part>

      <Part title="A link">
        <p>To the release on {discogs ? "Bandcamp, Discogs or MusicBrainz" : "Bandcamp or MusicBrainz"}. A link is the whole release: Leadertape works out from the recording which of its tracks you recorded. For several releases, put each link on a line of its own.</p>
        <div className={code}>{`https://….bandcamp.com/album/…      (or /track/…)` + (discogs ? `
https://www.discogs.com/release/…   (or /master/…)` : "") + `
https://musicbrainz.org/release/…`}</div>
        <p className="text-mute">{discogs && "A Discogs master is read as its earliest vinyl pressing. "}A link to another shop can't be read: paste its page instead.</p>
      </Part>

      <Part title="A copied page">
        <p>On a Discogs release page, select from the artist and title down to the end of the tracklist (or the whole page) and paste it. The title, label, catalogue number, year, genre and styles are read; credits, buttons and everything from Credits or Notes down are left out. A Bandcamp album page usually works the same way. Like a link, a copied page is the whole release.</p>
      </Part>

      <Part title="A list you type">
        <p>A typed list is what you recorded, in the order you recorded it. The first line is the artist and the album, then any of the lines below, then one track per line. Positions and lengths are optional, but lengths help place each track.</p>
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

/** What Leadertape makes of `text`, asked a moment after typing stops; null while there's nothing to ask about. */
export function useCheck(text: string): Checked | null {
  const [check, setCheck] = useState<Checked | null>(null);
  useEffect(() => {
    if (!text.trim()) { setCheck(null); return; }
    let live = true;
    const t = setTimeout(() => api.checkTracklist(text).then((c) => live && setCheck({ ...c, text })).catch(() => {}), 250);
    return () => { live = false; clearTimeout(t); };
  }, [text]);
  return check;
}

/** What Leadertape makes of `text`: the text it was asked about, which typing since may have changed. */
export type Checked = TracklistCheck & { text: string };

/** Whether the text can go to the rip: nothing (none), or something Leadertape reads. A search isn't: it's words to
 * find the release by, not the release info. */
export function sendable(text: string, check: TracklistCheck | null): boolean {
  return !text.trim() || (!isSearch(text) && check !== null && check.readable);
}

export { isSearch };

/** The three ways to give it, side by side under the empty box, searching first, each with an example. (A copied page
 * is in "Format", by "Typed out".) */
const hints = (discogs: boolean): [string, string, string?][] => [
  ["A search", "The artist and album, or the catalogue number on the spine: pick your pressing from what's found.",
    "burial untrue"],
  ["A link", `${discogs ? "Bandcamp, Discogs or MusicBrainz" : "Bandcamp or MusicBrainz"}: brings the tracks, lengths, year, label and cover.`,
    "https://octoocta.bandcamp.com/album/resonant-body"],
  ["Typed out", "Artist – Album, then one track a line.",
    "DJ Koze – Pick Up\nA  Pick Up (12\" Extended Disco Version)  10:01\nB  The Love Truck  9:50"],
];

/** The release info box's search, its pick and the pick's check against the recording, given to ReleaseInfoField:
 * `memo` names the box (a rip's id, or "new"), so "Back to the results" outlives it being drawn anew; `fit` and
 * `onKeep`, on a rip whose recording is in. */
type SearchProps = { memo?: string; fit?: FitCheck | null; onKeep?: () => Promise<void> };

/** The release info box, the same on New rip, while recording, and on a rip before its tracks are ID'd: a label
 * (with the guide by it), the field at full width, a line for a link and growing with typed lines; under it, what
 * Leadertape made of it. Empty: the three ways to give it (or `empty`, instead). A question (is this line the
 * artist or the album?): the question at the left, with a button for each answer, and the tracks as read so far
 * at the right. Read: each release at the left (`cover`, if there's one yet, and what was read) and the tracks
 * at the right (with no tracks listed, as for a link on its own, the releases across the whole width), then `note`. Otherwise, what's missing. `disabled`: not yet loaded, or no longer to be changed. */
const BOX_LINES = 6;      // the release info box grows to this many lines, at most, then scrolls

/** The release info box as tall as its text, from one line to `BOX_LINES`; a height it was dragged to stays the least
 * (it's told by not being the height last set here). */
function fitBox(el: HTMLTextAreaElement | null) {
  if (!el) return;
  const css = getComputedStyle(el);
  const px = (v: string) => parseFloat(v) || 0;
  const borders = px(css.borderTopWidth) + px(css.borderBottomWidth);
  const most = px(css.lineHeight) * BOX_LINES + px(css.paddingTop) + px(css.paddingBottom) + borders;
  const dragged = el.style.height && el.style.height !== el.dataset.fitted ? px(el.style.height) : 0;
  el.style.height = "auto";                       // (so it can shrink: scrollHeight is at least its height)
  const wants = el.scrollHeight + borders;
  const height = Math.max(Math.min(wants, most), dragged);
  el.style.height = el.dataset.fitted = `${height}px`;
  el.style.overflowY = wants > height + 1 ? "auto" : "hidden";
}

export function ReleaseInfoField({ text, onText, check, note, empty, cover = null, disabled = false, memo = "new", fit = null, onKeep }: {
  text: string; onText: (t: string) => void; check: Checked | null; note?: ReactNode; empty?: ReactNode;
  cover?: string | null; disabled?: boolean;
} & SearchProps) {
  const discogs = useDiscogs();
  const box = useRef<HTMLTextAreaElement>(null);
  // A search box at first: one line, growing with what's in it (lines that wrap too), up to 6, then scrolling; or
  // dragged taller.
  useLayoutEffect(() => fitBox(box.current), [text]);
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    let width = el.clientWidth;
    const seen = new ResizeObserver(() => {
      if (el.clientWidth !== width) {            // (narrower or wider: its lines wrap differently)
        width = el.clientWidth;
        fitBox(el);
      }
    });
    seen.observe(el);
    return () => seen.disconnect();
  }, []);
  const searching = useSearch(text);
  const now = text.trim() && !searching ? check : null;
  const read = now?.readable ? now : null;
  // An answer is the whole text rewritten: asked only while the text is still the one the question is about.
  const question = now && !now.readable && now.text === text ? now.question : null;
  // What's wrong, said of the text in the box, or of release info typed before it (so it doesn't blink out at each
  // key while typing): never of a search's words, as the box has them a moment after a pick, before its link is read.
  const problem = now && !now.readable && (now.text === text || !isSearch(now.text)) ? now.problem : null;
  // The pick (from this box's search), and how it fits the recording, when it's still what's in the box.
  const pick = usePick(memo, text);
  const fitNow = fit && fit.link === text.trim() ? fit : null;
  const lookup = useLookup(text, !!read && read.listed.length > 0 && !/\S+:\/\//.test(text));
  const back = pick.words ? () => onText(pick.words!) : null;
  // With no words to go back to (the page was opened again since), the warning's button empties the box to search.
  const searchAgain = () => { onText(""); box.current?.focus(); };
  const warning = fitNow?.state === "misfit" && onKeep && (
    <div className="mt-4"><FitWarning fit={fitNow} onBack={back ?? searchAgain} backLabel={back ? undefined : "Search again"} onKeep={onKeep} /></div>
  );
  function picked(link: string, words: string) {
    pick.remember(words, link);
    onText(link);
    box.current?.blur();                 // so the next key doesn't edit the link
  }
  /** Another release for a typed list: its link on a Link: line under the first line, the tracks as typed. */
  function linked(url: string) {
    const lines = text.split("\n").filter((l) => !/^\s*link\s*:/i.test(l));
    onText([lines[0], `Link: ${url}`, ...lines.slice(1)].join("\n"));
  }
  return (
    <div className="@container">
      <div className="mb-2">
        <Label>Search for the release, or paste its link, or type its tracks</Label>
      </div>
      <div className="relative">
        {/* (Centred on the first line: below the box's border and padding, as tall as a line of its text.) */}
        <span className="pointer-events-none absolute top-[calc(1px+0.5rem)] left-3 flex h-[calc(13px*1.625)] items-center text-mute">
          <Icon name="search" className="size-3.5" />
        </span>
        <textarea ref={box} value={text} onChange={(e) => onText(e.target.value)} rows={1} spellCheck={false} disabled={disabled}
          aria-label="Release info" placeholder="Artist and album, or the catalogue number"
          // (Dragged no shorter than one line: its borders, padding and a line of its text.)
          className={cx("block min-h-[calc(2px+1rem+13px*1.625)] w-full resize-y overflow-y-hidden border border-ink bg-panel py-2 pr-3 pl-9 font-mono text-[13px] leading-relaxed",
            "placeholder:text-faint focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-60")} />
      </div>
      <div className="mt-4 text-xs" aria-live="polite">
        {!text.trim() ? (empty ?? (
          <div className="grid gap-4 @xl:grid-cols-3 @xl:gap-6">
            {hints(discogs).map(([title, what, example]) => (
              <div key={title}>
                <div className="mb-1 flex items-baseline justify-between gap-4 text-[0.68rem] font-medium tracking-[0.15em] uppercase">
                  {title}
                  {/* (The guide to typing it, by the way that's typed.) */}
                  {example?.includes("\n") && <span className="shrink-0 font-normal text-mute [&>button]:uppercase"><FormatHelp /></span>}
                </div>
                <p className="leading-relaxed text-mute">{what}</p>
                {example?.includes("\n") ? (
                  // A typed list: "e.g." and then its lines as they'd be typed.
                  <p className="mt-1 leading-relaxed whitespace-pre-wrap text-mute">e.g.{"\n"}{example}</p>
                ) : example && (
                  // "e.g." kept with the link, which may break after a slash (and only if it must, anywhere).
                  <p className="mt-1 leading-relaxed text-mute [overflow-wrap:anywhere]">
                    e.g.{"\u00a0"}{example.split(/(?<=\/)(?!\/)/).map((part, i) => <Fragment key={i}>{i > 0 && <wbr />}{part}</Fragment>)}
                  </p>
                )}
              </div>
            ))}
          </div>
        )) : searching ? (
          <SearchResults searching={searching} onPick={(p, words) => picked(p.link, words)} />
        ) : pick.pressing && !problem ? (
          <>
            <PickedCard pressing={pick.pressing} onBack={back}>{fitNow && <FitLine fit={fitNow} />}</PickedCard>
            {warning}
            {note && <p className="mt-4 text-mute">{note}</p>}
          </>
        ) : question ? (
          <div className="grid grid-cols-2 gap-6">
            <Callout title={question.ask}>
              <p>{question.why}</p>
              <div className="mt-3 flex flex-wrap gap-2">
                {question.answers.map((a) => (
                  <Button key={a.label} disabled={disabled} onClick={() => onText(a.text)}>{a.label}</Button>
                ))}
              </div>
            </Callout>
            <Tracks check={now!} />
          </div>
        ) : problem ? <p className="text-accent-ink">{problem}</p>
        : read ? (
          <>
            {/* The tracks at the right; with none listed (a link on its own), what was read takes the whole width. */}
            <div className={cx("grid gap-6", read.listed.length > 0 && "grid-cols-[minmax(0,2fr)_minmax(0,3fr)]")}>
              <div className="space-y-4">
                {lookup ? <LookupCard found={lookup.found} line={lookup.line} onLink={linked} />
                  : read.read.map((r, i) => <Release key={i} release={r} cover={i === 0 ? cover : null} />)}
                {fitNow && <FitLine fit={fitNow} />}
                {read.notes.map((n) => <p key={n} className="text-mute">{n}</p>)}
              </div>
              <Tracks check={read} />
            </div>
            {warning}
            {note && <p className="mt-4 text-mute">{note}</p>}
          </>
        ) : null}
      </div>
    </div>
  );
}

/** A release as the release info gives it: its cover (or the disc), album, artist, label // cat // year, and
 * what Leadertape will do with it. A link on its own has only the last. */
function Release({ release: r, cover }: { release: ReleaseRead; cover: string | null }) {
  const named = r.artist || r.album;
  const details = [r.label, r.catno, r.year].filter(Boolean).join(" // ");
  const read = (
    <p className="flex items-baseline gap-1.5 text-ink-2">
      <Icon name="check" className="size-3 shrink-0 translate-y-0.5" /><span>{r.read}</span>
    </p>
  );
  if (!named) return read;
  return (
    <div className="flex min-w-0 gap-4">
      <Cover url={cover} className="size-16" />
      <div className="min-w-0 space-y-1">
        <p className="truncate text-sm font-bold">{r.album || r.artist}</p>
        {r.album && r.artist && <p className="truncate text-sm">{r.artist}</p>}
        {details && <p className="truncate text-mute">{details}</p>}
        {read}
      </div>
    </div>
  );
}

/** The tracks the release info lists, at the right of what was read (none for a link on its own). */
function Tracks({ check }: { check: TracklistCheck }) {
  if (!check.listed.length) return <div />;
  return (
    <ol aria-label="Tracks" className="self-start border-y border-dashed border-line-strong text-sm">
      {check.listed.map((t, i) => (
        <li key={i} className="flex items-baseline gap-4 border-dashed border-line-strong py-1.5 [&+&]:border-t">
          <span className="tabular w-8 shrink-0 text-mute">{t.position}</span>
          <span className="min-w-0 flex-1 truncate">{t.artist ? `${t.artist} – ${t.title}` : t.title}</span>
          <span className="tabular shrink-0 text-mute">{t.time}</span>
        </li>
      ))}
    </ol>
  );
}

/** Whether two versions of the release info are the same, but for blank space after it. */
const same = (a: string, b: string | null) => b !== null && a.trimEnd() === b.trimEnd();

/** A rip's tracklist, as typed here, kept on the rip a moment after typing stops (once it reads, or is emptied).
 * `flush` sends what's waiting at once (before Stop or ID tracks); `onSaved` gets the rip as it is then. Another
 * page's change (a phone at the turntable) shows here, unless something's being typed. */
export function useRipTracklist(id: string, onSaved?: (job: Job) => void) {
  const [text, setText] = useState<string | null>(null);         // null until it's loaded
  const [error, setError] = useState<string | null>(null);
  const saved = useRef<string | null>(null);
  const check = useCheck(text ?? "");

  useEffect(() => {
    let live = true;
    const load = () => api.tracklist(id).then((t) => {
      if (!live) return;
      const server = t.text ?? "";
      // The server keeps it as a file, ending in a newline: what's shown stays as it is when that's all that differs,
      // or the box would grow a line by itself a moment after a pick.
      setText((now) => (now === null ? server
        : same(now, saved.current) && !same(now, server) ? server : now));
      saved.current = server;
    }).catch(() => {});
    load();
    const stop = everyWhileShown(load, 5000);
    return () => { live = false; stop(); };
  }, [id]);

  const waiting = text !== null && text.trim() !== (saved.current ?? "").trim() && sendable(text, check) ? text : null;

  async function flush() {
    if (waiting === null) return;
    saved.current = waiting;
    setError(null);
    try {
      const job = await api.setTracklist(id, waiting.trim() ? waiting : null);
      onSaved?.(job);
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
