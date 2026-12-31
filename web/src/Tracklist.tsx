// The release info (a release link, or the tracklist): the box it's typed or pasted into, what Leadertape makes of it
// as it's typed, and, for a rip waiting for its tracks to be ID'd, keeping it on the rip (so “ID tracks” starts with it).

import { useEffect, useLayoutEffect, useRef, useState, type ReactNode, type RefObject } from "react";
import { api, problem, type FitCheck, type Job, type ReleaseRead, type TracklistCheck } from "./api";
import { everyWhileShown } from "./activity";
import { Cover } from "./Cover";
import { useDiscogs } from "./discogs";
import { Modal, Part } from "./Modal";
import { AsTyped, FitAnswer, LookupCard, PickedCard, SearchResults, isSearch, useLookup, usePick, useReleases, useSearch } from "./ReleaseSearch";
import { Button, cx, help, Icon, Spinner, Stepper, Warn } from "./ui";
import { MOST_TRACKS, NOT_RELEASED, asTyped, countSaid, lookedUp, notReleased, withCount } from "./unreleased";

/** "How to type them": the release info's forms, in a modal, for anyone who'd rather read than guess. */
function FormatHelp() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="quiet" small className="-mx-1.5" onClick={() => setOpen(true)} aria-haspopup="dialog">How to type them</Button>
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
  ["Lookup: none", "Nothing is looked up. With no tracks typed, the record isn't released: they're found from the gaps."],
  ["Count: 4", "Under that, how many tracks to find."],
  ["# …", "A line starting with # is ignored."],
];

/** Discogs links only where they can be read (useDiscogs): a copied Discogs page is read with or without. */
function FormatGuide() {
  const discogs = useDiscogs();
  const code = "overflow-x-auto border border-line-strong bg-paper px-3 py-3 font-mono text-sm leading-relaxed whitespace-pre";
  return (
    <div className="space-y-6 text-sm leading-relaxed [&>section>*+*]:mt-2">
      <Part title="A search">
        <p>One line that isn't a link (the artist and album, the catalogue number on the spine, or the barcode) is searched for on {discogs ? "Discogs and MusicBrainz" : "MusicBrainz"} when you stop typing. Pick the pressing you have from what's found. Press Return after the first line to type the tracks instead.</p>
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

      <Part title="A mix, with the time each track starts">
        <p>Put the time each track starts first on its line, then “Artist – Title”: m:ss, or h:mm:ss from an hour. The first is 0:00, and each is later than the last. ID tracks starts each track at its time, with no gap or fade between them. A length still goes at the end of a line.</p>
        <div className={code}>{`Delmar Quist – Live at Ferric
0:00  Halden Ross – Tannoy             ← start, artist – title
5:48  Mira Okonjo – Glass Elevator
12:09 Halden Ross – Quiet Hours`}</div>
      </Part>

      <Part title="Lines you can add">
        <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1.5">
          {OPTIONAL_LINES.map(([line, what]) => (
            <div key={line} className="contents">
              <dt className="font-mono text-sm whitespace-nowrap">{line}</dt>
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

/** The release info box's search, its pick and the pick's check against the recording, given to ReleaseInfoField:
 * `memo` names the box (a rip's id, or "new"), so "Back to the results" outlives it being drawn anew; `fit` and
 * `onKeep`, on a rip whose recording is in. */
type SearchProps = { memo?: string; fit?: FitCheck | null; onKeep?: () => Promise<void> };

/** The release info, the same on New rip, while recording, and on a rip before its tracks are ID'd: a field, a line for a
 * link and growing with typed lines, and under it what Leadertape made of it. Empty: what else it takes, and the guide to
 * typing it (or `empty`, instead). A search: what it found. One of those picked: its card, where the field was, with the
 * way back to the results (`backLabel`). A question (is this line the artist or the album?): a button for each answer
 * beside it, and the tracks as read so far under it. Read: each release at the left (`cover`, if there's one yet, and
 * what was read) and the tracks at the right (with no tracks listed, as for a link on its own, the releases across the
 * whole width). Otherwise, what's missing. Under the release, on a rip whose recording is in, whether it fits. For a record
 * that isn't released: its card, where the field was (`none`: whether the empty field offers that).
 * `disabled`: not yet loaded, or no longer to be changed. */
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

/** The field: a search box at first, one line, growing with what's in it (lines that wrap too), up to 6, then scrolling;
 * or dragged taller. */
function InfoBox({ text, onText, disabled, box }: {
  text: string; onText: (t: string) => void; disabled: boolean; box: RefObject<HTMLTextAreaElement | null>;
}) {
  useLayoutEffect(() => fitBox(box.current), [text, box]);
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
  }, [box]);
  return (
    <div className="relative">
      {/* (Centred on the first line: below the box's border and padding, as tall as a line of its text.) */}
      <span className="pointer-events-none absolute top-[5px] left-3 flex h-5.5 items-center text-mute">
        <Icon name="search" className="size-3.5" />
      </span>
      <textarea ref={box} value={text} onChange={(e) => onText(e.target.value)} rows={1} spellCheck={false} disabled={disabled}
        aria-label="Release info" placeholder="Artist and album, or the catalogue number"
        // (Dragged no shorter than one line: its borders, padding and a line of its text.)
        className={cx("block min-h-control w-full resize-y overflow-y-hidden border border-ink bg-panel py-1 pr-3 pl-9 font-mono text-sm leading-5.5",
          "placeholder:text-mute focus:border-accent focus:outline-none disabled:cursor-not-allowed disabled:border-dashed disabled:border-faint disabled:text-mute")} />
    </div>
  );
}

export function ReleaseInfoField({ text, onText, check, empty, cover = null, disabled = false, memo = "new", fit = null, onKeep,
  backLabel = "Back to the results", focused = false, none = true }: {
  text: string; onText: (t: string) => void; check: Checked | null; empty?: ReactNode; cover?: string | null;
  disabled?: boolean; backLabel?: string; none?: boolean; focused?: boolean;       // focused: it's typed in from the start
} & SearchProps) {
  const discogs = useDiscogs();
  const box = useRef<HTMLTextAreaElement>(null);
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
  const typed = !!read && read.listed.length > 0 && !/\S+:\/\//.test(text);
  const lookup = useLookup(text, typed && read.lookup);
  // The release its link is of: the pressing picked, or, for one that wasn't picked from what was found (pasted, or the
  // page opened again since), as its catalog has it, once it's read.
  const [linkRead] = useReleases(!pick.pressing && (pick.picked || fitNow) ? [text.trim()] : []);
  const release = pick.pressing ?? (linkRead && linkRead !== "unread" ? linkRead.found : null);
  // Another picked since the last was checked: it's being checked too.
  const answer = (fitNow || (pick.picked && fit)) && (
    <FitAnswer fit={fitNow} onKeep={disabled ? undefined : onKeep} onUse={(link) => picked(link, pick.words)} />
  );
  function picked(link: string, words: string | null) {
    pick.remember(words, link);
    onText(link);
  }
  const back = () => {
    onText(pick.words ?? "");
    if (!pick.words) typeAt.current = 0;             // (picked by "Use … instead", with nothing found to go back to)
  };
  // Where typing goes on once the text has changed: at the start of the box emptied, or where an answer leaves
  // something still to type.
  const typeAt = useRef<number | null>(null);
  useLayoutEffect(() => {
    if (typeAt.current === null || !box.current) return;
    box.current.focus();
    box.current.setSelectionRange(typeAt.current, typeAt.current);
    typeAt.current = null;
  }, [text]);
  useEffect(() => { if (focused && !disabled) box.current?.focus(); }, [focused, disabled]);
  /** Another release for a typed list: its link on a Link: line under the first line, the tracks as typed. */
  function linked(url: string) {
    const lines = text.split("\n").filter((l) => !/^\s*link\s*:/i.test(l));
    onText([lines[0], `Link: ${url}`, ...lines.slice(1)].join("\n"));
  }
  const unreleased = notReleased(text);
  if (unreleased) {
    const leave = (then: string) => { typeAt.current = 0; onText(then); };
    return <NotReleased count={unreleased.count} disabled={disabled} onCount={(n) => onText(withCount(text, n))}
      onBack={() => leave("")} onType={() => leave("\n")} />;             // (two lines: what's typed is a list from the start)
  }
  if (pick.picked && linkRead !== "unread" && !problem) {
    return (
      <div className="@container text-xs" aria-live="polite">
        {release ? <PickedCard pressing={release} onBack={disabled ? null : back} backLabel={pick.words ? backLabel : "Search again"} />
          : <p role="status" className="flex min-h-[58px] items-center gap-2 text-sm text-mute"><Spinner /> Reading the release</p>}
        {answer && <div className="mt-4 border-t border-line pt-4">{answer}</div>}
      </div>
    );
  }
  return (
    <div className="@container">
      <InfoBox text={text} onText={onText} disabled={disabled} box={box} />
      <div className="mt-3 text-xs" aria-live="polite">
        {!text.trim() ? (empty ?? (
          <>
            <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-1">
              <p className="text-mute">Or paste a {discogs ? "Discogs, MusicBrainz or Bandcamp" : "MusicBrainz or Bandcamp"} link, or type the tracks, one a line.</p>
              <FormatHelp />
            </div>
            {none && (
              <div className="mt-3 flex items-center justify-between gap-4 border-t border-line pt-3">
                <p className="min-w-0 text-mute"><b className="text-ink">No release</b> // A white label, a dubplate, a test pressing, your own cut, a mix: nothing to look up or type.</p>
                <Button small disabled={disabled} onClick={() => onText(NOT_RELEASED)}>Not released</Button>
              </div>
            )}
          </>
        )) : searching ? (
          <SearchResults searching={searching} onPick={(p, words) => picked(p.link, words)} />
        ) : question ? (
          <div className="mt-4 space-y-4 border-t border-line pt-4">
            <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
              <p className="text-sm font-bold" {...help(question.why)}>{question.ask}</p>
              {question.answers.map((a) => (
                <Button key={a.label} disabled={disabled} onClick={() => { typeAt.current = a.caret ?? null; onText(a.text); }}>{a.label}</Button>
              ))}
            </div>
            <Tracks check={now!} />
          </div>
        ) : problem ? <Warn>{problem}</Warn>
        : read ? (
          <>
            {/* The tracks at the right; with none listed (a link on its own), what was read takes the whole width. */}
            <div className={cx("grid gap-6", read.listed.length > 0 && "grid-cols-[minmax(0,2fr)_minmax(0,3fr)]")}>
              <div className="space-y-4">
                {typed && !read.lookup ? <AsTyped onLookup={() => onText(lookedUp(text))} />
                  : lookup ? <LookupCard found={lookup.found} line={lookup.line} onLink={linked} onNone={() => onText(asTyped(text))} />
                  : fitNow && release ? <PickedCard pressing={release} onBack={null} backLabel={backLabel} />
                  : read.read.map((r, i) => <Release key={i} release={r} cover={i === 0 ? cover : null} />)}
                {read.listed.some((t) => t.starts) && (
                  <>
                    {(lookup || !read.lookup) && <ReadAs>{read.read[0].read}</ReadAs>}
                    <p className="text-mute">Read as a mix: ID tracks starts each track at its time, with no gap or fade between them. You can move any start in the review.</p>
                  </>
                )}
                {read.notes.map((n) => <p key={n} className="text-mute">{n}</p>)}
              </div>
              {read.listed.length > 0 && <Tracks check={read} />}
            </div>
            {answer && <div className="mt-4 border-t border-line pt-4">{answer}</div>}
          </>
        ) : null}
      </div>
    </div>
  );
}

/** The record isn't released: what ID tracks does instead of looking it up, how many tracks to find, if it's to be said, and
 * the ways back: to the search, and to typing the tracks. */
function NotReleased({ count, disabled, onCount, onBack, onType }: {
  count: number | null; disabled: boolean; onCount: (n: number | null) => void; onBack: () => void; onType: () => void;
}) {
  return (
    <div role="group" aria-label="Not released" className="text-sm">
      <div className="flex items-start gap-4">
        <Cover url={null} className="size-[58px]" />
        <div className="min-w-0 flex-1">
          <div className="flex items-baseline justify-between gap-4">
            <p className="font-bold">Not released</p>
            <Button variant="quiet" className="-my-1.5 -mr-1.5 shrink-0" disabled={disabled} onClick={onBack}>Back to the search</Button>
          </div>
          <p className="mt-0.5 leading-relaxed text-mute">ID tracks finds the tracks from the gaps in the recording, and names each by where it is on
            the record: A1, A2, B1… You can title them in the review.</p>
        </div>
      </div>
      <div className="mt-4 flex flex-wrap items-center gap-x-4 gap-y-2 border-t border-line pt-4">
        <p>How many tracks? <span className="text-mute">// optional</span></p>
        <Stepper label="How many tracks?" value={count} max={MOST_TRACKS} disabled={disabled} onChange={onCount} />
        <p className="min-w-0 flex-[1_1_16rem] text-xs text-mute" aria-live="polite">{countSaid(count)}</p>
      </div>
      <p className="mt-4 text-xs text-mute">
        Does it have a tracklist after all? <button type="button" disabled={disabled} onClick={onType}
          className="text-ink underline decoration-faint underline-offset-[3px] hover:decoration-ink disabled:text-mute">Type it</button>: a typed list
        doesn't have to be in any catalogue.
      </p>
    </div>
  );
}

/** What was read, with a tick: "read as 4 tracks". */
function ReadAs({ children }: { children: ReactNode }) {
  return (
    <p className="flex items-baseline gap-2 text-ink-2">
      <Icon name="check" className="size-3 shrink-0 translate-y-0.5" /><span>{children}</span>
    </p>
  );
}

/** A release as the release info gives it: its cover (or the disc), album, artist, label // cat // year, and
 * what Leadertape will do with it. A link on its own has only the last. */
function Release({ release: r, cover }: { release: ReleaseRead; cover: string | null }) {
  const named = r.artist || r.album;
  const details = [r.label, r.catno, r.year].filter(Boolean).join(" // ");
  const read = <ReadAs>{r.read}</ReadAs>;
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
    <ol aria-label="Tracks" className="self-start border-y border-line text-sm">
      {check.listed.map((t, i) => (
        <li key={i} className="flex items-baseline gap-4 border-line py-1.5 [&+&]:border-t">
          <span className="tabular w-8 shrink-0 text-mute">{t.position}</span>
          <span className="min-w-0 flex-1 truncate">{t.artist ? `${t.artist} – ${t.title}` : t.title}</span>
          <span className="tabular shrink-0 text-mute">{t.starts ? `starts ${t.starts}` : t.time}</span>
        </li>
      ))}
    </ol>
  );
}

/** Whether two versions of the release info are the same, but for blank space after it. */
const same = (a: string, b: string | null) => b !== null && a.trimEnd() === b.trimEnd();

/** A rip's tracklist, as typed here, kept on the rip a moment after typing stops (once it reads, or is emptied).
 * `flush` sends what's waiting at once (before Stop or ID tracks); `onSaved` gets the rip as it is then. Another
 * page's change (a phone at the turntable) shows here, unless something's being typed. `change`: for a rip whose tracks
 * have been ID'd, to ID them again with: it starts with what was picked for that before, or what `change` makes of the
 * release info there is, and only what's changed of it is kept. */
export function useRipTracklist(id: string, onSaved?: (job: Job) => void, change?: (info: string | null) => string) {
  const [text, setText] = useState<string | null>(null);         // null until it's loaded
  const [error, setError] = useState<string | null>(null);
  const saved = useRef<string | null>(null);
  const revision = useRef(0);
  const writing = useRef(0);
  const check = useCheck(text ?? "");

  useEffect(() => {
    let live = true, reading = false;
    const load = async () => {
      // A poll can return the old file after a save. Read one at a time, and only between saves.
      if (reading || writing.current) return;
      const before = revision.current;
      reading = true;
      const t = await api.tracklist(id).catch(() => null);
      reading = false;
      if (!live || !t || before !== revision.current) return;
      const server = (change ? t.waiting : t.text) ?? "";
      if (change) {
        setText((now) => now ?? t.waiting ?? change(t.text));
        saved.current ??= server;
        return;
      }
      // The server keeps it as a file, ending in a newline: what's shown stays as it is when that's all that differs,
      // or the box would grow a line by itself a moment after a pick.
      const prior = saved.current;
      setText((now) => (now === null ? server
        : same(now, prior) && !same(now, server) ? server : now));
      saved.current = server;
    };
    load();
    const stop = change ? () => {} : everyWhileShown(load, 5000);
    return () => { live = false; stop(); };
  }, [id]); // eslint-disable-line react-hooks/exhaustive-deps

  const waiting = text !== null && text.trim() !== (saved.current ?? "").trim() && sendable(text, check) ? text : null;

  async function flush() {
    if (waiting === null) return;
    ++revision.current;
    ++writing.current;
    saved.current = waiting;
    setError(null);
    try {
      const job = await api.setTracklist(id, waiting.trim() ? waiting : null);
      onSaved?.(job);
    } catch (e) {
      setError(problem(e));                      // not sent again until it's changed
    } finally {
      --writing.current;
    }
  }

  useEffect(() => {
    if (waiting === null) return;
    const t = setTimeout(flush, 600);
    return () => clearTimeout(t);
  }, [waiting]); // eslint-disable-line react-hooks/exhaustive-deps

  return { text: text ?? "", loaded: text !== null, setText, check, error, flush, saved: waiting === null };
}
