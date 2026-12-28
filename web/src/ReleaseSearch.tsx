// Searching the catalogs from the release info box (issue #31): one line that isn't a link is a search, asked a second
// after typing stops; the pressings found, grouped by album, are picked to put their link in the box. Then the pick, in
// the box's place, with a way back to the results, and on a rip whose recording is in, whether it fits the recording
// (FitAnswer). For a typed list, the release ID tracks will look up, and the others ("Not this one?").

import { useEffect, useRef, useState } from "react";
import { api, problem, type AlbumFound, type FitCheck, type Pressing, type ReleaseLength, type SearchAnswer } from "./api";
import { Cover } from "./Cover";
import { MISFIT_TIP, fitSaid } from "./fit";
import { duration } from "./format";
import { Brackets, Button, cx, help, Label, Sign, Spinner, Warn } from "./ui";
import { notReleased } from "./unreleased";

export const SEARCH_FROM = 4;              // characters: a shorter line isn't searched
const WAIT = 1000;                         // (ms) after the last key
const SHOWN = 5;                           // pressings an album shows before "N more pressings"

/** Whether the text is a search: one line (Return starts a typed list), not a link, nor saying it isn't released. */
export function isSearch(text: string): boolean {
  const line = text.trimStart();
  return line.trim() !== "" && !line.includes("\n") && !/^\S+:\/\//.test(line.trim()) && !notReleased(line);
}

/** The words searched for: the line, its spaces tidied (as the server tidies them). */
const words = (text: string) => text.trim().split(/\s+/).join(" ");

// What was found for a line, kept while the page is open: "Back to the results" and the words typed back ask nothing.
const answers = new Map<string, SearchAnswer>();
// The words a box last searched, and the pick made from them, by the box's `memo` (a rip's id, or "new"): a rip's box
// is drawn anew as recording stops, and "Back to the results" still knows them.
interface Picked { words: string | null; link: string }
const lastPick = new Map<string, Picked>();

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
      <div className="border border-faint px-4 py-3">
        <p className="text-sm font-bold">{failed ? "Couldn't search just now." : `Nothing found for “${answer.line}”`}</p>
        <p className="mt-1 text-mute">{failed ? "A link or the tracks typed out still work."
          : "Try fewer words, or the catalogue number on the spine. A link to the release, or the tracks typed out, work as always."}</p>
      </div>
    );
  }
  return (
    <div>
      <div className="mb-2 flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <Label className="flex flex-wrap gap-x-2">
          <span className="font-bold text-ink">{total} found</span><span>// vinyl first</span>
          {late && <span className="flex items-center gap-2">// <Spinner /> more to come</span>}
        </Label>
        <CatalogsCredit pressings={answer.albums.flatMap((a) => a.pressings)} />
      </div>
      <div className="space-y-4">
        {answer.albums.map((a) => <AlbumRows key={`${a.artist}\n${a.title}`} album={a} onPick={onPick} />)}
      </div>
    </div>
  );
}

/** Where what's found comes from, once, at its head: "Data provided by Discogs" (as Discogs's terms ask) "and
 * MusicBrainz", each linked. Each pressing's own page is on the card once it's picked. */
function CatalogsCredit({ pressings }: { pressings: Pressing[] }) {
  const discogs = pressings.some((p) => p.discogs), musicbrainz = pressings.some((p) => p.musicbrainz);
  const to = (url: string, words: string) => <a href={url} target="_blank" rel="noreferrer" className={CREDIT_LINK}>{words}</a>;
  return (
    <p className="text-xs text-mute">
      {discogs && to("https://www.discogs.com", "Data provided by Discogs")}
      {musicbrainz && <>{discogs ? " and " : "Data provided by "}{to("https://musicbrainz.org", "MusicBrainz")}</>}
    </p>
  );
}

const CREDIT_LINK = "underline decoration-faint underline-offset-[3px] hover:text-ink hover:decoration-ink";

/** An album found: its title // artist // label, then its pressings, the first 5 and "N more pressings" (which brings in
 * the rest of its pressings from the catalogs). */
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

  return (
    <section aria-label={`${album.title} // ${album.artist}`}>
      <p className="truncate pb-1 text-sm text-mute">
        <span className="font-bold text-ink">{album.title}</span> // {album.artist}{first.label && ` // ${first.label}`}
      </p>
      <ul className="border-t border-line">
        {rows.map((p) => <PressingRow key={p.link} pressing={p} label={first.label} shared={shared(p)} onPick={() => onPick(p)} />)}
      </ul>
      {!open && more > 0 && (
        <button type="button" onClick={openAll} className="mt-1 flex items-center gap-3 py-1.5 text-sm hover:underline hover:underline-offset-4">
          <span aria-hidden className="text-mute">+</span>{count(more, "more pressing")}
        </button>
      )}
      {asking && <p className="mt-1 flex items-center gap-2 text-mute"><Spinner /> Its other pressings</p>}
    </section>
  );
}

/** Format words said of nearly every LP, which tell no pressing from another. */
const QUIET = /^(vinyl|33 ⅓ rpm|stereo)$/i;
/** What a pressing is, as its row's last column says it: the medium, and a record's size. */
const SIZE = /^\d+(\.\d+)?"$/;

/** "Vinyl, 12"", "CD": the first format word, which is the medium, and the record's size. */
function medium(p: Pressing) {
  const [what = p.vinyl ? "Vinyl" : ""] = p.formats.filter((f) => !SIZE.test(f));
  return [p.vinyl ? "Vinyl" : what, ...p.formats.filter((f) => SIZE.test(f))].filter(Boolean).join(", ");
}

/** The format words that tell a pressing from the others: the catalog's, but its medium and size (`medium`), those said of
 * nearly every LP, and those every other pressing like it (vinyl, or not) shares too. */
function formatWords(p: Pressing, shared: Set<string>) {
  const what = medium(p).split(", ");
  return p.formats.filter((f) => !QUIET.test(f) && !SIZE.test(f) && !what.includes(f) && !shared.has(f));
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
    const looks = JSON.stringify([p.catno, p.label, p.year, p.country, medium(p), formatWords(p, shared(p)), p.tracks,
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

/** One pressing: a button from end to end that picks it, with "Select" at its end, which turns over with the row. Its cover
 * and catalogue number, what tells it from the others, its year and country, and what it is. In a narrow column, the
 * parts fold. `label`: the one said over the rows; a pressing of another says its own. */
function PressingRow({ pressing: p, label, shared, onPick }: {
  pressing: Pressing; label: string; shared: Set<string>; onPick: () => void;
}) {
  const tracks = p.tracks !== null && count(p.tracks, "track");
  return (
    <li className="@container border-b border-line last:border-b-0">
      <button type="button" onClick={onPick}
        className={cx("group/row grid w-full grid-cols-[36px_minmax(0,1fr)_auto] items-center gap-x-3 py-1.5 text-left text-sm transition-colors hover:bg-hover focus-visible:outline-accent",
          "@2xl:grid-cols-[36px_minmax(0,112px)_minmax(0,1fr)_minmax(0,120px)_minmax(0,172px)_auto]")}>
        <Cover url={p.cover} className="size-9" />
        <span className="contents @max-2xl:block @max-2xl:min-w-0">
          <span className="min-w-0">
            <span className="block truncate font-bold">{p.catno || p.title}</span>
            {p.label && p.label !== label && <span className="block truncate text-xs text-mute">{p.label}</span>}
          </span>
          <span className="block truncate text-ink-2 @max-2xl:text-xs">{formatWords(p, shared).join(", ")}</span>
          <span className="truncate text-ink-2 @max-2xl:mr-3 @max-2xl:inline-block @max-2xl:max-w-full @max-2xl:align-bottom @max-2xl:text-xs">{[p.year, p.country].filter(Boolean).join(" · ")}</span>
          <span className="truncate text-ink-2 @max-2xl:inline-block @max-2xl:max-w-full @max-2xl:align-bottom @max-2xl:text-xs">{[medium(p), tracks].filter(Boolean).join(" · ")}</span>
        </span>
        <RowButton>Select</RowButton>
      </button>
    </li>
  );
}

/** What pressing a row does, at its end: it turns over with the row. */
function RowButton({ children }: { children: string }) {
  return (
    <span className="mr-2.5 inline-flex h-control items-center border border-ink bg-panel px-2.5 transition-colors group-hover/row:bg-ink group-hover/row:text-paper group-focus-visible/row:bg-ink group-focus-visible/row:text-paper">
      {children}
    </span>
  );
}

/** What a pressing is, all of it: "Vinyl, 12", EP · UK · 2 tracks", for the release ID tracks will look up. */
function Format({ pressing: p }: { pressing: Pressing }) {
  const words = [medium(p), ...formatWords(p, new Set())].filter(Boolean).join(", ");
  return <p className="truncate text-ink-2">{[words, p.country, p.tracks !== null && count(p.tracks, "track")].filter(Boolean).join(" · ")}</p>;
}

/** Where one pressing's data comes from, linked to its page there: "Data provided by Discogs" (as Discogs's terms ask), and
 * "MusicBrainz". */
export function Credit({ pressing: p }: { pressing: Pick<Pressing, "discogs" | "musicbrainz"> }) {
  return (
    <span className="whitespace-nowrap">
      {p.discogs && <a href={p.discogs} target="_blank" rel="noreferrer" className={CREDIT_LINK}>Data provided by Discogs</a>}
      {p.discogs && p.musicbrainz && " and "}
      {p.musicbrainz && <a href={p.musicbrainz} target="_blank" rel="noreferrer" className={CREDIT_LINK}>{p.discogs ? "MusicBrainz" : "Data provided by MusicBrainz"}</a>}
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
    words: kept?.words ?? null,              // what found it (null: it wasn't picked from what was found)
    pressing: picked ? pressingOf(picked) : null,
    remember(words: string | null, link: string) { lastPick.set(memo, { words, link }); redraw((n) => n + 1); },
  };
}

/** The pick made in one box, kept for another: New rip's, for the rip it starts. */
export function carryPick(from: string, to: string) {
  const kept = lastPick.get(from);
  if (kept) lastPick.set(to, kept);
}

/** The pressing picked, from the answer it was picked from. */
function pressingOf(pick: Picked): Pressing | null {
  for (const a of (pick.words !== null && answers.get(pick.words)?.albums) || []) {
    const p = a.pressings.find((q) => q.link === pick.link);
    if (p) return p;
  }
  return null;
}

/** The pressing picked, where the box was: its cover, title, artist, label // cat // year // where its data's from, how
 * many tracks and how long (once it's been read), and the way back (`backLabel`) to the results. */
export function PickedCard({ pressing: p, onBack, backLabel }: { pressing: Pressing; onBack: (() => void) | null; backLabel: string }) {
  const read = useLength(p.link);
  const tracks = read?.tracks ?? p.tracks;
  return (
    <div className="flex min-w-0 items-center gap-4">
      <Cover url={p.cover} className="size-[58px]" />
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-bold">{p.title}</p>
        <p className="truncate text-sm">{p.artist}</p>
        {/* (Its credit is never cut short, as Discogs's terms ask for it: it goes on a line of its own first.) */}
        <p className="text-xs text-mute">
          {[p.label, p.catno, p.year].filter(Boolean).map((part) => `${part} // `)}<Credit pressing={p} />
        </p>
      </div>
      {tracks !== null && (
        <span className="tabular shrink-0 text-sm text-mute">{count(tracks, "track")}{read?.seconds ? `, ${duration(read.seconds)}` : ""}</span>
      )}
      {onBack && <Button variant="quiet" className="-mr-1.5" onClick={onBack}>{backLabel}</Button>}
    </div>
  );
}

// The releases read by their links, for what's on them, kept while the page is open: each is read once. ("unread": it
// couldn't be.)
const read = new Map<string, ReleaseLength | "unread">();

/** What's on the releases at `links`: null for one still being read, "unread" for one that couldn't be. */
export function useReleases(links: string[]): (ReleaseLength | "unread" | null)[] {
  const [, redraw] = useState(0);
  const key = links.join("\n");
  useEffect(() => {
    let live = true;
    for (const link of key ? key.split("\n") : []) {
      if (typeof read.get(link) === "object") continue;
      api.releaseLength(link).catch(() => "unread" as const).then((l) => { read.set(link, l); if (live) redraw((n) => n + 1); });
    }
    return () => { live = false; };
  }, [key]);
  return links.map((link) => read.get(link) ?? null);
}

/** How many tracks the release at `link` lists and how long they are; null until it's been read, or when it can't be. */
function useLength(link: string): ReleaseLength | null {
  const [r] = useReleases([link]);
  return r === "unread" ? null : r;
}

/** Does the release picked fit the recording, once that's in? One plain answer (fit.ts), told by its sign alone: a tick,
 * the warning triangle, or a question mark, with why beside it. When it doesn't fit: "Keep …", and "Use … instead" when
 * a pressing that fits was found (`onUse`). `fit` null: still being checked. */
export function FitAnswer({ fit, onUse, onKeep }: { fit: FitCheck | null; onUse: (link: string) => void; onKeep?: () => Promise<void> }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  if (!fit || fit.state === "checking") {
    return <p role="status" className="flex min-h-[36px] items-center gap-2 text-sm text-mute"><Spinner /> Checking it against the recording</p>;
  }
  const { sign, title, why, keep, use } = fitSaid(fit);
  if (!sign) return <p className="flex min-h-[36px] items-center text-sm text-mute">{why}</p>;
  async function kept() {
    setBusy(true);
    setError(null);
    try {
      await onKeep?.();
    } catch (e) {
      setError(problem(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <div data-fit={fit.state}>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-3">
        <Sign kind={sign} />
        <div className="min-w-0 flex-[1_1_18rem]">
          <p className="text-lg leading-snug font-bold">{title}</p>
          <p className="mt-0.5 text-sm leading-relaxed text-mute" {...help(keep ? MISFIT_TIP : undefined)}>{why}</p>
        </div>
        {keep && onKeep && (
          <div className="ml-auto flex shrink-0 items-center gap-3">
            <Button variant="quiet" onClick={kept} busy={busy}>{keep}</Button>
            {use && <Button variant="primary" onClick={() => onUse(fit.other)} disabled={busy}>{use}</Button>}
          </div>
        )}
      </div>
      {error && <Warn alert className="mt-3">{error}</Warn>}
    </div>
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
 * found for its artist and album. Picking another adds its link to the list, under the first line; "None of these"
 * has the list used as it is (`onNone`). */
export function LookupCard({ found, line, onLink, onNone }: {
  found: Pressing; line: string; onLink: (link: string) => void; onNone: () => void;
}) {
  const [others, setOthers] = useState(false);
  const searching = useSearch(others ? line : "");
  const answer = answers.get(words(line));
  const more = answer ? answer.albums.reduce((n, a) => n + a.pressings.filter((p) => p.link !== found.link).length, 0) : null;
  useEffect(() => { void api.search(line).then((a) => answers.set(a.line, a)).catch(() => {}); }, [line]);
  return (
    <div className="space-y-3">
      <Label><span className="font-bold text-ink">ID tracks will use</span></Label>
      <div className="flex min-w-0 gap-3">
        <Cover url={found.cover} className="size-16" />
        <div className="min-w-0 space-y-1">
          <p className="truncate text-sm font-bold">{found.title}</p>
          <p className="truncate text-mute">{[found.label, found.catno, found.year].filter(Boolean).join(" // ")}</p>
          <Format pressing={found} />
          <p className="text-xs text-mute"><Credit pressing={found} /></p>
        </div>
      </div>
      {!others ? (
        <button type="button" onClick={() => setOthers(true)} className="group/b">
          <Brackets> Not this one?{more ? ` ${more} more` : ""} </Brackets>
        </button>
      ) : (
        <>
          {searching && <SearchResults searching={searching} onPick={(p) => onLink(p.link)} />}
          <button type="button" onClick={onNone}
            className="group/row flex w-full items-center gap-3 border-y border-line py-1.5 text-left text-sm transition-colors hover:bg-hover focus-visible:outline-accent">
            <span className="min-w-0 flex-1">
              <span className="block font-bold">None of these</span>
              <span className="block text-xs text-mute">Use the list as typed, and look nothing up.</span>
            </span>
            <RowButton>Select</RowButton>
          </button>
        </>
      )}
    </div>
  );
}

/** For a typed list that isn't to be looked up: what's done with it, and the way back to looking it up (`onLookup`). */
export function AsTyped({ onLookup }: { onLookup: () => void }) {
  return (
    <div className="space-y-3">
      <Label><span className="font-bold text-ink">ID tracks will use</span> // your list as typed</Label>
      <p className="text-ink-2">No lookup: the titles, order and lengths are the ones you typed. No cover, year or label is borrowed
        from a release with a similar name.</p>
      <button type="button" onClick={onLookup} className="group/b"><Brackets> Look it up after all </Brackets></button>
    </div>
  );
}
