// Searching the catalogs from the release info box (issue #31): one line that isn't a link is a search, asked a second
// after typing stops; the pressings found, grouped by album, are picked to put their link in the box. Then the pick,
// with "Back to the results", and on a rip whose recording is in, whether it fits the recording (FitNote). For a typed
// list, the release ID tracks will look up, and the others ("Not this one?").

import { useEffect, useRef, useState, type ReactNode } from "react";
import { api, problem, type AlbumFound, type FitCheck, type Pressing, type SearchAnswer } from "./api";
import { Brackets, Button, Callout, Cover, Icon, Label, Spinner, cx } from "./ui";

export const SEARCH_FROM = 4;              // characters: a shorter line isn't searched
const WAIT = 1000;                         // (ms) after the last key
const SHOWN = 5;                           // pressings an album shows before "N more pressings"

/** Whether the text is a search: one line (Return starts a typed list), not a link. */
export function isSearch(text: string): boolean {
  const line = text.trimStart();
  return line.trim() !== "" && !line.includes("\n") && !/^\S+:\/\//.test(line.trim());
}

/** The words searched for: the line, its spaces tidied (as the server tidies them). */
const words = (text: string) => text.trim().split(/\s+/).join(" ");

// What was found for a line, kept while the page is open: "Back to the results" and the words typed back ask nothing.
const answers = new Map<string, SearchAnswer>();
// The words a box last searched, and the pick made from them, by the box's `memo` (a rip's id, or "new"): a rip's box
// is drawn anew as recording stops, and "Back to the results" still knows them.
const lastPick = new Map<string, { words: string; link: string }>();

type Searching = {
  state: "short" | "waiting" | "searching" | "shown";
  words: string;
  shown: SearchAnswer | null;              // the last answer, faded while another is asked for
  late: boolean;                           // a catalog hasn't answered yet: its rows come in when it does
};

/** The search for `text`, when it's one: asked `WAIT` ms after it last changed, the answers kept (`answers`). */
export function useSearch(text: string): Searching | null {
  const search = isSearch(text);
  const line = search ? words(text) : "";
  const [shown, setShown] = useState<SearchAnswer | null>(null);
  const [asking, setAsking] = useState<string | null>(null);
  const [late, setLate] = useState(false);
  const newest = useRef("");

  useEffect(() => {
    newest.current = line;
    if (!search || line.length < SEARCH_FROM) return;
    const kept = answers.get(line);
    if (kept) { setShown(kept); setAsking(null); setLate(false); return; }
    let live = true;
    const t = setTimeout(async () => {
      setAsking(line);
      try {
        let got = await api.search(line);
        if (!live || newest.current !== line) return;            // the line changed meanwhile: dropped
        answers.set(line, got);
        setShown(got); setAsking(null); setLate(got.waiting.length > 0);
        if (got.waiting.length) {
          const more = await api.search(line, true);
          if (!live || newest.current !== line) return;
          got = joined(got, more);
          answers.set(line, got);
          setShown(got); setLate(false);
        }
      } catch {
        if (!live || newest.current !== line) return;
        setShown({ line, albums: [], waiting: [], failed: ["Discogs", "MusicBrainz"], asked: ["Discogs", "MusicBrainz"] });
        setAsking(null); setLate(false);
      }
    }, WAIT);
    return () => { live = false; clearTimeout(t); setAsking(null); };
  }, [line, search]);

  if (!search) return null;
  if (line.length < SEARCH_FROM) return { state: "short", words: line, shown, late: false };
  if (shown?.line === line) return { state: "shown", words: line, shown, late };
  return { state: asking === line ? "searching" : "waiting", words: line, shown, late: false };
}

/** A late catalog's answer, added to what's shown without moving it: rows it adds to an album go under its rows,
 * albums it adds go at the end, and a row it shares (the same pressing in both catalogs) gets its link. */
function joined(was: SearchAnswer, now: SearchAnswer): SearchAnswer {
  const albums = was.albums.map((a) => ({ ...a, pressings: [...a.pressings] }));
  const key = (a: AlbumFound) => `${a.artist}\n${a.title}`.toLowerCase();
  for (const album of now.albums) {
    const there = albums.find((a) => key(a) === key(album));
    if (!there) { albums.push(album); continue; }
    there.albums = [...new Set([...there.albums, ...album.albums])];
    for (const p of album.pressings) {
      const same = there.pressings.findIndex((q) => q.link === p.link);
      if (same >= 0) there.pressings[same] = p;
      else there.pressings.push(p);
    }
  }
  return { ...now, albums };
}

const count = (n: number, one: string, many = `${one}s`) => `${n} ${n === 1 ? one : many}`;

/** Under the box while the text is a search: what's needed, that it's searching, or what it found. `onPick`: a
 * pressing's link, to put in the box. */
export function SearchResults({ searching, onPick }: { searching: Searching; onPick: (p: Pressing, words: string) => void }) {
  const { state, words: line, shown } = searching;
  // Under 4 characters, the hint comes back (what was found is kept, for the words typed back).
  if (state === "short") return <p className="text-mute">Keep typing to search: {SEARCH_FROM} characters or more.</p>;
  const hint = state === "waiting" ? "Searches when you stop typing. Return starts a typed list instead." : null;
  const asked = shown?.asked.length ? shown.asked : ["Discogs", "MusicBrainz"];
  return (
    <div className="space-y-4">
      {hint && <p className="text-mute">{hint}</p>}
      {state === "searching" && (
        <p role="status" className="flex items-center gap-2 text-mute"><Spinner /> Searching {asked.join(" and ")} for “{line}”</p>
      )}
      {shown && shown.line !== "" && (
        <div className={cx("transition-opacity", state !== "shown" && "opacity-40")} aria-busy={state !== "shown"}>
          <Found answer={shown} late={searching.late} onPick={(p) => onPick(p, shown.line)} />
        </div>
      )}
    </div>
  );
}

function Found({ answer, late, onPick }: { answer: SearchAnswer; late: boolean; onPick: (p: Pressing) => void }) {
  const total = answer.albums.reduce((n, a) => n + a.pressings.length, 0);
  if (!total) {
    const failed = answer.failed.length === answer.asked.length;
    return (
      <div className="border border-dashed border-line-strong px-4 py-3">
        <p className="text-sm font-bold">{failed ? "Couldn't search just now." : `Nothing found for “${answer.line}”`}</p>
        <p className="mt-1 text-mute">{failed ? "A link or the tracks typed out still work."
          : "Try fewer words, or the catalogue number on the spine. A link to the release, or the tracks typed out, work as always."}</p>
      </div>
    );
  }
  return (
    <div>
      <Label className="mb-3 flex flex-wrap gap-x-2">
        <span className="font-bold text-ink">{total} found</span><span>// “{answer.line}”</span><span>// vinyl first</span>
        {late && <span className="flex items-center gap-1.5">// <Spinner /> more to come</span>}
      </Label>
      <div className="space-y-5">
        {answer.albums.map((a) => <AlbumRows key={`${a.artist}\n${a.title}`} album={a} onPick={onPick} />)}
      </div>
      {answer.albums.some((a) => a.pressings.some((p) => p.discogs)) && (
        <p className="mt-3 text-right text-[0.68rem] text-mute">
          <a href="https://www.discogs.com" target="_blank" rel="noreferrer"
            className="underline decoration-dotted underline-offset-4 hover:text-ink">Data provided by Discogs</a>
        </p>
      )}
    </div>
  );
}

/** An album found: its first pressing's cover, title // artist, label, year // N pressings, then the pressings, the
 * first 5 and "N more pressings" (which brings in the rest of its pressings from the catalogs). */
function AlbumRows({ album, onPick }: { album: AlbumFound; onPick: (p: Pressing) => void }) {
  const [open, setOpen] = useState(false);
  const [all, setAll] = useState<AlbumFound | null>(null);
  const [asking, setAsking] = useState(false);
  const found = all ? joinedAlbum(album, all) : album;
  const { rows: pressings, shared } = rowsOf(found.pressings);
  const rows = open ? pressings : pressings.slice(0, SHOWN);
  const first = pressings[0];
  const more = rowsOf(album.pressings).rows.length - SHOWN;

  async function openAll() {
    setOpen(true);
    if (!album.albums.length) return;
    setAsking(true);
    try {
      setAll(await api.pressings(album));
    } catch {
      // The pressings found stay: the others can't be had just now.
    } finally {
      setAsking(false);
    }
  }

  // An album found as one pressing is one row: the album's title and artist, with the pressing's details beside them.
  if (pressings.length === 1) {
    return (
      <section aria-label={`${album.title} // ${album.artist}`}>
        <ul>
          <PressingRow pressing={first} album={album} onPick={() => onPick(first)} />
        </ul>
      </section>
    );
  }
  return (
    <section aria-label={`${album.title} // ${album.artist}`}>
      <div className="flex items-center gap-3">
        <Cover url={first.cover} className="size-9" />
        <div className="min-w-0">
          <p className="truncate text-sm"><span className="font-bold">{album.title}</span> // {album.artist}</p>
          <Label className="truncate">{[first.label, first.year].filter(Boolean).join(", ")} // {count(pressings.length, "pressing")}</Label>
        </div>
      </div>
      <ul className="mt-2 border-t border-dashed border-line-strong">
        {rows.map((p) => <PressingRow key={p.link} pressing={p} shared={shared(p)} onPick={() => onPick(p)} />)}
      </ul>
      {!open && more > 0 && (
        <button type="button" onClick={openAll} className="mt-1 ml-6 flex items-center gap-3 py-1.5 text-sm hover:text-accent-ink">
          <span aria-hidden className="text-mute">+</span>{count(more, "more pressing")}
        </button>
      )}
      {asking && <p className="mt-1 ml-6 flex items-center gap-2 text-mute"><Spinner /> Its other pressings</p>}
    </section>
  );
}

/** Format words said of nearly every LP, which tell no pressing from another. */
const QUIET = /^(vinyl|33 ⅓ rpm|stereo)$/i;

/** The format words a row shows: the catalog's, but those said of nearly every LP, and those every other pressing
 * like it (vinyl, or not) shares too. */
function formatWords(p: Pressing, shared: Set<string>) {
  return p.formats.filter((f) => !QUIET.test(f) && !shared.has(f));
}

/** An album's pressings as rows. What tells them apart comes first: the format words that every pressing of its kind
 * (vinyl, or not) shares aren't shown (`shared`), and pressings a row would show just the same (a catalog lists one
 * pressing several times, told apart only by what's etched in the run-out) are one row: the first, which most
 * people have (the engine's order). */
function rowsOf(pressings: Pressing[]): { rows: Pressing[]; shared: (p: Pressing) => Set<string> } {
  const sharedBy = (vinyl: boolean) => {
    const kind = pressings.filter((p) => p.vinyl === vinyl);
    return new Set(kind.length > 1 ? kind[0].formats.filter((f) => kind.every((p) => p.formats.includes(f))) : []);
  };
  const by = { vinyl: sharedBy(true), other: sharedBy(false) };
  const shared = (p: Pressing) => (p.vinyl ? by.vinyl : by.other);
  const seen = new Set<string>();
  const rows = pressings.filter((p) => {
    const looks = JSON.stringify([p.catno, p.label, p.year, p.country, p.vinyl, formatWords(p, shared(p)), p.tracks,
      !!p.discogs, !!p.musicbrainz]);
    if (seen.has(looks)) return false;
    seen.add(looks);
    return true;
  });
  return { rows, shared };
}

function joinedAlbum(found: AlbumFound, all: AlbumFound): AlbumFound {
  const pressings = [...found.pressings];
  for (const p of all.pressings) {
    const same = pressings.findIndex((q) => q.link === p.link || (p.discogs && q.discogs === p.discogs));
    if (same < 0) pressings.push(p);
  }
  return { ...found, pressings };
}

/** One pressing: a button that picks it (its cover, catalogue number and label, year and country, format and tracks),
 * and, beside it, where its data comes from, linked to its page there. In a narrow column, the parts fold. With
 * `album`, the album's only pressing: its title // artist first, then the catalogue number and label, not indented. */
function PressingRow({ pressing: p, album, shared, onPick }: {
  pressing: Pressing; album?: AlbumFound; shared?: Set<string>; onPick: () => void;
}) {
  return (
    <li className={cx("@container border-b border-dashed border-line-strong py-1.5", !album && "pl-6")}>
      <div className="flex flex-col gap-1 @2xl:flex-row @2xl:items-center @2xl:gap-4">
        <button type="button" onClick={onPick}
          className={cx("group grid min-w-0 flex-1 grid-cols-[2.25rem_minmax(0,1fr)] items-center gap-x-3 gap-y-0.5 py-0.5 text-left focus-visible:outline-accent",
            // (The album's title and artist take more room than a catalogue number does.)
            album ? "@2xl:grid-cols-[2.25rem_minmax(0,2.4fr)_minmax(0,0.6fr)_minmax(0,1.6fr)]" : "@2xl:grid-cols-[2.25rem_minmax(0,1.3fr)_minmax(0,0.8fr)_minmax(0,2fr)]")}>
          <Cover url={p.cover} className="row-span-3 size-9 @2xl:row-span-1" />
          {album ? (
            <span className="min-w-0">
              <span className="block truncate"><span className="font-bold group-hover:text-accent-ink">{album.title}</span> // {album.artist}</span>
              <span className="block truncate text-mute">{[p.catno, p.label].filter(Boolean).join(" · ")}</span>
            </span>
          ) : (
            <span className="min-w-0">
              <span className="block truncate font-bold group-hover:text-accent-ink">{p.catno || p.title}</span>
              <span className="block truncate text-mute">{p.label || p.artist}</span>
            </span>
          )}
          <span className="truncate text-ink-2">{[p.year, p.country].filter(Boolean).join(" · ")}</span>
          <Format pressing={p} shared={shared ?? new Set()} />
        </button>
        {/* (A column as wide as both credits, so the rows' columns line up; in a narrow column, under the rest.) */}
        <Credit pressing={p} className="pl-12 @2xl:w-[11rem] @2xl:justify-end @2xl:pl-0" />
      </div>
    </li>
  );
}

/** VINYL (boxed), then the formats and how many tracks. In a row, `shared`: the format words not shown there
 * (`rowsOf`); the pressing picked shows them all. */
function Format({ pressing: p, country = false, shared }: { pressing: Pressing; country?: boolean; shared?: Set<string> }) {
  const formats = (shared ? formatWords(p, shared) : p.formats.filter((f) => !/^vinyl$/i.test(f))).join(", ");
  const rest = [formats, country && p.country, p.tracks !== null && count(p.tracks, "track")].filter(Boolean).join(" · ");
  return (
    <span className="flex min-w-0 items-center gap-2">
      {p.vinyl && <span className="shrink-0 border border-ink px-1 text-[0.62rem] tracking-[0.15em] uppercase">Vinyl</span>}
      <span className="truncate text-ink-2">{rest}</span>
    </span>
  );
}

/** Where a pressing's data comes from, each linked to its page: "Discogs" and "MusicBrainz". Discogs's terms ask
 * for "Data provided by Discogs": said once under the rows found (`Found`), and in full (`full`) where one
 * pressing is shown on its own. */
export function Credit({ pressing: p, className, full = false }: {
  pressing: Pick<Pressing, "discogs" | "musicbrainz">; className?: string; full?: boolean;
}) {
  const link = "inline-flex items-center gap-1 whitespace-nowrap underline decoration-dotted underline-offset-4 hover:text-ink";
  return (
    <span className={cx("flex shrink-0 gap-3 text-[0.68rem] text-mute", className)}>
      {p.discogs && <a href={p.discogs} target="_blank" rel="noreferrer" className={link}>{full ? "Data provided by Discogs" : "Discogs"}<Icon name="external" className="size-3" /></a>}
      {p.musicbrainz && <a href={p.musicbrainz} target="_blank" rel="noreferrer" className={link}>MusicBrainz<Icon name="external" className="size-3" /></a>}
    </span>
  );
}

/** A box's last pick, kept by its `memo`, so "Back to the results" outlives the box being drawn anew. */
export function usePick(memo: string, text: string) {
  const [, redraw] = useState(0);
  const kept = lastPick.get(memo) ?? null;
  const picked = kept && kept.link === text.trim() ? kept : null;
  return {
    picked,
    words: kept?.words ?? null,
    pressing: picked ? pressingOf(picked) : null,
    remember(words: string, link: string) { lastPick.set(memo, { words, link }); redraw((n) => n + 1); },
  };
}

/** The pressing picked, from the answer it was picked from. */
function pressingOf(pick: { words: string; link: string }): Pressing | null {
  for (const a of answers.get(pick.words)?.albums ?? []) {
    const p = a.pressings.find((q) => q.link === pick.link);
    if (p) return p;
  }
  return null;
}

/** The pressing picked: its cover, title and artist, label // cat // year, its format, what comes with it, how it
 * fits the recording (`fit`), and where its data's from; "Back to the results" at the right. */
export function PickedCard({ pressing: p, onBack, children }: { pressing: Pressing; onBack: (() => void) | null; children?: ReactNode }) {
  return (
    <div className="flex min-w-0 gap-4">
      <Cover url={p.cover} className="size-20" />
      <div className="min-w-0 flex-1 space-y-1">
        <div className="flex items-baseline gap-4">
          <p className="min-w-0 flex-1 truncate text-sm font-bold">{p.title}</p>
          {onBack && <button type="button" onClick={onBack} className="shrink-0 text-ink-2 hover:text-accent-ink"><Brackets> Back to the results </Brackets></button>}
        </div>
        <p className="truncate text-sm">{p.artist}</p>
        <p className="truncate text-mute">{[p.label, p.catno, p.year].filter(Boolean).join(" // ")}</p>
        <Format pressing={p} country />
        <p className="flex items-baseline gap-1.5 text-ink-2"><Icon name="check" className="size-3 shrink-0 translate-y-0.5" />{p.cover ? "Its tracks and the cover come with it." : "Its tracks come with it."}</p>
        {/* (Not "their lengths": whether it has them isn't known until it's read, which the check against the
            recording does, and says so when it hasn't.) */}
        {children}
        <Credit pressing={p} className="pt-1" full />
      </div>
    </div>
  );
}

/** How the release picked fits the recording, once it's in: checking, fits, kept, or why it couldn't be told. (Not
 * fitting is the warning, `FitWarning`, under the release.) */
export function FitLine({ fit }: { fit: FitCheck }) {
  if (fit.state === "checking") return <p role="status" className="flex items-center gap-2 text-mute"><Spinner /> Checking it against the recording</p>;
  if (fit.state === "fits") return <p className="flex items-baseline gap-1.5 text-ink-2"><Icon name="check" className="size-3 shrink-0 translate-y-0.5" />Fits the recording: its tracks line up with the gaps in it.</p>;
  if (fit.state === "kept") return <p className="text-mute">Kept, though it may not fit the recording.</p>;
  if (fit.state === "unknown") return <p className="text-mute">{fit.says}</p>;
  return null;
}

/** The release picked doesn't fit the recording: what's wrong, a pressing that fits if one was found, and "Back to the
 * results" (to pick another) or "Keep it". */
export function FitWarning({ fit, onBack, backLabel = "Back to the results", onKeep }: {
  fit: FitCheck; onBack: () => void; backLabel?: string; onKeep: () => Promise<void>;
}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  async function keep() {
    setBusy(true);
    setError(null);
    try {
      await onKeep();
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Callout title={fit.speed ? "Part of the recording may be at the wrong speed" : "This pressing may not be the one you recorded"}>
      <p className="text-sm leading-relaxed">{fit.says}</p>
      <p className="text-sm leading-relaxed">ID tracks waits until you choose.</p>
      {error && <p className="mt-2 text-accent-ink">{error}</p>}
      <div className="mt-3 flex flex-wrap items-center gap-4">
        <Button onClick={onBack}>{backLabel}</Button>
        <Button variant="ghost" onClick={keep} busy={busy}>Keep it</Button>
      </div>
    </Callout>
  );
}

/** For a typed list, the release ID tracks will look up, asked a second after the list last changed (null while there
 * isn't one to show). */
export function useLookup(text: string, listed: boolean): { found: Pressing; line: string } | null {
  const [got, setGot] = useState<{ text: string; found: Pressing; line: string } | null>(null);
  useEffect(() => {
    if (!listed) return;
    let live = true;
    const t = setTimeout(() => api.lookup(text).then((l) => {
      if (live) setGot(l.found ? { text, found: l.found, line: l.line } : null);
    }).catch(() => {}), WAIT);
    return () => { live = false; clearTimeout(t); };
  }, [text, listed]);
  return listed && got ? got : null;
}

/** "ID tracks will use": the release the lookup found for a typed list, and "Not this one?", which opens the others
 * found for its artist and album. Picking another adds its link to the list, under the first line. */
export function LookupCard({ found, line, onLink }: { found: Pressing; line: string; onLink: (link: string) => void }) {
  const [others, setOthers] = useState(false);
  const searching = useSearch(others ? line : "");
  const answer = answers.get(words(line));
  const more = answer ? answer.albums.reduce((n, a) => n + a.pressings.filter((p) => p.link !== found.link).length, 0) : null;
  useEffect(() => { void api.search(line).then((a) => answers.set(a.line, a)).catch(() => {}); }, [line]);
  return (
    <div className="space-y-3">
      <Label className="flex flex-wrap gap-x-2"><span className="font-bold text-ink">ID tracks will use</span><span>// the release its lookup finds</span></Label>
      <div className="flex min-w-0 gap-3">
        <Cover url={found.cover} className="size-16" />
        <div className="min-w-0 space-y-1">
          <p className="truncate text-sm font-bold">{found.title}</p>
          <p className="truncate text-mute">{[found.label, found.catno, found.year].filter(Boolean).join(" // ")}</p>
          <Format pressing={found} />
          <Credit pressing={found} full />
        </div>
      </div>
      {!others ? (
        <button type="button" onClick={() => setOthers(true)} className="text-ink-2 hover:text-accent-ink">
          <Brackets> Not this one?{more ? ` ${more} more` : ""} </Brackets>
        </button>
      ) : searching && (
        <SearchResults searching={searching} onPick={(p) => onLink(p.link)} />
      )}
    </div>
  );
}
